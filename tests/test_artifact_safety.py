"""DATA-001: synthetic sentinels, explicit ownership and no-clobber commits."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
import os
import subprocess

import pytest

from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from youtube_downloader.services.artifacts import ArtifactError, AttemptArtifacts
from youtube_downloader.services.compatibility import CompatibilityService
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.media_probe import ProbeResult


INPUT = ProbeResult("matroska,webm", "vp9", "opus", 64, 64, 10, .2, 44100, 1)
OUTPUT = ProbeResult("mov,mp4", "h264", "aac", 64, 64, 10, .2, 44100, 1)


@pytest.fixture
def synthetic_converter(monkeypatch):
    service = CompatibilityService("fake-ffmpeg", "fake-ffprobe")
    monkeypatch.setattr(service.probe_service, "probe", lambda path, **kwargs: OUTPUT if path.name.startswith("converted-") else INPUT)

    def convert(args, token=None, **kwargs):
        assert "-n" in args and "-y" not in args and "0:V:0" in args
        path = Path(args[-1])
        if path.exists():
            return subprocess.CompletedProcess(args, 1, "", "already exists")
        path.write_bytes(b"validated synthetic conversion")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr("youtube_downloader.services.compatibility.run_owned", convert)
    return service


@pytest.mark.parametrize("extension", [".webm", ".mp4"])
def test_data001_conversion_preserves_source_sibling_and_old_backup(tmp_path, synthetic_converter, extension):
    source = tmp_path / f"Türkçe ve boşluk{extension}"
    source.write_bytes(b"owner source")
    sibling = source.with_suffix(".mp4")
    if sibling != source:
        sibling.write_bytes(b"owner MP4")
    backup = source.with_suffix(".mp4.old")
    backup.write_bytes(b"owner backup")
    result, _, converted = synthetic_converter.ensure_universal_mp4(source)
    assert converted and result != source and result != sibling
    assert result.read_bytes() == b"validated synthetic conversion"
    assert source.read_bytes() == b"owner source"
    assert backup.read_bytes() == b"owner backup"
    if sibling != source:
        assert sibling.read_bytes() == b"owner MP4"


def test_data001_existing_temporary_sentinel_is_not_overwritten(tmp_path, synthetic_converter, monkeypatch):
    artifacts = AttemptArtifacts(tmp_path)
    source = artifacts.directory / "source.webm"
    source.write_bytes(b"owned source")
    temporary = artifacts.directory / "converted-fixed.mp4"
    temporary.write_bytes(b"existing temp sentinel")
    monkeypatch.setattr("youtube_downloader.services.compatibility.uuid.uuid4", lambda: SimpleNamespace(hex="fixed"))
    with pytest.raises(RuntimeError, match="FFmpeg"):
        synthetic_converter.prepare_universal_mp4(source, artifacts)
    assert temporary.read_bytes() == b"existing temp sentinel"
    assert source.read_bytes() == b"owned source"


@pytest.mark.parametrize("failure", ["before-output", "partial-output", "empty-output", "probe", "cancel"])
def test_data001_conversion_failure_retains_source_and_user_sentinels(tmp_path, synthetic_converter, monkeypatch, failure):
    source = tmp_path / "source.webm"
    source.write_bytes(b"owner input")
    destination = source.with_suffix(".mp4")
    destination.write_bytes(b"owner destination")
    token = CancellationToken()

    def fail(args, operation=None, **kwargs):
        if failure != "before-output":
            Path(args[-1]).write_bytes(b"" if failure == "empty-output" else b"partial")
        if failure == "cancel":
            token.cancel()
            token.check()
        return subprocess.CompletedProcess(args, 0 if failure in {"empty-output", "probe"} else 1, "", "synthetic failure")

    monkeypatch.setattr("youtube_downloader.services.compatibility.run_owned", fail)
    if failure == "probe":
        def probe(path, **kwargs):
            if path.name.startswith("converted-"):
                raise RuntimeError("synthetic probe failed")
            return INPUT
        monkeypatch.setattr(synthetic_converter.probe_service, "probe", probe)
    with pytest.raises((RuntimeError, ArtifactError, OperationCancelled)):
        synthetic_converter.ensure_universal_mp4(source, token=token)
    assert source.read_bytes() == b"owner input"
    assert destination.read_bytes() == b"owner destination"


def test_data001_collision_created_during_publication_is_preserved(tmp_path, monkeypatch):
    artifacts = AttemptArtifacts(tmp_path)
    source = artifacts.directory / "source.mp4"
    source.write_bytes(b"new output")
    original_link = os.link
    injected = False

    def raced_link(src, destination, **kwargs):
        nonlocal injected
        if not injected:
            injected = True
            Path(destination).write_bytes(b"racing owner")
            raise FileExistsError(destination)
        return original_link(src, destination, **kwargs)

    monkeypatch.setattr("youtube_downloader.services.artifacts.os.link", raced_link)
    output = artifacts.publish(source)
    assert output.name == "source (1).mp4"
    assert (tmp_path / "source.mp4").read_bytes() == b"racing owner"
    assert output.read_bytes() == b"new output"


def test_data001_concurrent_operations_publish_distinct_names(tmp_path):
    attempts = [AttemptArtifacts(tmp_path) for _ in range(2)]
    for i, attempt in enumerate(attempts):
        (attempt.directory / "same.mp4").write_bytes(bytes([i + 1]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda attempt: attempt.publish(attempt.directory / "same.mp4"), attempts))
    assert len(set(results)) == 2
    assert {path.read_bytes() for path in results} == {b"\x01", b"\x02"}


@pytest.mark.skipif(os.name != "nt", reason="Windows no-replace rename fallback")
def test_data001_windows_rename_fallback_does_not_clobber_existing_destination(tmp_path, monkeypatch):
    artifacts = AttemptArtifacts(tmp_path)
    source = artifacts.directory / "clip.mp4"
    source.write_bytes(b"staged valid output")
    existing = tmp_path / source.name
    existing.write_bytes(b"existing sentinel")

    def unavailable(*args, **kwargs):
        raise OSError("hard links unavailable")

    monkeypatch.setattr("youtube_downloader.services.artifacts.os.link", unavailable)
    output = artifacts.publish(source)
    assert output.name == "clip (1).mp4"
    assert output.read_bytes() == b"staged valid output"
    assert existing.read_bytes() == b"existing sentinel"


@pytest.mark.parametrize("error", [PermissionError, OSError])
def test_data001_failed_promotion_preserves_recoverable_source(tmp_path, monkeypatch, error):
    artifacts = AttemptArtifacts(tmp_path)
    source = artifacts.directory / "source.mp4"
    source.write_bytes(b"recoverable")
    def fail(*args, **kwargs):
        raise error("synthetic publication failure")
    monkeypatch.setattr("youtube_downloader.services.artifacts.os.link", fail)
    monkeypatch.setattr("youtube_downloader.services.artifacts.os.rename", fail)
    with pytest.raises((ArtifactError, OSError)):
        artifacts.publish(source)
    assert source.read_bytes() == b"recoverable"
    assert not (tmp_path / "source.mp4").exists()


def test_data001_cleanup_removes_only_explicitly_owned_files(tmp_path):
    artifacts = AttemptArtifacts(tmp_path)
    source = artifacts.directory / "source.mp4"
    source.write_bytes(b"owned")
    unexpected = artifacts.directory / "unknown.txt"
    unexpected.write_bytes(b"unadopted sentinel")
    output = artifacts.publish(source)
    with pytest.raises(OSError):
        artifacts.cleanup_success()
    assert unexpected.read_bytes() == b"unadopted sentinel"
    assert output.read_bytes() == b"owned"


def test_data001_substituted_owned_file_is_not_cleaned(tmp_path):
    artifacts = AttemptArtifacts(tmp_path)
    source = artifacts.directory / "source.mp4"
    source.write_bytes(b"owned")
    output = artifacts.publish(source)
    source.unlink()
    source.write_bytes(b"substituted sentinel")
    with pytest.raises(ArtifactError, match="changed"):
        artifacts.cleanup_success()
    assert source.read_bytes() == b"substituted sentinel"
    assert output.read_bytes() == b"owned"


def test_data001_symlink_is_rejected_without_touching_target(tmp_path):
    artifacts = AttemptArtifacts(tmp_path)
    target = tmp_path / "owner.mp4"
    target.write_bytes(b"owner sentinel")
    linked = artifacts.directory / "linked.mp4"
    try:
        linked.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"OS does not permit test symlink creation: {type(exc).__name__}")
    with pytest.raises(ArtifactError):
        artifacts.publish(linked)
    assert target.read_bytes() == b"owner sentinel"


def test_data001_native_ffmpeg_conversion_preserves_all_owner_files(tmp_path):
    deps = DependencyService()
    ffmpeg, ffprobe = deps.ffmpeg_path(), deps.ffprobe_path()
    if not ffmpeg or not ffprobe:
        pytest.skip("Trusted existing FFmpeg/FFprobe not available")
    source = tmp_path / "Türkçe boşluk.mkv"
    subprocess.run([
        ffmpeg, "-nostdin", "-n", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=10:d=0.2",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "0.2", "-c:v", "mpeg4", "-c:a", "aac", str(source),
    ], capture_output=True, check=True, timeout=30)
    before = source.read_bytes()
    sibling = source.with_suffix(".mp4")
    sibling.write_bytes(b"native sibling sentinel")
    backup = source.with_suffix(".mp4.old")
    backup.write_bytes(b"native backup sentinel")
    output, probe, converted = CompatibilityService(ffmpeg, ffprobe).ensure_universal_mp4(source)
    assert converted and output != sibling and probe.is_universal_mp4
    assert output.is_file() and output.stat().st_size > 0
    assert source.read_bytes() == before
    assert sibling.read_bytes() == b"native sibling sentinel"
    assert backup.read_bytes() == b"native backup sentinel"
