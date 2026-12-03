from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from youtube_downloader.core.errors import InvalidEngineConfiguration, LocalDiagnostics


@dataclass(frozen=True, slots=True)
class EngineConfig:
    browser_cookies: str | None = None
    prefer_standalone: bool = False

    def __post_init__(self) -> None:
        browsers = {"chrome", "edge", "firefox", "brave"}
        if self.browser_cookies is not None and (
            not isinstance(self.browser_cookies, str) or self.browser_cookies not in browsers
        ):
            raise InvalidEngineConfiguration("Unsupported browser selection")


@dataclass(frozen=True, slots=True)
class EngineRuntime:
    ffmpeg: str | None = None
    ffprobe: str | None = None
    deno: str | None = None


def discover_runtime(dependencies) -> EngineRuntime:
    if hasattr(dependencies, "runtime_paths"):
        return EngineRuntime(*dependencies.runtime_paths())
    return EngineRuntime(dependencies.ffmpeg_path(), dependencies.ffprobe_path(), dependencies.deno_path())


def shared_options(config: EngineConfig, runtime: EngineRuntime, *, diagnostics: LocalDiagnostics | None = None) -> dict:
    options = {
        "logger": diagnostics if diagnostics is not None else LocalDiagnostics(),
        "quiet": True,
        "no_warnings": False,
        "socket_timeout": 20,
        "extractor_retries": 3,
        "retries": 5,
    }
    if runtime.ffmpeg:
        options["ffmpeg_location"] = str(Path(runtime.ffmpeg).parent)
    if runtime.deno:
        options["js_runtimes"] = {"deno": {"path": runtime.deno}}
    if config.browser_cookies is not None:
        options["cookiesfrombrowser"] = (config.browser_cookies, None, None, None)
    return options
