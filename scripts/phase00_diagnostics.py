"""Offline Phase 00 diagnostics; never installs, repairs or downloads components."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from dataclasses import asdict
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def syntax_and_imports() -> dict:
    sources = [ROOT / "main.py", *sorted((ROOT / "youtube_downloader").rglob("*.py")),
               *sorted((ROOT / "tests").rglob("*.py")), *sorted((ROOT / "legacy").glob("*.py"))]
    for path in sources:
        ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path.relative_to(ROOT)))
    modules = ["main", "youtube_downloader"]
    modules += [".".join(p.relative_to(ROOT).with_suffix("").parts)
                for p in sorted((ROOT / "youtube_downloader").rglob("*.py"))
                if p.name != "__init__.py"]
    for name in modules:
        importlib.import_module(name)
    return {"syntax_files": len(sources), "imported_modules": len(modules),
            "legacy_imports": "not attempted: optional obsolete GUI dependencies"}


def dependency_health() -> list[dict]:
    from youtube_downloader.services.dependencies import DependencyService
    results = []
    for item in DependencyService().check_all():
        row = asdict(item)
        # Keep executable identity without exporting personal absolute paths.
        row["path"] = Path(item.path).name if item.path else ""
        results.append(row)
    return results


def ui_smoke() -> dict:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from youtube_downloader.ui.main_window import APP_STYLE, MainWindow
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(APP_STYLE)
    # Health is tested separately. Avoid external executables and startup repair prompts.
    with patch.object(MainWindow, "_refresh_dependencies", return_value=[]):
        window = MainWindow()
        window.show()
        app.processEvents()
        result = {"title": window.windowTitle(), "visible_offscreen": window.isVisible(),
                  "minimum_size": [window.minimumWidth(), window.minimumHeight()],
                  "cookie_default": window.cookies_combo.currentData(),
                  "active_threads": window._active_operation is not None}
        window.close()
        app.processEvents()
        result["closed_idle"] = not window.isVisible()
    return result


def media_smoke() -> dict:
    from youtube_downloader.services.compatibility import CompatibilityService
    from youtube_downloader.services.dependencies import DependencyService
    from youtube_downloader.services.media_probe import MediaProbeService
    deps = DependencyService()
    ffmpeg, ffprobe = deps.ffmpeg_path(), deps.ffprobe_path()
    if not ffmpeg or not ffprobe:
        return {"status": "not verified", "reason": "FFmpeg/FFprobe not discovered"}
    # Only newly created files inside an owned temporary directory are ever converted.
    (ROOT / ".pytest-tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="phase00-media-", dir=ROOT / ".pytest-tmp") as temp:
        source = Path(temp) / "synthetic.mkv"
        subprocess.run([ffmpeg, "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-f", "lavfi", "-i", "color=c=black:s=64x64:r=10:d=0.2",
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.2",
                        "-c:v", "mpeg4", "-c:a", "aac", str(source)], check=True, timeout=30)
        before = MediaProbeService(ffprobe).probe(source)
        original = source.read_bytes()
        output, after, converted = CompatibilityService(ffmpeg, ffprobe).ensure_universal_mp4(source)
        return {"source_probe": asdict(before), "output_probe": asdict(after),
                "converted": converted, "output_exists": output.is_file(),
                "synthetic_source_preserved": source.is_file() and source.read_bytes() == original,
                "user_files_used": False}


def inventory() -> dict:
    counts, sizes = Counter(), Counter()
    links = []
    for path in ROOT.rglob("*"):
        relative = path.relative_to(ROOT)
        if path.is_symlink():
            links.append(relative.as_posix())
            continue
        if path.is_file():
            group = relative.parts[0] if len(relative.parts) > 1 else "(root)"
            counts[group] += 1
            sizes[group] += path.stat().st_size
    return {"files_by_top_level": dict(sorted(counts.items())),
            "bytes_by_top_level": dict(sorted(sizes.items())), "symlinks": links}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("check", choices=["syntax-imports", "dependencies", "ui-smoke", "media-smoke", "inventory"])
    args = parser.parse_args()
    functions = {"syntax-imports": syntax_and_imports, "dependencies": dependency_health,
                 "ui-smoke": ui_smoke, "media-smoke": media_smoke, "inventory": inventory}
    print(json.dumps(functions[args.check](), indent=2, ensure_ascii=True))
