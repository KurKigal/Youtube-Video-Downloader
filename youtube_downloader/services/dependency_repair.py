from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Callable

import requests

from youtube_downloader.core.errors import redact_technical_detail
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.processes import run_owned


FFMPEG_ARCHIVE_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
FFMPEG_CHECKSUM_URL = FFMPEG_ARCHIVE_URL + ".sha256"
DENO_RELEASE_BASE = "https://github.com/denoland/deno/releases/latest/download"
_MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
_MAX_EXPANDED_BYTES = 2 * 1024 * 1024 * 1024
_MAX_MEMBERS = 10000
_COMPONENT_FILES = {"FFmpeg": "ffmpeg.exe", "FFprobe": "ffprobe.exe", "Deno": "deno.exe"}


@dataclass(frozen=True, slots=True)
class RepairProgress:
    component: str
    message: str
    percent: int


@dataclass(frozen=True, slots=True)
class RepairResult:
    success: bool
    installed: tuple[str, ...]
    failed: tuple[str, ...]
    details: str = ""


@dataclass(frozen=True, slots=True)
class _FileIdentity:
    device: int
    inode: int
    size: int
    digest: str


def _is_link(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction())


def _safe_path(path: Path) -> None:
    for item in (path, *path.parents):
        if _is_link(item):
            raise RuntimeError("Component path contains a symlink or junction")


def _identity(path: Path) -> _FileIdentity:
    _safe_path(path)
    before = path.stat(follow_symlinks=False)
    if not stat.S_ISREG(before.st_mode):
        raise RuntimeError("Component path is not a regular file")
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    after = path.stat(follow_symlinks=False)
    if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
        after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns
    ):
        raise RuntimeError("Component changed while checking its identity")
    return _FileIdentity(before.st_dev, before.st_ino, before.st_size, digest)


class DependencyRepairService:
    """Stage/verify complete repairs, then activate with ordinary-error rollback.

    Fixed-path replacement is not a multi-file atomic update. Interrupted
    transactions are excluded by discovery and retain backups for inspection;
    automatic crash recovery and noncooperating readers remain Phase 03 scope.
    """

    def __init__(self, dependencies: DependencyService | None = None):
        self.dependencies = dependencies or DependencyService()

    @staticmethod
    def _supports_repair() -> bool:
        return os.name == "nt"

    def repair(self, components: set[str],
               on_progress: Callable[[RepairProgress], None] | None = None, *,
               token: CancellationToken | None = None) -> RepairResult:
        token = token or CancellationToken()
        token.check()
        requested = set(components)
        if not self._supports_repair():
            return RepairResult(False, (), tuple(sorted(requested)),
                                "Otomatik kurulum şu anda yalnız Windows'ta destekleniyor.")
        if not requested or requested.difference(_COMPONENT_FILES):
            return RepairResult(False, (), tuple(sorted(requested)),
                                "Onarılacak desteklenen bileşen seçilmedi.")
        if requested.intersection({"FFmpeg", "FFprobe"}):
            requested.update({"FFmpeg", "FFprobe"})
        names = tuple(sorted(requested))
        try:
            return self._repair_transaction(names, on_progress, token)
        except OperationCancelled:
            raise
        except Exception as exc:
            return RepairResult(False, (), names, redact_technical_detail(str(exc)))

    def _repair_transaction(self, names: tuple[str, ...], on_progress,
                            token: CancellationToken) -> RepairResult:
        target = Path(os.path.abspath(self.dependencies.user_bin_dir()))
        _safe_path(target)
        target.mkdir(parents=True, exist_ok=True)
        _safe_path(target)
        if not target.is_dir():
            raise RuntimeError("Component destination is not a directory")
        target_identity = (target.stat().st_dev, target.stat().st_ino)
        lock = target / ".repair.lock"
        try:
            lock_handle = lock.open("xb")
        except FileExistsError as exc:
            raise RuntimeError("Repair lock exists. Another repair or interrupted recovery must be inspected first.") from exc
        lock_value = os.fstat(lock_handle.fileno())
        transaction: Path | None = None
        transaction_identity: tuple[int, int] | None = None
        preserve = False
        cleanup_messages: list[str] = []
        original_error: BaseException | None = None
        try:
            lock_handle.write(b"Phase 01 repair: retain interrupted transaction backups.\n")
            lock_handle.flush()
            if any(target.glob(".repair-*")):
                raise RuntimeError("Pending repair recovery directory exists; inspect its journal/backups before another repair.")
            token.check()
            transaction = Path(tempfile.mkdtemp(prefix=".repair-", dir=target))
            value = transaction.stat()
            transaction_identity = (value.st_dev, value.st_ino)
            candidates, backups = transaction / "candidates", transaction / "backups"
            candidates.mkdir()
            backups.mkdir()
            journal = {"version": 1, "state": "staging", "files": {}, "activated": []}
            self._write_journal(transaction, journal)
            staged: dict[str, Path] = {}
            if "FFmpeg" in names:
                staged.update(self._stage_ffmpeg(transaction, on_progress, token))
            if "Deno" in names:
                staged.update(self._stage_deno(transaction, on_progress, token))
            for filename, source in staged.items():
                token.check()
                _safe_path(source)
                shutil.copy2(source, candidates / filename)
            self._verify_set(candidates, staged.keys(), token)
            originals: dict[str, _FileIdentity | None] = {}
            prepared: dict[str, _FileIdentity] = {}
            for filename in staged:
                token.check()
                active = target / filename
                _safe_path(active)
                if active.exists():
                    before = _identity(active)
                    shutil.copy2(active, backups / filename)
                    if _identity(backups / filename).digest != before.digest or _identity(active) != before:
                        raise RuntimeError("Existing component changed while preserving its backup")
                    originals[filename] = before
                else:
                    originals[filename] = None
                prepared[filename] = _identity(candidates / filename)
                journal["files"][filename] = {
                    "had_original": originals[filename] is not None,
                    "original_sha256": originals[filename].digest if originals[filename] else None,
                    "candidate_sha256": prepared[filename].digest,
                }
            journal["state"] = "prepared"
            self._write_journal(transaction, journal)
            self._check_target(target, target_identity)
            for filename, previous in originals.items():
                self._check_destination(target / filename, previous)
            token.check()
            activated: list[str] = []
            with token.finalize():
                # This is one commit decision. Late cancellation cannot undo it.
                # Its bounded probes/rollback use a fresh uncancelled token.
                try:
                    journal["state"] = "activating"
                    self._write_journal(transaction, journal)
                    for filename in staged:
                        self._check_target(target, target_identity)
                        active = target / filename
                        previous = originals[filename]
                        self._check_destination(active, previous)
                        if previous is None:
                            os.link(candidates / filename, active, follow_symlinks=False)
                        else:
                            os.replace(candidates / filename, active)
                        activated.append(filename)
                        journal["activated"] = list(activated)
                        self._write_journal(transaction, journal)
                    self._verify_set(target, staged.keys(), CancellationToken())
                    journal["state"] = "committed"
                    self._write_journal(transaction, journal)
                except BaseException as exc:
                    errors = self._rollback(target, target_identity, backups, activated, originals, prepared)
                    if errors:
                        preserve = True
                        journal["state"] = "rollback_failed"
                        journal["rollback_errors"] = errors
                        try:
                            self._write_journal(transaction, journal)
                        except OSError:
                            pass
                        guidance = ("Rollback incomplete; manual recovery required. Keep " + transaction.name
                                    + "/backups and its transaction.json. " + "; ".join(errors))
                        if isinstance(exc, Exception):
                            raise RuntimeError(f"{exc}; {guidance}") from exc
                        exc.add_note(guidance)
                    raise
        except BaseException as exc:
            original_error = exc
        finally:
            if transaction is not None and not preserve:
                try:
                    self._cleanup_transaction(transaction, transaction_identity)
                except Exception as exc:
                    cleanup_messages.append(f"Repair staging cleanup incomplete; retain {transaction.name}: {exc}")
            try:
                lock_handle.close()
            except OSError as exc:
                cleanup_messages.append(f"Repair lock close failed: {exc}")
            if not preserve:
                try:
                    current = lock.stat(follow_symlinks=False)
                    if not _is_link(lock) and (current.st_dev, current.st_ino) == (lock_value.st_dev, lock_value.st_ino):
                        lock.unlink()
                    else:
                        cleanup_messages.append("Repair lock identity changed; it was preserved.")
                except OSError as exc:
                    cleanup_messages.append(f"Repair lock cleanup failed: {exc}")
        if original_error is not None:
            if cleanup_messages:
                original_error.add_note("; ".join(cleanup_messages))
                if isinstance(original_error, Exception) and not isinstance(original_error, OperationCancelled):
                    raise RuntimeError(f"{original_error}; {'; '.join(cleanup_messages)}") from original_error
            raise original_error
        def recovery_remains() -> bool:
            try:
                return lock.exists() or lock.is_symlink() or any(target.glob(".repair-*"))
            except OSError as exc:
                cleanup_messages.append(f"Could not establish repair recovery state: {exc}")
                return True

        pending = recovery_remains()
        if not pending:
            for name in names:
                try:
                    self._emit(on_progress, name, f"{name} hazır.", 100)
                except Exception as exc:
                    cleanup_messages.append(f"Repair committed; terminal progress callback failed: {exc}")
                    break
            pending = recovery_remains()
        if pending:
            cleanup_messages.append("Repair bytes committed, but pending recovery still disables user-local components. "
                                    "Keep the transaction backups and inspect recovery before using this set.")
            return RepairResult(False, names, names, redact_technical_detail("; ".join(cleanup_messages)))
        return RepairResult(True, names, (), redact_technical_detail("; ".join(cleanup_messages)))

    @staticmethod
    def _check_target(target: Path, expected: tuple[int, int]) -> None:
        _safe_path(target)
        value = target.stat()
        if (value.st_dev, value.st_ino) != expected:
            raise RuntimeError("Component directory changed during repair")

    @staticmethod
    def _check_destination(active: Path, previous: _FileIdentity | None) -> None:
        _safe_path(active)
        if previous is None:
            if active.exists():
                raise RuntimeError("New component destination appeared before activation")
        elif _identity(active) != previous:
            raise RuntimeError("Existing component changed before activation")

    @staticmethod
    def _write_journal(transaction: Path, journal: dict) -> None:
        # Inspection aid; this is not a power-loss durability guarantee.
        with (transaction / "transaction.json").open("w", encoding="utf-8") as handle:
            json.dump(journal, handle, indent=2)
            handle.flush()
            os.fsync(handle.fileno())

    @staticmethod
    def _cleanup_transaction(transaction: Path, expected: tuple[int, int] | None) -> None:
        _safe_path(transaction)
        value = transaction.stat()
        if (value.st_dev, value.st_ino) != expected:
            raise OSError("Repair staging directory changed; preserve it for inspection")
        shutil.rmtree(transaction)

    @classmethod
    def _rollback(cls, target, target_identity, backups, activated, originals, prepared) -> list[str]:
        errors: list[str] = []
        for filename in reversed(activated):
            try:
                cls._check_target(target, target_identity)
                active = target / filename
                if _identity(active) != prepared[filename]:
                    raise RuntimeError("Activated destination changed externally; it was preserved")
                if originals[filename] is not None:
                    backup = backups / filename
                    saved = _identity(backup)
                    if saved.digest != originals[filename].digest or saved.size != originals[filename].size:
                        raise RuntimeError("Preserved backup changed; refused unsafe rollback")
                    os.replace(backup, active)
                    if _identity(active).digest != originals[filename].digest:
                        raise RuntimeError("Restored backup failed verification")
                else:
                    active.unlink()
            except Exception as exc:
                errors.append(f"{filename}: {exc}")
        return errors

    def _stage_ffmpeg(self, transaction: Path, on_progress, token: CancellationToken) -> dict[str, Path]:
        self._emit(on_progress, "FFmpeg", "FFmpeg paketi hazırlanıyor…", 3)
        archive = transaction / "ffmpeg.zip"
        self._download_verified(FFMPEG_ARCHIVE_URL, FFMPEG_CHECKSUM_URL, archive,
                                component="FFmpeg", on_progress=on_progress,
                                start_percent=5, end_percent=75, token=token)
        extracted = transaction / "ffmpeg-extracted"
        self._extract_safe(archive, extracted, token)
        result = {name: self._find_file(extracted, name) for name in ("ffmpeg.exe", "ffprobe.exe")}
        if not all(result.values()):
            raise RuntimeError("İndirilen pakette ffmpeg.exe veya ffprobe.exe bulunamadı")
        return result

    def _stage_deno(self, transaction: Path, on_progress, token: CancellationToken) -> dict[str, Path]:
        filename = f"deno-{self._deno_architecture()}-pc-windows-msvc.zip"
        url = f"{DENO_RELEASE_BASE}/{filename}"
        self._emit(on_progress, "Deno", "Deno paketi hazırlanıyor…", 3)
        archive = transaction / "deno.zip"
        self._download_verified(url, url + ".sha256sum", archive, component="Deno", on_progress=on_progress,
                                start_percent=5, end_percent=80, token=token)
        extracted = transaction / "deno-extracted"
        self._extract_safe(archive, extracted, token)
        deno = self._find_file(extracted, "deno.exe")
        if deno is None:
            raise RuntimeError("İndirilen pakette deno.exe bulunamadı")
        return {"deno.exe": deno}

    @staticmethod
    def _deno_architecture() -> str:
        machine = platform.machine().lower()
        if machine in {"amd64", "x86_64", "x64"}:
            return "x86_64"
        if machine in {"arm64", "aarch64"}:
            return "aarch64"
        raise RuntimeError(f"Desteklenmeyen Windows mimarisi: {platform.machine()}")

    def _download_verified(self, url, checksum_url, destination, *, component, on_progress,
                           start_percent, end_percent, token: CancellationToken | None = None) -> None:
        token = token or CancellationToken()
        token.check()
        expected = self._fetch_checksum(checksum_url, token=token)
        digest = hashlib.sha256()
        created = False
        identity = None
        try:
            with requests.get(url, stream=True, timeout=(5, 5)) as response:
                response.raise_for_status()
                total = int(response.headers.get("content-length") or 0)
                if total > _MAX_ARCHIVE_BYTES:
                    raise RuntimeError("Component archive exceeds the size limit")
                downloaded = 0
                token.check()
                with destination.open("xb") as handle:
                    created = True
                    value = os.fstat(handle.fileno())
                    identity = (value.st_dev, value.st_ino)
                    for chunk in response.iter_content(chunk_size=64 * 1024):
                        token.check()
                        if not chunk:
                            continue
                        downloaded += len(chunk)
                        if downloaded > _MAX_ARCHIVE_BYTES:
                            raise RuntimeError("Component archive exceeds the size limit")
                        handle.write(chunk)
                        digest.update(chunk)
                        if total:
                            ratio = min(downloaded / total, 1.0)
                            percent = start_percent + int((end_percent - start_percent) * ratio)
                            self._emit(on_progress, component, f"{component} indiriliyor… %{int(ratio * 100)}", percent)
            token.check()
            if digest.hexdigest().lower() != expected.lower():
                raise RuntimeError("İndirilen dosyanın SHA-256 doğrulaması başarısız oldu")
        except BaseException as exc:
            if created:
                try:
                    value = destination.stat(follow_symlinks=False)
                    if not _is_link(destination) and (value.st_dev, value.st_ino) == identity:
                        destination.unlink()
                except OSError as cleanup:
                    exc.add_note(f"Owned partial archive cleanup failed: {cleanup}")
            if isinstance(exc, requests.RequestException):
                raise RuntimeError(f"İndirme başarısız: {redact_technical_detail(str(exc))}") from exc
            raise

    @staticmethod
    def _fetch_checksum(url: str, *, token: CancellationToken | None = None) -> str:
        token = token or CancellationToken()
        token.check()
        try:
            response = requests.get(url, timeout=(5, 5))
            response.raise_for_status()
            text = response.text.strip()
            if len(text) > 256 * 1024:
                raise RuntimeError("Checksum response exceeds the size limit")
        except requests.RequestException as exc:
            raise RuntimeError(f"Checksum alınamadı: {redact_technical_detail(str(exc))}") from exc
        finally:
            if "response" in locals() and hasattr(response, "close"):
                response.close()
        token.check()
        matches = re.findall(r"(?i)(?<![0-9a-f])([0-9a-f]{64})(?![0-9a-f])", text)
        unique = list(dict.fromkeys(match.lower() for match in matches))
        if len(unique) != 1:
            raise RuntimeError("Checksum dosyasında geçerli tek bir SHA-256 değeri bulunamadı")
        return unique[0]

    @staticmethod
    def _extract_safe(archive: Path, destination: Path, token: CancellationToken) -> None:
        token.check()
        destination.mkdir()
        with zipfile.ZipFile(archive) as bundle:
            members = bundle.infolist()
            if len(members) > _MAX_MEMBERS or sum(item.file_size for item in members) > _MAX_EXPANDED_BYTES:
                raise RuntimeError("Component archive exceeds extraction limits")
            seen: set[str] = set()
            validated = []
            for item in members:
                token.check()
                original_name = item.orig_filename
                name = item.filename.replace("\\", "/")
                relative = PurePosixPath(name)
                if (not name or any(ord(char) < 32 or ord(char) == 127 for char in original_name)
                        or any(char in '<>:"|?*' for char in name)
                        or relative.is_absolute() or ".." in relative.parts
                        or any(part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                               for part in relative.parts)
                        or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1
                        or item.file_size > _MAX_ARCHIVE_BYTES):
                    raise RuntimeError("Unsafe component archive member")
                key = str(relative).casefold()
                if key in seen:
                    raise RuntimeError("Duplicate component archive member")
                seen.add(key)
                output = destination.joinpath(*relative.parts)
                if not output.resolve().is_relative_to(destination.resolve()):
                    raise RuntimeError("Component archive member escapes staging")
                validated.append((item, output))
            for item, output in validated:
                token.check()
                if item.is_dir():
                    output.mkdir(parents=True, exist_ok=True)
                    continue
                output.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(item) as source, output.open("xb") as target:
                    copied = 0
                    while True:
                        token.check()
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        copied += len(chunk)
                        if copied > item.file_size or copied > _MAX_ARCHIVE_BYTES:
                            raise RuntimeError("Component archive member exceeds declared size")
                        target.write(chunk)

    @staticmethod
    def _find_file(root: Path, filename: str) -> Path | None:
        matches = [item for item in root.rglob(filename) if item.is_file()]
        if len(matches) > 1:
            raise RuntimeError(f"Multiple extracted matches for {filename}")
        return matches[0] if matches else None

    def _verify_set(self, directory: Path, filenames, token: CancellationToken) -> None:
        versions: dict[str, str] = {}
        for filename in filenames:
            token.check()
            path = directory / filename
            _identity(path)
            arguments = ("-version",) if filename in {"ffmpeg.exe", "ffprobe.exe"} else ("--version",)
            line = self._verify_executable(path, arguments, token=token)
            prefix = re.escape(path.stem) + (r" version" if filename != "deno.exe" else "")
            match = re.match(rf"^{prefix}\s+(\S+)", line, re.IGNORECASE)
            if not match:
                raise RuntimeError(f"Unexpected executable identity for {filename}")
            versions[filename] = match.group(1)
        if "ffmpeg.exe" in versions and versions["ffmpeg.exe"] != versions.get("ffprobe.exe"):
            raise RuntimeError("FFmpeg and FFprobe are not a compatible version set")
        token.check()

    @staticmethod
    def _verify_executable(path: Path, version_args: tuple[str, ...], *,
                           token: CancellationToken | None = None) -> str:
        completed = run_owned([str(path), *version_args], token, timeout=10)
        if completed.returncode != 0:
            detail = (completed.stderr or completed.stdout or "").strip().splitlines()
            suffix = f": {redact_technical_detail(detail[0])}" if detail else ""
            raise RuntimeError(f"{path.name} çalıştırılamadı{suffix}")
        lines = (completed.stdout or completed.stderr or "").strip().splitlines()
        if not lines:
            raise RuntimeError(f"{path.name} did not report an executable version")
        return lines[0]

    @staticmethod
    def _emit(callback, component: str, message: str, percent: int) -> None:
        if callback:
            callback(RepairProgress(component, message, max(0, min(percent, 100))))
