"""DEP-001: interrupted repairs must not silently select a mixed binary set."""

import os
from types import SimpleNamespace

import pytest

from youtube_downloader.services.dependencies import DependencyService
import youtube_downloader.services.dependencies as dependency_module


@pytest.fixture
def paths(monkeypatch, tmp_path):
    managed, portable, system = [tmp_path / name for name in ("managed", "portable", "system")]
    name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for directory in (managed, portable, system):
        directory.mkdir()
        (directory / name).write_bytes(b"synthetic-not-executed")
    monkeypatch.setattr(DependencyService, "user_bin_dir", staticmethod(lambda: managed))
    monkeypatch.setattr(DependencyService, "release_bin_dirs", staticmethod(lambda: [portable]))
    monkeypatch.setattr(dependency_module.shutil, "which", lambda *args, **kwargs: str(system / name))
    return SimpleNamespace(managed=managed, portable=portable, system=system, name=name)


def test_dep001_normal_discovery_still_prefers_existing_managed_binary(paths):
    assert not DependencyService.repair_recovery_pending()
    assert DependencyService.find_executable("ffmpeg") == str(paths.managed / paths.name)


@pytest.mark.parametrize("marker", ["active-lock", "rollback-lock", "crash-directory"])
def test_dep001_in_progress_or_interrupted_repair_uses_portable_fallback(paths, marker):
    if marker.endswith("lock"):
        (paths.managed / ".repair.lock").write_text(marker)
    else:
        (paths.managed / ".repair-interrupted").mkdir()
    assert DependencyService.repair_recovery_pending()
    assert DependencyService.find_executable("ffmpeg") == str(paths.portable / paths.name)


def test_dep001_interrupted_repair_uses_system_fallback_if_no_portable_binary(paths):
    (paths.managed / ".repair.lock").write_bytes(b"interrupted")
    (paths.portable / paths.name).unlink()
    assert DependencyService.find_executable("ffmpeg") == str(paths.system / paths.name)


def test_dep001_managed_binary_on_path_cannot_bypass_recovery_suppression(monkeypatch, paths):
    (paths.managed / ".repair.lock").write_bytes(b"interrupted")
    (paths.portable / paths.name).unlink()
    monkeypatch.setattr(dependency_module.shutil, "which", lambda *args, **kwargs: str(paths.managed / paths.name))
    assert DependencyService.find_executable("ffmpeg") is None


def test_dep001_health_status_reports_recovery_hint_even_with_working_fallback(monkeypatch, paths):
    (paths.managed / ".repair-interrupted").mkdir()
    monkeypatch.setattr(dependency_module.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(
        returncode=0, stdout="ffmpeg version synthetic-fallback", stderr="",
    ))
    status = DependencyService._check_executable("FFmpeg", "ffmpeg", required=True)
    assert status.available
    assert status.path == str(paths.portable / paths.name)
    assert "onarım" in status.hint.lower()
    assert "yedek" in status.hint.lower()
