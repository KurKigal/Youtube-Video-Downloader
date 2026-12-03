import errno
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from youtube_downloader.core.errors import ErrorCode, InvalidOutputError, classify_error
from youtube_downloader.core.models import AudioFormat, DownloadRequest, MediaType, VideoProfile
from youtube_downloader.services.artifacts import AttemptArtifacts
from youtube_downloader.services.capacity import CapacityGuard
from youtube_downloader.services.downloader import YtDlpBackend
from youtube_downloader.services.media_probe import MediaProbeService, ProbeResult


@pytest.fixture
def destination(tmp_path):
    request = DownloadRequest(
        "https://www.youtube.com/watch?v=abcdefghijk", tmp_path, MediaType.VIDEO,
        video_profile=VideoProfile.BEST_QUALITY,
    )
    return AttemptArtifacts(tmp_path), request


def guard(destination, free, **kwargs):
    artifacts, request = destination
    if callable(free):
        disk_usage = free
    else:
        disk_usage = lambda _: SimpleNamespace(free=free)
    return CapacityGuard(artifacts, request, disk_usage=disk_usage, **kwargs)


def assert_disk_full(error):
    assert classify_error(error.value).code is ErrorCode.DISK_FULL


def test_eng009_known_transfer_fits_and_shortfall_is_rejected(destination):
    metadata = {"filesize": 4096}
    guard(destination, 4096).before_transfer(metadata)
    with pytest.raises(OSError) as exc:
        guard(destination, 4095).before_transfer(metadata)
    assert_disk_full(exc)


@pytest.mark.parametrize("metadata", [{}, {"filesize": None}, {"filesize": -1}, {"filesize": float("nan")}])
def test_eng009_unknown_transfer_size_is_allowed_when_disk_not_full(destination, metadata):
    guard(destination, 1).before_transfer(metadata)
    with pytest.raises(OSError) as exc:
        guard(destination, 0).before_transfer(metadata)
    assert_disk_full(exc)


def test_eng009_split_streams_budget_counts_simultaneous_merged_artifact(destination):
    media = {"requested_formats": [{"filesize": 3_000_000}, {"filesize_approx": 2_000_000}]}
    with pytest.raises(OSError) as exc:
        guard(destination, 7_000_000).before_transfer(media)
    assert_disk_full(exc)
    guard(destination, 15_000_000).before_transfer(media)


def test_eng009_allocated_verified_partial_reduces_only_remaining_transfer(destination):
    guard(destination, 6000).before_transfer({"filesize": 10_000}, reusable_bytes=4000)
    with pytest.raises(OSError) as exc:
        guard(destination, 5999).before_transfer({"filesize": 10_000}, reusable_bytes=4000)
    assert_disk_full(exc)


def test_eng009_does_not_treat_unowned_files_as_processing_estimates(destination):
    artifacts, _ = destination
    owner = artifacts.output_dir / "owner.mp4"
    owner.write_bytes(b"user file")
    guard(destination, 1).before_processing({}, source_paths=(owner,))
    assert owner.read_bytes() == b"user file"


def test_eng009_audio_decode_can_need_more_space_than_source_transfer(destination):
    artifacts, request = destination
    audio = replace(request, media_type=MediaType.AUDIO, audio_format=AudioFormat.WAV)
    with pytest.raises(OSError) as exc:
        guard((artifacts, audio), 1_000_000).before_processing({"duration": 60, "filesize": 120_000})
    assert_disk_full(exc)


def test_eng009_conversion_rechecks_current_free_space_and_preserves_source(destination):
    artifacts, _ = destination
    source = artifacts.directory / "clip.webm"
    source.write_bytes(b"owned private input")
    availability = iter([20_000_000, 1])
    capacity = guard(destination, lambda _: SimpleNamespace(free=next(availability)))
    capacity.before_transfer({"filesize": len(source.read_bytes())})
    with pytest.raises(OSError) as exc:
        capacity.before_conversion(source)
    assert_disk_full(exc)
    assert source.read_bytes() == b"owned private input"


def test_eng009_phase01_publication_rejects_cross_volume_staging(destination):
    artifacts, _ = destination
    capacity = guard(destination, 10_000, volume_of=lambda path: 1 if path == artifacts.directory else 2)
    with pytest.raises(InvalidOutputError):
        capacity.before_publication()


@pytest.mark.parametrize("wrapped", [False, True])
def test_eng009_native_errno_is_classified_even_if_wrapped(wrapped):
    failure = OSError(errno.ENOSPC, "synthetic platform message")
    if wrapped:
        wrapper = RuntimeError("Synthetic downloader wrapper")
        wrapper.__cause__ = failure
        failure = wrapper
    assert classify_error(failure).code is ErrorCode.DISK_FULL


def test_eng009_windows_disk_full_code_is_classified():
    failure = OSError("synthetic non-English message")
    failure.winerror = 112
    assert classify_error(failure).code is ErrorCode.DISK_FULL


@pytest.mark.parametrize("fault", ["preflight", "transfer", "processing", "conversion", "publication"])
def test_eng009_backend_enforces_storage_boundaries_and_preserves_owner_bytes(tmp_path, monkeypatch, fault):
    owner = tmp_path / "Synthetic [abcdefghijk].mp4"
    owner.write_bytes(b"owner sentinel")
    writes = []

    class Components:
        def ffmpeg_path(self):
            return str(tmp_path / "ffmpeg.exe") if fault == "conversion" else None

        def ffprobe_path(self):
            return None

        def deno_path(self):
            return None

    class Engine:
        def __init__(self, options):
            self.options = options
            self.stages = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def add_post_processor(self, processor, when):
            self.stages.setdefault(when, []).append(processor)

        def urlopen(self, request):
            pytest.fail("Synthetic backend attempted a network request")

        def extract_info(self, url, download):
            stage = Path(self.options["paths"]["home"])
            filename = stage / (owner.with_suffix(".webm").name if fault == "conversion" else owner.name)
            info = {
                "id": "abcdefghijk", "title": "Synthetic", "url": "https://example.invalid/clip.mp4",
                "format_id": "fixture", "protocol": "https", "ext": filename.suffix[1:], "filepath": str(filename),
                "_filename": str(filename), "filesize": 4096,
                "vcodec": "vp9" if fault == "conversion" else "avc1", "acodec": "aac",
                "height": 64, "width": 64,
            }
            next(self.options["format"]({"formats": [info]}))
            for processor in self.stages["before_dl"]:
                processor.run(info)
            if fault == "transfer":
                partial = filename.with_suffix(".mp4.part")
                partial.write_bytes(b"recoverable partial")
                writes.append(partial)
                raise OSError(errno.ENOSPC, "synthetic write failure")
            filename.write_bytes(b"synthetic probed media")
            writes.append(filename)
            if fault == "processing":
                for hook in self.options["postprocessor_hooks"]:
                    hook({"status": "started", "postprocessor": "Merger", "info_dict": info})
            for processor in self.stages["after_move"]:
                processor.run(info)
            return info

    def fail_publication(*args, **kwargs):
        raise OSError(errno.ENOSPC, "synthetic publication failure")

    if fault in {"preflight", "processing", "conversion"}:
        monkeypatch.setattr("youtube_downloader.services.capacity.shutil.disk_usage",
                            lambda _: SimpleNamespace(free=1 if fault == "preflight" or writes else 10 * 1024 * 1024))
    if fault == "publication":
        monkeypatch.setattr(AttemptArtifacts, "publish", fail_publication)
    monkeypatch.setattr("yt_dlp.YoutubeDL", Engine)
    probe = (ProbeResult("webm", "vp9", "aac", 64, 64, 10, .25, 48000, 2) if fault == "conversion"
             else ProbeResult("mp4", "h264", "aac", 64, 64, 10, .25, 48000, 2))
    monkeypatch.setattr(MediaProbeService, "probe", lambda *args, **kwargs: probe)
    request = DownloadRequest("https://www.youtube.com/watch?v=abcdefghijk", tmp_path, MediaType.VIDEO,
                              video_profile=(VideoProfile.COMPATIBLE_MP4 if fault == "conversion"
                                             else VideoProfile.BEST_QUALITY))
    result = YtDlpBackend(Components()).download(request)
    assert result.error_code == ErrorCode.DISK_FULL.value, result.error_detail
    assert not result.success and result.output_path is None and not result.output_validated
    assert owner.read_bytes() == b"owner sentinel"
    assert [path for path in tmp_path.iterdir() if path.is_file()] == [owner]
    if fault != "preflight":
        assert len(writes) == 1 and writes[0].is_file()
    else:
        assert not writes
