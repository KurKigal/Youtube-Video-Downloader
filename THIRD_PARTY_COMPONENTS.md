# Third-party components and source provision

The application is MIT-licensed. The Windows x64 ZIP has a separate `licenses` directory and a machine-readable component inventory with exact versions, filenames, wheel provenance and SHA-256 hashes.

| Packaged component | Distribution terms and materials |
| --- | --- |
| CPython and standard runtime | The PSF license and incorporated notices are under `licenses/CPython.txt`. OpenSSL’s Apache 2.0 license is included. SQLite is public domain. [Python notices](https://docs.python.org/3.14/license.html) · [SQLite copyright](https://sqlite.org/copyright.html) |
| PySide6 Essentials, Shiboken6 and Qt | The open-source distribution uses the LGPL option. Qt license texts and the corresponding upstream Qt and PySide/Shiboken source files accompany the candidate. Qt Virtual Keyboard and Qt Quick/QML are excluded from the Windows executable. [Qt LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations) |
| Embedded yt-dlp and EJS | The embedded wheel is Unlicense. EJS includes Unlicense, MIT and ISC notices. Mutagen is excluded. This application uses FFmpeg for media metadata and delivers thumbnails as separate files. [yt-dlp licensing](https://github.com/yt-dlp/yt-dlp#licensing) · [EJS](https://github.com/yt-dlp/ejs) |
| Networking and support wheels | The `licenses` directory contains the wheel notices for Requests, urllib3, certifi, Charset Normalizer, idna, Brotli, PyCryptodomex and websockets. Certifi's CA bundle carries Mozilla Public License terms. See the exact files and licenses in the inventory. |
| PyInstaller Windows bootloader | The PyInstaller GPL license and bootloader exception are included. The companion source folder contains its matching source release. [PyInstaller license](https://pyinstaller.org/en/stable/license.html) |
| Visual C++ runtime and visual assets | The package relies on the system Microsoft Visual C++ v14 Redistributable x64. The former `icon.ico` has unverified provenance and is excluded. The app uses Qt or system icons and fonts. [Microsoft runtime downloads](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) |

## Source and replacement

Keep `SHA256SUMS.txt`, the portable ZIP and all files under `source/` available together from the same release location, with equivalent access at no extra charge. `build-manifest.json` identifies the matching source downloads and hashes. The Qt source archives include Qt Base, Qt Image Formats, Qt SVG and Qt Translations. The Qt for Python archive includes PySide and Shiboken. The app provides the unmodified upstream libraries as separate files. Recipients may modify the LGPL-covered libraries and reverse engineer the combined program to debug those modifications as permitted by LGPL. To test compatible replacements, close the app, unpack a fresh copy, and replace the matching DLLs, bindings and plugins under `_internal/PySide6` and `_internal/shiboken6`. Use Windows x64 binaries built for the same CPython and Qt ABI. The build files and locked inputs are available with this project to repeat the build with modified libraries. Keep the matching notices and sources with any redistribution.

## Components downloaded directly from upstream

- **Standalone yt-dlp:** Optional official Windows executable from yt-dlp GitHub Releases. The app verifies the pinned signing key, signed checksum manifest and asset digest. The upstream bundle is GPLv3+ and includes licenses for its dependencies. [Upstream release files and licenses](https://github.com/yt-dlp/yt-dlp#licensing)
- **FFmpeg and FFprobe:** The managed Windows pair comes from the upstream-listed FFmpeg-Builds provider. The app selects the matching GPL build and verifies release digests and the pair's health before activation. [FFmpeg downloads](https://ffmpeg.org/download.html) · [FFmpeg licensing](https://ffmpeg.org/legal.html)
- **Deno:** The runtime is obtained from official Deno Releases and verified against the release digest and executable checksum. Deno uses the MIT license plus dependency notices. [Deno license and source](https://github.com/denoland/deno/blob/main/LICENSE.md)

Managed generations are stored locally in `%LOCALAPPDATA%\YouTube-Downloader-V2\components`. The existing `bin` folder and trusted PATH can supply external executables. Redistribution of separately obtained executables requires their own version-specific license and source review.
