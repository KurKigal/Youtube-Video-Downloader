from __future__ import annotations

import importlib.util
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


APP_DIR_NAME = "YouTube-Downloader-V2"


@dataclass(frozen=True, slots=True)
class DependencyStatus:
    name: str
    available: bool
    version: str = ""
    path: str = ""
    required: bool = True
    hint: str = ""


class DependencyService:
    def check_all(self) -> list[DependencyStatus]:
        return [
            self._check_python_package("yt-dlp", "yt_dlp", required=True),
            self._check_python_package("yt-dlp-ejs", "yt_dlp_ejs", required=True),
            self._check_executable("FFmpeg", "ffmpeg", required=True),
            self._check_executable("FFprobe", "ffprobe", required=True),
            self._check_executable(
                "Deno",
                "deno",
                required=True,
                hint="YouTube formatlarının eksiksiz çözümlenmesi için Deno gerekir.",
            ),
        ]

    @staticmethod
    def user_data_dir() -> Path:
        if os.name == "nt":
            root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
            return root / APP_DIR_NAME
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        return root / APP_DIR_NAME

    @classmethod
    def user_bin_dir(cls) -> Path:
        return cls.user_data_dir() / "bin"

    @staticmethod
    def release_bin_dirs() -> list[Path]:
        dirs: list[Path] = []
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            dirs.extend([exe_dir / "bin", exe_dir])
        else:
            project_root = Path(__file__).resolve().parents[2]
            dirs.extend([project_root / "bin", project_root])
        return dirs

    @classmethod
    def candidate_bin_dirs(cls) -> list[Path]:
        # User-local repaired components take priority, then portable release-local
        # components, then PATH. Never discover a possibly mixed repair set.
        managed = [] if cls.repair_recovery_pending() else [cls.user_bin_dir()]
        return [*managed, *cls.release_bin_dirs()]

    @classmethod
    def repair_recovery_pending(cls) -> bool:
        root = cls.user_bin_dir()
        try:
            lock = root / ".repair.lock"
            return lock.exists() or lock.is_symlink() or any(root.glob(".repair-*"))
        except OSError:
            # An unreadable transaction state must not be treated as healthy.
            return True

    @classmethod
    def _is_managed_path(cls, path: str | Path) -> bool:
        try:
            candidate = Path(os.path.abspath(path))
            root = Path(os.path.abspath(cls.user_bin_dir()))
            return candidate.is_relative_to(root) or candidate.resolve().is_relative_to(root.resolve())
        except (OSError, RuntimeError):
            return True

    @classmethod
    def find_executable(cls, command: str) -> str | None:
        suffix = ".exe" if os.name == "nt" else ""
        executable_name = command if command.endswith(suffix) else f"{command}{suffix}"
        pending = cls.repair_recovery_pending()
        for directory in cls.candidate_bin_dirs():
            candidate = directory / executable_name
            if candidate.is_file() and not (pending and cls._is_managed_path(candidate)):
                return str(candidate)
        path = shutil.which(command)
        if path and pending and cls._is_managed_path(path):
            # A user may also have put the managed directory on PATH.
            safe_search = os.pathsep.join(item for item in os.get_exec_path() if not cls._is_managed_path(item))
            path = shutil.which(command, path=safe_search)
        return None if path and pending and cls._is_managed_path(path) else path

    def deno_path(self) -> str | None:
        return self.find_executable("deno")

    def ffmpeg_path(self) -> str | None:
        return self.find_executable("ffmpeg")

    def ffprobe_path(self) -> str | None:
        return self.find_executable("ffprobe")

    @staticmethod
    def version_args(command: str) -> tuple[str, ...]:
        """Return the version flag expected by each runtime.

        FFmpeg and FFprobe use the single-dash ``-version`` option, while Deno
        uses the conventional ``--version`` option. Treating them all the same
        caused valid FFmpeg installations to be reported as missing.
        """
        stem = Path(command).stem.lower()
        if stem in {"ffmpeg", "ffprobe"}:
            return ("-version",)
        return ("--version",)

    @classmethod
    def _check_executable(cls, name: str, command: str, required: bool, hint: str = "") -> DependencyStatus:
        if cls.repair_recovery_pending():
            recovery_hint = "Yarım kalan veya etkin onarım bulundu. Kullanıcı-yerel bileşenler kullanılmıyor; kurtarma yedeklerini koruyun."
            hint = f"{hint} {recovery_hint}".strip()
        path = cls.find_executable(command)
        if not path:
            return DependencyStatus(name, False, required=required, hint=hint)
        try:
            completed = subprocess.run(
                [path, *cls.version_args(command)],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            first_line = (completed.stdout or completed.stderr).strip().splitlines()
            version = first_line[0] if first_line else ""
            available = completed.returncode == 0
        except Exception:
            version = ""
            available = False
        return DependencyStatus(name, available, version=version, path=str(Path(path)), required=required, hint=hint)

    @staticmethod
    def _check_python_package(name: str, module: str, required: bool) -> DependencyStatus:
        spec = importlib.util.find_spec(module)
        if spec is None:
            return DependencyStatus(name, False, required=required)
        version = ""
        try:
            from importlib.metadata import version as package_version
            version = package_version(name)
        except Exception:
            pass
        return DependencyStatus(name, True, version=version, required=required)
