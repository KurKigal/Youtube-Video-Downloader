# YouTube Downloader 3.0.0

## English

A desktop application for downloading authorized YouTube video, audio and playlists. V3 adds a persistent serial queue, selective retry, verified file publication, history, media options, and a bilingual desktop interface. [What changed in V3](CHANGELOG.md)

### Portable Windows x64

1. Verify `YouTubeDownloader-v3.0.0-windows-x64.zip` against `SHA256SUMS.txt`, then extract the whole archive to a folder you can write to.
2. Open `YouTubeDownloader.exe` from that folder with `_internal` beside it. If Windows reports a missing C++ runtime, install the official x64 prerequisite. [Microsoft Visual C++ v14 Redistributable x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist)
3. Open Engine to check FFmpeg, FFprobe, Deno and the installed yt-dlp engines. Windows can install managed components directly from their approved upstream providers. Managed standalone yt-dlp installation requires GnuPG for checksum signature verification.

The embedded engine is the default and supports the full app workflow. Standalone yt-dlp is opt-in and handles eligible direct transfers, with a pre-transfer fallback for workflows that need embedded processing. The queue runs one task at a time. Verified HTTP checkpoints are session-local and require a compatible source. The release verification report in the source repository records the Windows and Linux status.

Enter a link, select Analyze, choose the media options and download or add it to the queue. For errors, refresh Engine status and check the output folder, free space and selected format. Missing subtitles or restricted media depend on the source. Application update checks are started manually in Settings and open the official release page on request. Engine updates are managed separately in Engine.

Windows keeps queue, history, settings, components and diagnostic logs in the existing `%LOCALAPPDATA%\YouTube-Downloader-V2` directory. Upgrading the executable changes the version displayed in the app and reuses that directory. Deleting a portable program folder leaves the application data and downloaded media in their own locations. Clipboard monitoring is opt-in. The app sends media requests to providers, and downloading components or explicitly checking the application version contacts the listed upstream services. Technical sharing is under your control through the sanitized diagnostics action. Read the [third-party licenses and source provision](THIRD_PARTY_COMPONENTS.md).

Download only media you own or have permission to download, and follow applicable law and service terms. Browser access uses the explicitly selected local browser when the request needs it.

### Source and build

```sh
python -m pip install -r requirements.txt
python main.py
```

Source requires Python 3.12–3.14 and desktop PySide6. The initial public package is Windows x64, verified on Windows 11. Linux distribution is deferred. For a locked Windows build, install PowerShell 7, the MSVC v14.44 x64 build tools and Windows SDK, then run `./build_release_windows.ps1`. The script uses a fresh directory under `release`, applies the pinned CPython native updates, runs the test suite and generates the ZIP, hashes, inventory and companion source files.

## Türkçe

YouTube videolarını, ses dosyalarını ve oynatma listelerini indirmek için masaüstü uygulaması. V3 sürümü kalıcı seri kuyruk, seçili öğeleri yeniden deneme, dosya doğrulaması, indirme geçmişi, gelişmiş medya seçenekleri ve Türkçe/İngilizce arayüz sunar. [V3 değişiklikleri](CHANGELOG.md)

1. Windows x64 için `YouTubeDownloader-v3.0.0-windows-x64.zip` dosyasını `SHA256SUMS.txt` ile doğrulayın ve tamamını yazılabilir bir klasöre çıkarın. `_internal` klasörüyle aynı konumdaki `YouTubeDownloader.exe` dosyasını açın. Çalışma zamanı eksikse [Microsoft Visual C++ v14 Redistributable x64](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) paketini resmî kaynaktan kurun.
2. Motor sayfasından FFmpeg, FFprobe, Deno ve yt-dlp durumuna bakın. Windows gerekli bileşenleri sağlayıcılardan doğrudan indirebilir. Yönetilen bağımsız yt-dlp kurulumunda imzayı doğrulamak için GnuPG gerekir.
3. Bağlantıyı yapıştırıp analiz edin. Medya seçeneklerini seçerek indirin veya kuyruğa ekleyin. Sorun yaşarsanız Motor durumunu yenileyin ve kayıt klasörünü, boş alanı ve seçili formatı denetleyin. Uygulama güncellemesini Ayarlar’dan elle denetleyebilirsiniz.

Gömülü motor varsayılandır. Bağımsız motor, uygun doğrudan aktarımlar için isteğe bağlıdır. Kuyruk görevleri sırayla çalışır. Devam etme, oturum içindeki doğrulanabilir HTTP aktarımlarıyla sınırlıdır. Windows mevcut `%LOCALAPPDATA%\YouTube-Downloader-V2` dizinindeki verileri yeniden kullanır. Pano takibi isteğe bağlıdır. Yerel tanılama bilgilerini paylaşıp paylaşmayacağınıza siz karar verirsiniz. İlk dağıtım Windows x64 içindir ve Windows 11’de doğrulandı. Linux dağıtımı ertelendi. [Üçüncü taraf lisansları](THIRD_PARTY_COMPONENTS.md)

Yalnızca sahibi olduğunuz veya indirme izniniz bulunan içerikleri indirin. Geçerli mevzuata ve hizmet koşullarına uyun.
