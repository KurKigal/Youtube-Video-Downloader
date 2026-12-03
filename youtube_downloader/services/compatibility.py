from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import threading
import uuid

from youtube_downloader.core.errors import InvalidOutputError
from youtube_downloader.core.operation import CancellationToken
from youtube_downloader.core.progress import FFmpegProgress
from .artifacts import AttemptArtifacts
from .media_probe import MediaProbeService, ProbeResult
from .processes import run_owned


@dataclass(frozen=True, slots=True)
class ConversionPlan:
    video_codec: str
    audio_codec: str
    remux_only: bool


def build_conversion_plan(probe: ProbeResult) -> ConversionPlan | None:
    if probe.is_universal_mp4:
        return None
    video_codec = "copy" if probe.video_codec == "h264" else "libx264"
    audio_codec = "copy" if probe.audio_codec in {None, "aac"} else "aac"
    return ConversionPlan(video_codec, audio_codec, video_codec == audio_codec == "copy")


class CompatibilityService:
    def __init__(self, ffmpeg_path: str | None, ffprobe_path: str | None):
        self.ffmpeg_path = ffmpeg_path
        self.probe_service = MediaProbeService(ffprobe_path)
        self._lock = threading.Lock()
        self._token = CancellationToken()

    def cancel(self) -> None:
        with self._lock:
            token = self._token
        token.cancel()

    def prepare_universal_mp4(
        self, source: Path, artifacts: AttemptArtifacts, *, token: CancellationToken | None = None,
        before_processing: Callable[[ConversionPlan, ProbeResult], None] | None = None,
        on_progress: Callable[[float | None, float | None], None] | None = None,
    ) -> tuple[Path, ProbeResult, bool]:
        """Prepare inside an owned attempt; publishing belongs to its caller."""
        source = artifacts.file(source)
        token = token or CancellationToken()
        probe = self.probe_service.probe(source, token=token)
        probe.require_video(require_audio=probe.audio_codec is not None)
        return self._convert(source, probe, artifacts, token, before_processing, on_progress)

    def _convert(self, source: Path, probe: ProbeResult, artifacts: AttemptArtifacts,
                 token: CancellationToken,
                 before_processing: Callable[[ConversionPlan, ProbeResult], None] | None = None,
                 on_progress: Callable[[float | None, float | None], None] | None = None,
                 ) -> tuple[Path, ProbeResult, bool]:
        token.check()
        plan = build_conversion_plan(probe)
        if plan is None and source.suffix.lower() != ".mp4":
            plan = ConversionPlan("copy", "copy", True)
        if plan is None:
            return source, probe, False
        if plan.video_codec == "libx264" and probe.dynamic_range not in {None, "SDR"}:
            raise InvalidOutputError("Compatible MP4 cannot safely transcode this HDR stream; select a source-preserving profile")
        if not self.ffmpeg_path:
            raise RuntimeError("FFmpeg bulunamadı")
        artifacts.check_directory()
        if before_processing is not None:
            before_processing(plan, probe)
        token.check()
        temporary = artifacts.directory / f"converted-{uuid.uuid4().hex}.mp4"
        # Refuse every existing output, including a racing temporary-file collision.
        command = [self.ffmpeg_path, "-nostdin", "-n", "-hide_banner", "-loglevel", "error"]
        if on_progress is not None:
            command += ["-progress", "pipe:1", "-stats_period", "0.5"]
        command += ["-i", str(source)]
        command += ["-map", "0:V:0", "-map", "0:a:0?"]
        command += (["-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p"]
                    if plan.video_codec == "libx264" else ["-c:v", "copy"])
        command += (["-c:a", "aac", "-b:a", "192k"] if plan.audio_codec == "aac" else ["-c:a", "copy"])
        command += ["-movflags", "+faststart", str(temporary)]
        with self._lock:
            self._token = token
        if on_progress is None:
            completed = run_owned(command, token, timeout=24 * 60 * 60)
        else:
            parser = FFmpegProgress()

            def observe(chunk: bytes) -> None:
                for seconds in parser.feed(chunk):
                    on_progress(seconds, probe.duration)

            on_progress(None, probe.duration)
            completed = run_owned(command, token, timeout=24 * 60 * 60, on_stdout=observe)
        if completed.returncode != 0:
            raise RuntimeError(f"FFmpeg uyumluluk dönüşümü başarısız: {(completed.stderr or '').strip()}")
        artifacts.file(temporary)
        verified = self.probe_service.probe(temporary, token=token)
        verified.require_video(require_audio=probe.audio_codec is not None)
        if not verified.is_universal_mp4:
            raise RuntimeError("FFmpeg çıktısı H.264/AAC MP4 olarak doğrulanamadı")
        token.check()
        return temporary, verified, True

    def ensure_universal_mp4(self, source: Path, *, token: CancellationToken | None = None) -> tuple[Path, ProbeResult, bool]:
        """Convert caller-owned input without ever deleting or replacing it.

        Downloader uses prepare_universal_mp4 so publication and private-source
        cleanup share its own finalization boundary. Direct callers keep inputs.
        """
        source = Path(source)
        token = token or CancellationToken()
        token.check()
        probe = self.probe_service.probe(source, token=token)
        probe.require_video(require_audio=probe.audio_codec is not None)
        if build_conversion_plan(probe) is None and source.suffix.lower() == ".mp4":
            token.check()
            return source, probe, False
        artifacts = AttemptArtifacts(source.parent)
        prepared, verified, _ = self._convert(source, probe, artifacts, token)
        with token.finalize():
            destination = artifacts.publish(prepared, name=source.with_suffix(".mp4").name)
        artifacts.cleanup_success()
        return destination, verified, True
