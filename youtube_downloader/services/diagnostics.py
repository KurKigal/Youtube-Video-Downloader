from __future__ import annotations

from collections import deque
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import re
from threading import RLock

from youtube_downloader.core.errors import ErrorCode, redact_technical_detail
from youtube_downloader.services.component_store import safe_path


_OPERATIONS = {"analysis", "download", "repair"}
_EVENTS = {"started", "completed", "cancelled", "failed", "cancel_requested"}
_VERSION = re.compile(r"^([nv]?[0-9]{1,8}(?:\.[0-9]{1,8}){1,4}(?:-rc[0-9]{1,3})?)(?=$|[^\w.])", re.IGNORECASE)


def public_version(value: str) -> str:
    """Only a version token from the beginning of a known probe banner is exportable."""
    value = redact_technical_detail(value).strip()
    for prefix in ("ffmpeg version ", "ffprobe version ", "deno "):
        if value.lower().startswith(prefix):
            value = value[len(prefix):]
            break
    match = _VERSION.match(value)
    return match[1] if match else "—"


class _QuietHandler(RotatingFileHandler):
    failed = False

    def handleError(self, record):  # noqa: N802 - logging API name
        self.failed = True


class Diagnostics:
    """Bounded, opt-local event log that accepts identifiers instead of diagnostic text."""

    def __init__(self, directory: Path, *, max_bytes=128 * 1024, backups=2):
        self.directory = directory
        self._max_bytes = max_bytes
        self._backups = backups
        self._lock = RLock()
        self._errors: deque[str] = deque(maxlen=8)

    @property
    def paths(self) -> tuple[Path, ...]:
        return (self.directory / "desktop.log", *(self.directory / f"desktop.log.{i}" for i in range(1, self._backups + 1)))

    @property
    def recent_errors(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(dict.fromkeys(reversed(self._errors)))

    def prepare_directory(self) -> Path:
        safe_path(self.directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        safe_path(self.directory)
        return self.directory

    def _check_targets(self) -> None:
        for path in self.paths:
            safe_path(path)
            if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
                raise OSError("Unexpected diagnostic file type")

    def record(self, operation: str, event: str, error: ErrorCode | None = None) -> bool:
        if not isinstance(operation, str) or operation not in _OPERATIONS or not isinstance(event, str) or event not in _EVENTS:
            return False
        code = error.value if isinstance(error, ErrorCode) else ErrorCode.UNKNOWN.value if error is not None else ""
        with self._lock:
            if code:
                self._errors.append(code)
            try:
                self.prepare_directory()
                self._check_targets()
                handler = _QuietHandler(self.paths[0], maxBytes=self._max_bytes, backupCount=self._backups,
                                        encoding="utf-8", delay=True)
                try:
                    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%Y-%m-%dT%H:%M:%S"))
                    line = redact_technical_detail(" ".join(filter(None, (operation, event, code))))
                    handler.handle(logging.LogRecord("desktop", logging.INFO, "", 0, line, (), None))
                    return not handler.failed
                finally:
                    handler.close()
            except Exception:
                return False

    def clear(self) -> None:
        with self._lock:
            self._check_targets()
            for path in self.paths:
                path.unlink(missing_ok=True)
            self._errors.clear()
