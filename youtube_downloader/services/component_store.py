from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile


COMPONENT_FILES = {"yt-dlp": ("yt-dlp.exe",), "FFmpeg": ("ffmpeg.exe", "ffprobe.exe"), "Deno": ("deno.exe",)}


def safe_path(path: Path) -> None:
    for item in (path, *path.parents):
        if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
            raise ValueError("Component path contains a symlink or junction")


def file_stamp(path: Path) -> tuple:
    safe_path(path)
    value = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(value.st_mode) or value.st_nlink != 1:
        raise ValueError("Managed component is not an independently owned regular file")
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns


def sha256(path: Path) -> str:
    before = file_stamp(path)
    with path.open("rb") as source:
        value = hashlib.file_digest(source, "sha256").hexdigest()
    if file_stamp(path) != before:
        raise ValueError("Managed component changed during verification")
    return value


class ComponentStore:
    """Atomic manifest selection. Only referenced, verified generations can run."""

    def __init__(self, root: Path):
        self.root = root
        self.generations = root / "generations"
        self._checks: dict[Path, tuple] = {}

    @contextmanager
    def writer(self):
        safe_path(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        lock = self.root / "writer.lock"
        safe_path(lock)
        with lock.open("a+b") as handle:
            file_stamp(lock)
            handle.seek(0)
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def _read(self, filename: str) -> dict:
        path = self.root / filename
        try:
            file_stamp(path)
            with path.open("rb") as source:
                document = source.read(128 * 1024 + 1)
            if len(document) > 128 * 1024:
                return {}
            value = json.loads(document)
            return value if isinstance(value, dict) and value.get("schema") == 1 else {}
        except (OSError, ValueError):
            return {}

    def _valid(self, active) -> bool:
        if not isinstance(active, dict) or active.keys() - COMPONENT_FILES.keys():
            return False
        try:
            for component, entry in active.items():
                if not isinstance(entry, dict) or not re.fullmatch(r"[0-9a-f]{32}", entry["generation"]):
                    return False
                if not entry.get("version") or set(entry["files"]) != set(COMPONENT_FILES[component]):
                    return False
                for filename, digest in entry["files"].items():
                    path = self.path(entry, filename)
                    stamp = file_stamp(path)
                    if self._checks.get(path) != (stamp, digest):
                        if sha256(path) != digest:
                            return False
                        if len(self._checks) >= 64:
                            self._checks.clear()
                        self._checks[path] = (stamp, digest)
            return True
        except (KeyError, OSError, TypeError, ValueError):
            return False

    def snapshot(self) -> tuple[dict, dict, bool]:
        state = self._read("active.json")
        active, previous = state.get("active"), state.get("previous")
        if self._valid(active):
            return active, previous if self._valid(previous) else {}, False
        if self._valid(previous):
            return previous, {}, True
        backup = self._read("known-good.json").get("active")
        return (backup, {}, True) if self._valid(backup) else ({}, {}, (self.root / "active.json").exists())

    def path(self, entry: dict, filename: str) -> Path:
        return self.generations / entry["generation"] / filename

    def activate(self, active: dict, previous: dict) -> None:
        if not self._valid(active) or not self._valid(previous):
            raise ValueError("Component generation failed integrity validation")
        self._write("known-good.json", {"schema": 1, "active": previous})
        self._write("active.json", {"schema": 1, "active": active, "previous": previous})

    def _write(self, filename: str, state: dict) -> None:
        destination = self.root / filename
        safe_path(destination)
        with tempfile.NamedTemporaryFile(dir=self.root, prefix=".manifest-", delete=False) as handle:
            pending = Path(handle.name)
            handle.write(json.dumps(state, sort_keys=True).encode("utf-8"))
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.replace(pending, destination)
            if os.name != "nt":
                fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        finally:
            pending.unlink(missing_ok=True)
