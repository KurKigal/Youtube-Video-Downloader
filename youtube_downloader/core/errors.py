from __future__ import annotations

from dataclasses import dataclass
import errno
from enum import Enum
import re

from youtube_downloader.core.operation import OperationCancelled


class ErrorCode(str, Enum):
    INVALID_URL = "invalid_url"
    INVALID_CONFIGURATION = "invalid_configuration"
    NETWORK = "network"
    LOGIN_REQUIRED = "login_required"
    AGE_RESTRICTED = "age_restricted"
    PRIVATE = "private"
    GEO_RESTRICTED = "geo_restricted"
    VIDEO_UNAVAILABLE = "video_unavailable"
    FORMAT_UNAVAILABLE = "format_unavailable"
    HTTP_403 = "http_403"
    DISK_FULL = "disk_full"
    MEDIA_COMPONENT_MISSING = "media_component_missing"
    FFMPEG = "ffmpeg"
    INVALID_OUTPUT = "invalid_output"
    SUBTITLE_UNAVAILABLE = "subtitle_unavailable"
    THUMBNAIL_UNAVAILABLE = "thumbnail_unavailable"
    UNSUPPORTED_MEDIA_OPTIONS = "unsupported_media_options"
    JS_RUNTIME = "js_runtime"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class InvalidOutputError(RuntimeError):
    """Output identity or media validation could not be established."""


MEDIA_OPTION_ERRORS = {
    ErrorCode.SUBTITLE_UNAVAILABLE: "İstenen altyazı dili, kaynağı veya dosya biçimi kullanılamıyor.",
    ErrorCode.THUMBNAIL_UNAVAILABLE: "İstenen küçük resim bulunamadı veya doğrulanamadı.",
    ErrorCode.UNSUPPORTED_MEDIA_OPTIONS: "İstenen gömme işlemi bu kapsayıcıda desteklenmiyor.",
}


class AdvancedMediaError(InvalidOutputError):
    def __init__(self, code: ErrorCode, detail: str):
        super().__init__(detail)
        self.code = code


class InvalidMediaURL(ValueError):
    """The submitted media URL does not meet the application's input policy."""


class InvalidEngineConfiguration(ValueError):
    """The selected engine options are unsupported."""


@dataclass(frozen=True, slots=True)
class ClassifiedError:
    code: ErrorCode
    user_message: str
    technical_message: str


_URL = re.compile(r"\b(?:https?|ftps?|file)://[^\s<>\"']+", re.IGNORECASE)
_SECRET_FIELD = re.compile(
    r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie|x-api-key|"
    r"access[_ -]?token|refresh[_ -]?token|password|client[_ -]?secret)\b"
    r"[\"']?\s*[:=]\s*[^\r\n]+"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def redact_technical_detail(value: BaseException | str) -> str:
    text = _URL.sub("[URL removed]", str(value))
    text = _SECRET_FIELD.sub(lambda match: f"{match[1]}: [removed]", text)
    return _CONTROL.sub("", text)[:5000]


class LocalDiagnostics:
    """Keep a small redacted buffer for yt-dlp warnings and errors."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def debug(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        self.messages.append(redact_technical_detail(message))
        del self.messages[:-5]

    error = warning


def is_disk_space_error(exc: BaseException | str) -> bool:
    visited = set()
    current = exc
    disk_errnos = {errno.ENOSPC, getattr(errno, "EDQUOT", -1)}
    while isinstance(current, BaseException) and id(current) not in visited:
        visited.add(id(current))
        if isinstance(current, OSError) and (
            current.errno in disk_errnos or getattr(current, "winerror", None) in {39, 112}
        ):
            return True
        current = current.__cause__ or current.__context__
    text = str(exc).lower()
    return any(part in text for part in (
        "no space left on device", "disk full", "disk quota exceeded", "not enough space on the disk",
        "[errno 28]", "[winerror 39]", "[winerror 112]",
    ))


def classify_error(exc: BaseException | str) -> ClassifiedError:
    raw = str(exc)
    text = raw.lower()
    detail = redact_technical_detail(raw)
    if isinstance(exc, InvalidMediaURL):
        return ClassifiedError(ErrorCode.INVALID_URL, "Geçerli bir YouTube video veya oynatma listesi bağlantısı girin.", detail)
    if isinstance(exc, InvalidEngineConfiguration):
        return ClassifiedError(ErrorCode.INVALID_CONFIGURATION, "Seçilen motor ayarları geçersiz.", detail)
    if isinstance(exc, OperationCancelled) or text.strip() in {
        "download cancelled by user", "download canceled by user", "interrupted by user",
    }:
        return ClassifiedError(ErrorCode.CANCELLED, "İndirme iptal edildi.", detail)
    if is_disk_space_error(exc):
        return ClassifiedError(ErrorCode.DISK_FULL, "Diskte yeterli boş alan yok.", detail)
    if isinstance(exc, AdvancedMediaError):
        return ClassifiedError(exc.code, MEDIA_OPTION_ERRORS[exc.code], detail)
    if isinstance(exc, InvalidOutputError):
        return ClassifiedError(ErrorCode.INVALID_OUTPUT, "Tamamlanan medya dosyası doğrulanamadı.", detail)

    rules: tuple[tuple[tuple[str, ...], ErrorCode, str], ...] = (
        (("ffmpeg bulunamadı", "ffprobe bulunamadı", "ffmpeg not found", "ffprobe not found"),
         ErrorCode.MEDIA_COMPONENT_MISSING,
         "Gerekli medya bileşenleri bulunamadı. Uygulama bunları otomatik olarak kurabilir."),
        (("no supported javascript runtime", "javascript runtime"), ErrorCode.JS_RUNTIME,
         "YouTube çözümlemesi için Deno bulunamadı veya çalıştırılamadı."),
        (("sign in to confirm", "login required", "cookies-from-browser"), ErrorCode.LOGIN_REQUIRED,
         "Bu video oturum açılmasını gerektiriyor. Tarayıcı çerezleriyle tekrar deneyin."),
        (("age-restricted", "age restricted"), ErrorCode.AGE_RESTRICTED,
         "Bu video yaş kısıtlamalı. Erişimi olan bir tarayıcı oturumu gerekebilir."),
        (("private video", "this video is private"), ErrorCode.PRIVATE,
         "Video özel. Yalnızca videoya erişimi olan hesapla indirilebilir."),
        (("not available in your country", "geo restricted", "geo-restricted"), ErrorCode.GEO_RESTRICTED,
         "Video bulunduğunuz bölgede kullanılamıyor."),
        (("requested format is not available", "format is not available"), ErrorCode.FORMAT_UNAVAILABLE,
         "Seçilen kalite bu video için kullanılamıyor."),
        (("http error 403", "403 forbidden", "status code: 403"), ErrorCode.HTTP_403,
         "YouTube indirme isteğini reddetti (HTTP 403). Motoru ve oturum ayarlarını kontrol edin."),
        (("ffmpeg", "ffprobe"), ErrorCode.FFMPEG,
         "Video işlenirken FFmpeg/FFprobe işlemi başarısız oldu."),
        (("unable to download", "timed out", "connection reset", "network is unreachable"), ErrorCode.NETWORK,
         "Ağ bağlantısı sırasında hata oluştu. Bağlantıyı kontrol edip tekrar deneyin."),
        (("video unavailable", "this video is unavailable", "removed by the uploader"), ErrorCode.VIDEO_UNAVAILABLE,
         "Video artık kullanılamıyor veya kaldırılmış."),
    )

    for needles, code, message in rules:
        if any(needle in text for needle in needles):
            return ClassifiedError(code, message, detail)

    return ClassifiedError(ErrorCode.UNKNOWN, "İşlem beklenmeyen bir hata nedeniyle tamamlanamadı.", detail)
