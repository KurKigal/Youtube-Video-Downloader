"""Attempt-private files and no-clobber publication of validated media.

Pre-existing files are never adopted, overwritten, scanned for completion, or
removed. Failed attempts are retained for explicit recovery.
"""
from __future__ import annotations

from contextlib import nullcontext
import errno
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import tempfile
from typing import Callable

from youtube_downloader.core.errors import InvalidOutputError
from youtube_downloader.core.operation import CancellationToken


class ArtifactError(InvalidOutputError):
    pass


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _identity(path: Path) -> tuple[int, int]:
    value = path.stat(follow_symlinks=False)
    return value.st_dev, value.st_ino


def _safe_directory(path: Path) -> None:
    for parent in (path, *path.parents):
        if _is_link(parent):
            raise ArtifactError("Output directory contains a symlink or junction")
    if not path.is_dir():
        raise ArtifactError("Output path is not a directory")


def _stamp(path: Path) -> tuple[int, int, int, int]:
    if _is_link(path):
        raise ArtifactError("Artifact is a link")
    value = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(value.st_mode) or not value.st_ino or value.st_size <= 0:
        raise ArtifactError("Artifact has no verifiable file identity")
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns


def _digest(path: Path, token: CancellationToken) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            token.check()
            digest.update(block)
    return digest.hexdigest()


@dataclass(frozen=True, slots=True)
class FileProof:
    destination: str
    directory_identity: tuple[int, int]
    file_stamp: tuple[int, int, int, int]
    sha256: str

    def matches(self, output_dir: Path, token: CancellationToken) -> bool:
        path = Path(self.destination)
        if not path.is_absolute() or path.parent != output_dir:
            return False
        try:
            _safe_directory(output_dir)
            return (_identity(output_dir) == self.directory_identity and _stamp(path) == self.file_stamp
                    and _digest(path, token) == self.sha256 and _stamp(path) == self.file_stamp
                    and _identity(output_dir) == self.directory_identity)
        except (OSError, ArtifactError):
            return False


@dataclass(frozen=True, slots=True)
class PublicationProof(FileProof):
    title: str = ""
    actual_quality: str = ""
    side_outputs: tuple[FileProof, ...] = ()

    def matches(self, output_dir: Path, token: CancellationToken) -> bool:
        return FileProof.matches(self, output_dir, token) and all(
            item.matches(output_dir, token) for item in self.side_outputs
        )

    @property
    def sidecar_paths(self) -> tuple[Path, ...]:
        return tuple(Path(item.destination) for item in self.side_outputs)


def _safe_name(name: str) -> bool:
    return (bool(name) and Path(name).name == name and not PureWindowsPath(name).is_reserved()
            and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name) and not name.endswith((".", " ")))


def _link_output(source: Path, destination: Path) -> None:
    try:
        os.link(source, destination, follow_symlinks=False)
    except OSError as exc:
        if isinstance(exc, FileExistsError) or exc.errno == errno.EEXIST:
            raise FileExistsError(destination) from exc
        if os.name != "nt":
            raise ArtifactError("Filesystem does not support safe no-clobber publication") from exc
        os.rename(source, destination)  # Windows refuses an existing target.


class AttemptArtifacts:
    def __init__(self, output_dir: Path):
        self.output_dir = Path(os.path.abspath(output_dir))
        for parent in (self.output_dir, *self.output_dir.parents):
            if _is_link(parent):
                raise ArtifactError("Output directory contains a symlink or junction")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        _safe_directory(self.output_dir)
        self._output_identity = _identity(self.output_dir)
        self.directory = Path(tempfile.mkdtemp(prefix=".youtube-downloader-", dir=self.output_dir))
        self._directory_identity = _identity(self.directory)
        self.committed: Path | None = None
        self._owned: dict[Path, tuple[int, int]] = {}

    def check_directory(self) -> None:
        _safe_directory(self.output_dir)
        if _identity(self.output_dir) != self._output_identity:
            raise ArtifactError("Output directory changed during the operation")
        if _is_link(self.directory) or _identity(self.directory) != self._directory_identity:
            raise ArtifactError("Attempt directory changed during the operation")

    def file(self, path: Path, *, after_move: bool = False) -> Path:
        path = self.record_created(path, after_move=after_move)
        if path.stat(follow_symlinks=False).st_size <= 0:
            raise ArtifactError("Completed artifact is empty")
        if (path.name.lower().endswith((".part", ".ytdl", ".tmp", ".temp"))
                or re.search(r"\.part-frag\d+$", path.name, re.IGNORECASE)):
            raise ArtifactError("Incomplete artifact cannot be finalized")
        if path.suffix.lower() in {".json", ".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp",
                                   ".vtt", ".srt", ".ass", ".txt", ".description", ".nfo", ".xml"}:
            raise ArtifactError("A metadata, image or subtitle sidecar is not completed media")
        return path

    def record_created(self, path: Path, *, after_move: bool = False) -> Path:
        """Record an upstream-reported file in this initially empty private root.

        Recording an intermediate establishes cleanup ownership, not completion.
        It must never be used as a substitute for a final after_move record.
        """
        self.check_directory()
        path = Path(path)
        if not path.is_absolute() or path.parent != self.directory or _is_link(path):
            raise ArtifactError("Completed artifact is outside the private attempt directory")
        try:
            value = path.stat(follow_symlinks=False)
        except FileNotFoundError as exc:
            raise ArtifactError("Reported artifact is missing") from exc
        if not stat.S_ISREG(value.st_mode):
            raise ArtifactError("Completed artifact is not a regular file")
        identity = (value.st_dev, value.st_ino)
        previous = self._owned.get(path)
        # yt-dlp can legitimately replace a transfer file in place during an
        # FFmpeg fixup. Only its final after_move notification can adopt that
        # new inode. Validation and cleanup continue to require that identity.
        if previous is not None and previous != identity and not after_move:
            raise ArtifactError("Owned artifact was substituted")
        if previous != identity and value.st_nlink != 1:
            raise ArtifactError("Artifact aliases a pre-existing file")
        self._owned[path] = identity
        return path

    def publish(self, source: Path, *, name: str | None = None,
                before_publish: Callable[[PublicationProof], None] | None = None,
                token: CancellationToken | None = None) -> Path:
        """Atomic hard-link EEXIST; Windows-only no-replace rename fallback."""
        source = self.file(source)
        name = name or source.name
        if not _safe_name(name):
            raise ArtifactError("Invalid final artifact name")
        expected = source.stat(follow_symlinks=False)
        verified = None
        if before_publish is not None:
            stamp = _stamp(source)
            verified = stamp, _digest(source, token or CancellationToken())
            if _stamp(source) != stamp:
                raise ArtifactError("Artifact changed while preparing publication evidence")
        basename = Path(name)
        for index in range(10000):
            self.check_directory()
            suffix = "" if not index else f" ({index})"
            destination = self.output_dir / f"{basename.stem}{suffix}{basename.suffix}"
            if verified is not None and (destination.exists() or _is_link(destination)):
                continue
            try:
                with token.finalize() if token is not None else nullcontext():
                    if verified is not None:
                        before_publish(PublicationProof(str(destination), self._output_identity, *verified))
                        self.check_directory()
                        if _stamp(source) != verified[0]:
                            raise ArtifactError("Artifact changed before publication")
                    _link_output(source, destination)
            except FileExistsError:
                continue
            actual = destination.stat(follow_symlinks=False)
            if (actual.st_dev, actual.st_ino, actual.st_size, actual.st_mtime_ns) != (
                expected.st_dev, expected.st_ino, expected.st_size, expected.st_mtime_ns
            ) or _is_link(destination):
                raise ArtifactError("Artifact changed during publication; inspect retained attempt")
            self.committed = destination
            return destination
        raise ArtifactError("Could not allocate an unused output filename")

    def publish_bundle(self, source: Path, name: str, companions: tuple[tuple[str, Path], ...], *,
                       before_publish: Callable[[PublicationProof], None] | None, token: CancellationToken
                       ) -> tuple[Path, tuple[Path, ...]]:
        """Publish validated companions first and the primary last, under one durable intent."""
        source = self.file(source)
        if not _safe_name(name) or not companions:
            raise ArtifactError("Invalid artifact set")
        suffixes = [suffix.casefold() for suffix, _ in companions]
        if (len(set(suffixes)) != len(suffixes) or Path(name).suffix.casefold() in suffixes
                or any(len(suffix) > 66 or not re.fullmatch(r"\.[a-z0-9]+(?:[.-][a-z0-9]+)*", suffix)
                       for suffix in suffixes)):
            raise ArtifactError("Invalid companion filename suffix")
        paths = [self.record_created(path) for _, path in companions] + [source]
        if len(set(paths)) != len(paths):
            raise ArtifactError("Duplicate source in artifact set")
        evidence = [(_stamp(path), _digest(path, token)) for path in paths]
        basename = Path(name)
        for index in range(10000):
            self.check_directory()
            stem = basename.stem + (f" ({index})" if index else "")
            destinations = tuple(self.output_dir / f"{stem}{suffix}" for suffix in (*suffixes, basename.suffix))
            if any(path.exists() or _is_link(path) for path in destinations):
                continue
            proofs = tuple(FileProof(str(path), self._output_identity, *value)
                           for path, value in zip(destinations, evidence, strict=True))
            primary = proofs[-1]
            written = 0
            try:
                with token.finalize():
                    if before_publish is not None:
                        before_publish(PublicationProof(primary.destination, primary.directory_identity,
                                                        primary.file_stamp, primary.sha256, side_outputs=proofs[:-1]))
                    for path, destination, proof in zip(paths, destinations, proofs, strict=True):
                        self.check_directory()
                        if _stamp(path) != proof.file_stamp:
                            raise ArtifactError("Artifact changed before publication")
                        _link_output(path, destination)
                        written += 1
                        if _stamp(destination) != proof.file_stamp:
                            raise ArtifactError("Artifact changed during publication")
            except FileExistsError as exc:
                if written:
                    raise ArtifactError("Çıktı seti kısmen yayımlandı. Mevcut dosyalar korundu.") from exc
                continue
            self.committed = destinations[-1]
            return self.committed, destinations[:-1]
        raise ArtifactError("Could not allocate unused names for the artifact set")

    def cleanup_success(self) -> None:
        """Never recurse into links/junctions/nested dirs; report cleanup errors."""
        if self.committed is None:
            raise ArtifactError("Uncommitted attempts must be retained for recovery")
        self.check_directory()
        for path, expected in self._owned.items():
            self.check_directory()
            if not path.exists() and not _is_link(path):
                continue  # Windows no-replace rename may have moved this owned file.
            if _is_link(path) or not path.is_file() or _identity(path) != expected:
                raise ArtifactError("Owned staging artifact changed; retained for recovery")
            path.unlink()
        self.directory.rmdir()
