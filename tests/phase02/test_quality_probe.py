import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from youtube_downloader.core.errors import InvalidOutputError
from youtube_downloader.core.models import DownloadRequest, MediaType, QualityIntent, QualityOption, VideoProfile
from youtube_downloader.services.media_probe import MediaProbeService, ProbeResult


@pytest.mark.parametrize("transfer,pixel_format,color_range,depth", [
    ("smpte2084", "yuv420p10le", "PQ", 10),
    ("arib-std-b67", "yuv420p12be", "HLG", 12),
    ("bt709", "yuv420p10le", "SDR", 10),
    (None, "yuv420p10le", None, 10),
    ("unknown", "yuv420p", None, None),
])
def test_eng005_reports_only_observed_output_color_metadata(tmp_path, monkeypatch, transfer, pixel_format, color_range, depth):
    path = tmp_path / "fixture.mp4"
    path.write_bytes(b"metadata probe fixture")
    payload = {"format": {"format_name": "mov,mp4"}, "streams": [
        {"codec_type": "video", "codec_name": "h264", "width": 64, "height": 64, "avg_frame_rate": "30000/1001",
         "color_transfer": transfer, "pix_fmt": pixel_format, "disposition": {"attached_pic": 0}},
    ]}

    def fake_run(command, token, *, timeout):
        assert timeout == 30 and "color_transfer" in command[4]
        return CompletedProcess(command, 0, json.dumps(payload), "")

    monkeypatch.setattr("youtube_downloader.services.media_probe.run_owned", fake_run)
    probe = MediaProbeService("ffprobe").probe(path)
    assert probe.dynamic_range == color_range and probe.pixel_format == pixel_format and probe.bit_depth == depth


@pytest.mark.parametrize("quality,allow_fallback,height,valid", [
    (QualityOption(1080, intent=QualityIntent.MAXIMUM), False, 720, True),
    (QualityOption(1080, intent=QualityIntent.MAXIMUM), False, 1440, False),
    (QualityOption(1080), False, 720, False),
    (QualityOption(1080), True, 720, True),
    (QualityOption(1080), True, 1440, False),
    (QualityOption(1080), False, 1080, True),
])
def test_eng005_probe_enforces_actual_height_for_ceiling_and_exact_request(quality, allow_fallback, height, valid):
    probe = ProbeResult("mov,mp4", "h264", None, 1920, height)
    command = DownloadRequest("https://www.youtube.com/watch?v=abcdefghijk", Path("."), MediaType.VIDEO,
                              video_profile=VideoProfile.BEST_QUALITY, quality=quality,
                              allow_quality_fallback=allow_fallback)
    if valid:
        probe.validate_request(command)
    else:
        with pytest.raises(InvalidOutputError, match="resolution"):
            probe.validate_request(command)


@pytest.mark.parametrize("requested_fps,actual_fps,requested_range,actual_range,allow_fallback,valid", [
    (60, 59.94, "HDR10", "PQ", False, True),
    (60, 30, None, None, False, False),
    (60, 30, None, None, True, True),
    (60, None, "HDR10+", None, False, True),
    (30, 29.97, "SDR", "HLG", False, False),
    (30, 29.97, "HDR", "SDR", False, False),
    (30, 30, "HLG", "PQ", False, False),
    (30, 30, "HDR10", "HLG", False, False),
    (30, 30, "HDR", "HLG", False, True),
    (30, 30, "DV", "SDR", False, True),
])
def test_eng005_probe_rejects_proven_exact_fps_or_transfer_contradictions(
    requested_fps, actual_fps, requested_range, actual_range, allow_fallback, valid,
):
    probe = ProbeResult("mov,mp4", "h264", None, 1920, 1080, actual_fps, dynamic_range=actual_range)
    command = DownloadRequest(
        "https://www.youtube.com/watch?v=abcdefghijk", Path("."), MediaType.VIDEO,
        video_profile=VideoProfile.BEST_QUALITY, quality=QualityOption(1080, requested_fps, requested_range),
        allow_quality_fallback=allow_fallback,
    )
    if valid:
        probe.validate_request(command)
    else:
        with pytest.raises(InvalidOutputError, match="contradicts"):
            probe.validate_request(command)
