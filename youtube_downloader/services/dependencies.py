from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from .component_store import ComponentStore


APP_DIR_NAME = "YouTube-Downloader-V2"


@dataclass(frozen=True, slots=True)
class DependencyStatus:
    name: str
    available: bool
    version: str = ""
    path: str = ""
    required: bool = True
    hint: str = ""
    source: str = ""


class DependencyService:
    @cached_property
    def managed_store(self) -> ComponentStore:
        return ComponentStore(self.user_data_dir() / "components")

    def managed_snapshot(self) -> dict:
        return self.managed_store.snapshot()[0]

    def standalone_path(self) -> str | None:
        engine = self.managed_snapshot().get("yt-dlp")
        return str(self.managed_store.path(engine, "yt-dlp.exe")) if engine else None

    def runtime_paths(self, active: dict | None = None) -> tuple[str | None, str | None, str | None]:
        active = self.managed_snapshot() if active is None else active
        ffmpeg = active.get("FFmpeg")
        deno = active.get("Deno")
        pair = (tuple(str(self.managed_store.path(ffmpeg, f"{name}.exe")) for name in ("ffmpeg", "ffprobe"))
                if ffmpeg else (self.find_executable("ffmpeg"), self.find_executable("ffprobe")))
        return *pair, str(self.managed_store.path(deno, "deno.exe")) if deno else self.find_executable("deno")

    def check_all(self) -> list[DependencyStatus]:
        active, _, recovered = self.managed_store.snapshot()
        ffmpeg, ffprobe, deno = self.runtime_paths(active)
        engine = active.get("yt-dlp")
        statuses = [
            self._check_python_package("yt-dlp", "yt_dlp", required=True),
            self._check_python_package("yt-dlp-ejs", "yt_dlp_ejs", required=True),
            self._check_executable("FFmpeg", "ffmpeg", required=True, resolved_path=ffmpeg,
                                   source="Yönetilen" if "FFmpeg" in active else "Harici"),
            self._check_executable("FFprobe", "ffprobe", required=True, resolved_path=ffprobe,
                                   source="Yönetilen" if "FFmpeg" in active else "Harici"),
            self._check_executable(
                "Deno",
                "deno",
                required=True,
                hint="YouTube formatlarının eksiksiz çözümlenmesi için Deno gerekir.",
                resolved_path=deno,
                source="Yönetilen" if "Deno" in active else "Harici",
            ),
        ]
        if engine:
            engine_path = str(self.managed_store.path(engine, "yt-dlp.exe"))
            standalone = self._check_executable("Bağımsız yt-dlp", "yt-dlp", False, resolved_path=engine_path,
                                                source="Yönetilen", hint="Önceki nesil etkin" if recovered else "")
            statuses.extend((standalone, DependencyStatus("Bağımsız EJS", standalone.available and statuses[-1].available,
                                                           engine["version"], required=False,
                                                           hint="YouTube doğrulama testi ayrı yapılır.",
                                                           source="Resmî yt-dlp içinde")))
        else:
            statuses.append(DependencyStatus("Bağımsız yt-dlp", False, required=False,
                                             hint="Yönetilen kurulum yok"))
        external_engine = self.find_executable("yt-dlp")
        if external_engine:
            statuses.append(self._check_executable("Harici yt-dlp", "yt-dlp", False,
                                                   resolved_path=external_engine,
                                                   hint="Uygulama bu çalıştırılabilir dosyayı motor olarak seçmez."))
        if recovered:
            statuses.append(DependencyStatus("Yönetilen bileşen nesli", bool(active), required=False,
                                             hint="Etkin nesil doğrulanamadı. Önceki geçerli seçim kullanılıyor."))
        return statuses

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
        return self.runtime_paths()[2]

    def ffmpeg_path(self) -> str | None:
        return self.runtime_paths()[0]

    def ffprobe_path(self) -> str | None:
        return self.runtime_paths()[1]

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
    def _check_executable(cls, name: str, command: str, required: bool, hint: str = "", *,
                          resolved_path: str | None = None, source: str = "Harici") -> DependencyStatus:
        if cls.repair_recovery_pending():
            recovery_hint = "Yarım kalan veya etkin onarım bulundu. Kullanıcı-yerel bileşenler kullanılmıyor; kurtarma yedeklerini koruyun."
            hint = f"{hint} {recovery_hint}".strip()
        path = resolved_path or cls.find_executable(command)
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
            available = completed.returncode == 0 and bool(version)
            if available and command in {"ffmpeg", "ffprobe"}:
                available = version.lower().startswith(f"{command} version ")
            if available and command == "deno":
                match = re.match(r"deno (\d+)\.(\d+)\.(\d+)", version)
                available = bool(match and tuple(map(int, match.groups())) >= (2, 3, 0))
        except Exception:
            version = ""
            available = False
        return DependencyStatus(name, available, version=version, path=str(Path(path)), required=required,
                                hint=hint, source=source)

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
        return DependencyStatus(name, True, version=version, required=required, source="Gömülü Python")
