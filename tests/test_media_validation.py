"""ENG-002 metadata validation; FFprobe is not a full decode-integrity check."""
from dataclasses import replace
import json
from pathlib import Path
import subprocess

import pytest

from youtube_downloader.core.errors import InvalidOutputError
from youtube_downloader.core.models import AudioFormat, DownloadRequest, MediaType, VideoProfile
from youtube_downloader.services.compatibility import CompatibilityService
from youtube_downloader.services.dependencies import DependencyService
from youtube_downloader.services.media_probe import MediaProbeService, ProbeResult


VALID = ProbeResult("mov,mp4", "h264", "aac", 64, 64, 10, .2, 44100, 1)


@pytest.mark.parametrize("changes", [
    {"video_codec": None}, {"video_codec": "unknown"}, {"video_attached_pic": True},
    {"width": None}, {"height": 0}, {"duration": 0}, {"container": ""},
])
def test_eng002_invalid_video_contract_rejected(changes):
    with pytest.raises(InvalidOutputError): replace(VALID, **changes).require_video()


def test_eng002_valid_silent_video_allowed_but_required_audio_enforced():
    silent = replace(VALID, audio_codec=None, audio_channels=None, audio_sample_rate=None)
    silent.require_video()
    with pytest.raises(InvalidOutputError): silent.require_video(require_audio=True)


@pytest.mark.parametrize("changes", [{"audio_codec": None}, {"audio_codec": "unknown"}, {"audio_channels": None}, {"audio_sample_rate": 0}])
def test_eng002_invalid_audio_contract_rejected(changes):
    with pytest.raises(InvalidOutputError): replace(VALID, **changes).require_audio()


@pytest.mark.parametrize("payload", ["invalid json", "[]", "{}", '{"streams":"bad"}', '{"streams":[],"format":[]}'])
def test_eng002_malformed_probe_json_is_rejected(tmp_path, monkeypatch, payload):
    path = tmp_path / "synthetic.mp4"
    path.write_bytes(b"synthetic")
    monkeypatch.setattr("youtube_downloader.services.media_probe.run_owned",
                        lambda *a, **kw: subprocess.CompletedProcess([], 0, payload, ""))
    with pytest.raises(InvalidOutputError): MediaProbeService("fake").probe(path)


def test_eng002_attached_art_is_ignored_while_real_audio_is_preserved(tmp_path, monkeypatch):
    path = tmp_path / "audio.mp3"
    path.write_bytes(b"synthetic")
    payload = {"format": {"format_name": "mp3", "duration": ".2"}, "streams": [
        {"codec_type": "video", "codec_name": "mjpeg", "width": 64, "height": 64, "disposition": {"attached_pic": 1}},
        {"codec_type": "audio", "codec_name": "mp3", "sample_rate": "44100", "channels": 1},
    ]}
    monkeypatch.setattr("youtube_downloader.services.media_probe.run_owned",
                        lambda *a, **kw: subprocess.CompletedProcess([], 0, json.dumps(payload), ""))
    probe = MediaProbeService("fake").probe(path)
    assert probe.video_codec is None
    probe.require_audio()
    with pytest.raises(InvalidOutputError): probe.require_video()


@pytest.mark.parametrize("fault", ["timeout", "missing-executable", "nonzero-exit", "empty-file"])
def test_eng002_probe_operational_failure_propagates_without_success(tmp_path, monkeypatch, fault):
    path = tmp_path / "synthetic.mp4"
    path.write_bytes(b"" if fault == "empty-file" else b"synthetic")
    def run(*args, **kwargs):
        if fault == "timeout": raise subprocess.TimeoutExpired("probe", 30)
        if fault == "missing-executable": raise FileNotFoundError("probe missing")
        return subprocess.CompletedProcess([], 1, "", "synthetic invalid media")
    monkeypatch.setattr("youtube_downloader.services.media_probe.run_owned", run)
    with pytest.raises((InvalidOutputError, subprocess.TimeoutExpired, FileNotFoundError)):
        MediaProbeService("fake").probe(path)


@pytest.fixture
def native_tools():
    deps = DependencyService()
    ffmpeg, ffprobe = deps.ffmpeg_path(), deps.ffprobe_path()
    if not ffmpeg or not ffprobe: pytest.skip("Existing trusted FFmpeg/FFprobe unavailable")
    return ffmpeg, ffprobe


def generate(ffmpeg, path, *, video=True, audio=True, codec="libx264", extra=()):
    args = [ffmpeg, "-nostdin", "-n", "-v", "error"]
    if video: args += ["-f", "lavfi", "-i", "color=s=64x64:r=10:d=0.2"]
    if audio: args += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono"]
    args += ["-t", "0.2"]
    if video: args += ["-c:v", codec]
    if audio: args += ["-c:a", "libmp3lame" if path.suffix == ".mp3" else "aac"]
    subprocess.run([*args, *extra, str(path)], capture_output=True, check=True, timeout=30)
    return path


def test_eng002_native_valid_video_audio_silent_and_incompatible_contracts(tmp_path, native_tools):
    ffmpeg, ffprobe = native_tools
    service = MediaProbeService(ffprobe)
    request = DownloadRequest("https://example.invalid", tmp_path, MediaType.VIDEO)
    valid = generate(ffmpeg, tmp_path / "valid.mp4")
    service.probe(valid).validate_request(request, require_audio=True)
    silent = generate(ffmpeg, tmp_path / "silent.mp4", audio=False)
    service.probe(silent).validate_request(request)
    with pytest.raises(InvalidOutputError): service.probe(silent).validate_request(request, require_audio=True)
    audio_mp4 = generate(ffmpeg, tmp_path / "audio.m4a", video=False)
    with pytest.raises(InvalidOutputError): service.probe(audio_mp4).validate_request(request)
    service.probe(audio_mp4).validate_request(replace(request, media_type=MediaType.AUDIO, audio_format=AudioFormat.M4A))
    audio = generate(ffmpeg, tmp_path / "audio.mp3", video=False)
    service.probe(audio).validate_request(replace(request, media_type=MediaType.AUDIO))
    incompatible = generate(ffmpeg, tmp_path / "mpeg4.mkv", codec="mpeg4")
    with pytest.raises(InvalidOutputError): service.probe(incompatible).validate_request(request)
    service.probe(incompatible).validate_request(replace(request, video_profile=VideoProfile.ORIGINAL), require_audio=True)


def test_eng002_native_cover_art_audio_does_not_satisfy_video(tmp_path, native_tools):
    ffmpeg, ffprobe = native_tools
    audio = generate(ffmpeg, tmp_path / "audio.m4a", video=False)
    picture = tmp_path / "cover.jpg"
    subprocess.run([ffmpeg, "-nostdin", "-n", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64", "-frames:v", "1", str(picture)],
                   capture_output=True, check=True, timeout=30)
    covered = tmp_path / "covered.m4a"
    subprocess.run([ffmpeg, "-nostdin", "-n", "-v", "error", "-i", str(audio), "-i", str(picture), "-map", "0:a", "-map", "1:v",
                    "-c", "copy", "-disposition:v:0", "attached_pic", str(covered)], capture_output=True, check=True, timeout=30)
    probe = MediaProbeService(ffprobe).probe(covered)
    assert probe.video_codec is None
    probe.require_audio()
    with pytest.raises(InvalidOutputError): probe.require_video()


@pytest.mark.parametrize("content", [b"", b"not media", b"\x00\x00\x00\x20ftypisom"])
def test_eng002_native_empty_invalid_and_truncated_media_rejected(tmp_path, native_tools, content):
    _, ffprobe = native_tools
    path = tmp_path / "invalid.mp4"
    path.write_bytes(content)
    with pytest.raises(InvalidOutputError): MediaProbeService(ffprobe).probe(path)


def test_eng002_native_quicktime_is_remuxed_to_real_mp4(tmp_path, native_tools):
    ffmpeg, ffprobe = native_tools
    source = generate(ffmpeg, tmp_path / "source.mov")
    before = source.read_bytes()
    old_probe = MediaProbeService(ffprobe).probe(source)
    assert not old_probe.is_universal_mp4
    output, probe, converted = CompatibilityService(ffmpeg, ffprobe).ensure_universal_mp4(source)
    assert converted and output.suffix == ".mp4" and probe.is_universal_mp4
    assert source.read_bytes() == before


def test_eng002_native_jpeg_renamed_mp4_is_not_genuine_video(tmp_path, native_tools):
    ffmpeg, ffprobe = native_tools
    picture = tmp_path / "image.jpg"
    subprocess.run([ffmpeg, "-nostdin", "-n", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64", "-frames:v", "1", str(picture)],
                   capture_output=True, check=True, timeout=30)
    disguised = tmp_path / "image.mp4"
    disguised.write_bytes(picture.read_bytes())
    with pytest.raises(InvalidOutputError): MediaProbeService(ffprobe).probe(disguised).require_video()
