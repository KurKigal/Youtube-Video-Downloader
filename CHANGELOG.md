# Changelog

## 3.0.0

- Verified media publication protects existing files and reports completion only after the output is ready. Active work has guarded cancellation and shutdown.
- Video profiles, format inspection, playlist selection and selective retry now use the same engine policy. Standalone yt-dlp can be managed separately from the application. Embedded yt-dlp remains the default.
- The persistent serial queue and separate download history recover verifiable work after restart. Clearing history leaves downloaded files in place.
- FFmpeg handles compatible MP4 conversion, audio bitrate, subtitle embedding and metadata. Separate captions and thumbnail files retain their own publication records.
- The desktop adds Turkish and English, Light/Dark/System themes, keyboard navigation, opt-in clipboard and tray actions, localized notifications and sanitized local diagnostics.
- The Windows x64 portable distribution uses a locked dependency set, OpenSSL 3.5.10, Expat 2.11.0 and Zstandard 1.6.0, with notices, matching source materials and SHA-256 checksums. Settings can check the official application release on request.

### Türkçe özet

- İndirmeler doğrulanır, mevcut dosyalar korunur ve etkin işlemler güvenli biçimde iptal edilebilir.
- Kalıcı seri kuyruk ve ayrı geçmiş, doğrulanabilen işleri yeniden başlatma sonrasında korur. Oynatma listelerinde seçili öğeleri yeniden deneme desteklenir.
- Video ve ses profilleri, bit hızı, altyazı, metadata ve küçük resim seçenekleri genişletildi. Varsayılan gömülü motora ek olarak uygun aktarımlar için isteğe bağlı bağımsız yt-dlp kullanılabilir.
- Türkçe ve İngilizce arayüz, üç tema, klavye kısayolları, isteğe bağlı pano ve tepsi, masaüstü bildirimleri ve temizlenmiş tanılama özeti eklendi.
- Windows x64 taşınabilir paketinde bağımlılıklar sabitlendi ve OpenSSL 3.5.10, Expat 2.11.0 ve Zstandard 1.6.0 kullanıldı. Uygulama sürümü Ayarlar’dan, motor sürümü Motor sayfasından denetlenebilir.

## 2.0.2

- Fixed Deno automatic installation when its `.sha256sum` file uses PowerShell `Format-List` output.
- Checksum parsing now extracts a standalone SHA-256 digest instead of assuming the first token is the hash.
- SHA-256 verification remains mandatory; malformed or ambiguous checksum files are still rejected.
- Added regression tests for both classic and PowerShell checksum formats.

## 2.0.1

- Fixed FFmpeg/FFprobe dependency detection on Windows.
- FFmpeg and FFprobe now use their correct `-version` flag during runtime checks and automatic repair verification.
- Deno continues to use `--version`.
- Prevents valid or auto-installed FFmpeg components from being incorrectly reported as missing.

## 2.0.0

- PySide6 tabanlı V2 yeniden yazımı
- Dinamik video kalite/format çözümleme
- Smart MP4 compatibility conversion + FFprobe validation
- Playlist, audio conversion, retry/resume/cancel
- Cancellation artık failure olarak raporlanmıyor
- Responsive pencere ve scroll davranışı
- Windows PyInstaller release build
- FFmpeg/FFprobe/Deno için Windows kullanıcı-local otomatik kurulum ve onarım
- Dependency arşivlerinde SHA-256 doğrulaması
- FFmpeg runtime hatalarında `Bileşenleri Onar` / `Tekrar Dene` / teknik detay UX'i
- yt-dlp için repaired FFmpeg klasörünün explicit `ffmpeg_location` olarak geçirilmesi
- Windows `%TEMP%` pytest izin probleminden bağımsız release test akışı
