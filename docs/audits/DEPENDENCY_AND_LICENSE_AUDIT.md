# Dependency and license audit

Audit date: 2026-12-01. Baseline: `536e764c06f1493ae9fdc5678dc130338261dcca`.
Findings describe the existing code/artifacts; proposed changes are future work.

## Declarations and installed baseline

`pyproject.toml:9-17` declares Python >=3.12, PySide6 >=6.8,<7,
requests >=2.32,<3, unconstrained `yt-dlp[default]`, and pytest >=8.3,<9 as a dev
extra. `requirements.txt` repeats runtime declarations. `requirements-build.txt`
adds pytest and PyInstaller >=6.15,<7. `setuptools>=75` and unbounded `wheel` are
PEP 517 build requirements; they are not both installed in the inspected runtime.

Read-only `importlib.metadata` inspection used `.env/Scripts/python.exe` on Windows
x64 with Python 3.12.10. No package was installed or upgraded for this audit.

| Component | Installed version | Recorded license metadata / use |
| --- | --- | --- |
| Python | 3.12.10 | PSF license and incorporated notices; bundled interpreter |
| PySide6, Essentials, Addons, shiboken6 | 6.11.2 each | `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`; Qt bindings |
| yt-dlp | 2026.8.19 | `Unlicense`; embedded extraction/download engine |
| yt-dlp-ejs | 0.8.0 | `Unlicense AND MIT AND ISC`; JS solver data |
| requests | 2.34.2 | Apache-2.0; thumbnails/component downloads |
| mutagen | 1.48.1 | GPL-2.0-or-later; yt-dlp default extra |
| brotli | 1.2.0 | MIT |
| certifi | 2026.7.22 | MPL-2.0 |
| charset-normalizer | 3.5.1 | MIT |
| idna | 3.19 | BSD-3-Clause |
| urllib3 | 2.7.0 | MIT |
| pycryptodomex | 3.23.0 | BSD / Public Domain metadata; inspect incorporated code |
| websockets | 17.1 | BSD-3-Clause |
| pytest | 8.4.2 | MIT; testing only |
| PyInstaller | 6.22.2 | GPLv2+ with distribution exception; build tool |
| setuptools | 84.0.0 | MIT; vendor notices also apply |
| wheel | Not installed | PEP 517 isolated build would resolve it; no build attempted |
| altgraph | 0.17.5 | MIT; build dependency |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| pefile | 2024.8.26 | MIT; Windows build dependency |
| pyinstaller-hooks-contrib | 2026.7 | No license field in installed metadata; inspect its actual LICENSE |
| pywin32-ctypes | 0.2.3 | BSD-3-Clause; Windows build dependency |

Metadata labels are evidence, not a complete legal inventory. Qt's platform
plugins, TLS libraries, Python incorporated components and generated archive
contents need their own inventory. No deprecated active direct dependency was
established; obsolete CustomTkinter-era dependencies occur only in `legacy/`.
No vulnerability database scan was performed; absence of a finding is not a
security clearance.

The installed yt-dlp metadata requires `yt-dlp-ejs==0.8.0` for its `default` extra;
this pair matches. EJS is a Python package containing JS resources, not the
unrelated JavaScript HTML template library also named EJS. Current code discovers
its module and the spec collects its files. Presence/version checks do not execute
a real JS challenge, so full EJS/Deno integration remains unverified.

See [baseline test report](../reports/BASELINE_TEST_REPORT.md) for actual executable
health, dependency conflicts and startup results, and
[development environment](../reports/DEVELOPMENT_ENVIRONMENT.md) for reproducible
Windows/Linux setup instructions. Python
>=3.12 is the project's declared range, not a validated matrix. The installed
PySide6 wheel declares >=3.10,<3.15; a declaration without an upper bound does not
promise Python 3.15 compatibility. Linux needs Qt platform libraries and an
appropriate display plugin, plus system FFmpeg/FFprobe and a supported JS runtime.

## Reproducibility finding (DEP-002, P2, confirmed)

Neither dependency file is a lockfile; transitive versions and download hashes are
unrecorded. The duplicate declarations can drift. Re-running the release script
resolves a different environment over time, and a fresh PEP 517 build independently
resolves setuptools/wheel. Existing `.env` configuration points to an older
checkout location and should not be copied between machines. No personal paths are
included in this report.

Keep current declarations and runtime versions during Phase 00. In Phase 11,
generate reviewed, platform-specific resolved constraints and hashes from a clean
environment, retain Python/toolchain identity and artifacts, and verify a second
clean build. Capture engine compatibility as a separate manifest in Phase 03.
An environment snapshot aids reconstruction but does not guarantee identical
wheels will remain available or make the build byte-reproducible.

## Native components and distribution identity

`services/dependencies.py:40-77` searches user-local repair, portable/project
directories, then PATH. `dependency_repair.py:20-22,84-147` downloads a moving
Gyan essentials FFmpeg ZIP and a moving official Deno release. It does not pin
versions or retain archive license/source metadata in the installed bin directory.
The application's selected user-local FFmpeg/FFprobe are
`9.0.1-essentials_build-www.gyan.dev`, and their inspection reports
`--enable-gpl --enable-version3 --enable-static`; `-L` confirms GPL version 3 or
later. The separate PATH FFmpeg/FFprobe are `8.1-full_build-www.gyan.dev`, also
GPL/version3/static configured. These are distinct installations; reporting PATH
alone would misidentify the application's runtime. The actual selected tools
successfully converted/probed synthetic local media in the baseline audit. The
installed versions do not pin the moving archive that a future repair would fetch.
Treat FFmpeg/FFprobe as one provenance/build generation and record `-version`,
`-buildconf`, `-L` when approving any future asset.

The provider describes Windows binaries and varying essentials/full library sets;
its current web listing is not evidence of the exact previously installed binary.
[Gyan build provider](https://www.gyan.dev/ffmpeg/builds/). FFmpeg's license changes
with enabled components; GPL-enabled builds cannot simply be described as LGPL.
[FFmpeg legal guidance](https://ffmpeg.org/legal.html).

Deno's source project is MIT licensed; its binary also incorporates third-party
code. A working installed binary/version was not established by packaging review;
the detected Windows app-execution link failed when probed by the baseline audit.
No replacement was downloaded. [Deno license](https://github.com/denoland/deno/blob/main/LICENSE.md).

The current upstream EJS guide calls for Deno >=2.3.0. The installed engine also
sets `DenoJsRuntime.MIN_SUPPORTED_VERSION = (2, 3, 0)` in
`yt_dlp/utils/_jsruntime.py:89-90` (installed dependency source, not project code).
This agreement is not a successful local challenge test. Future engine versions
must be tested with their own supported runtime/EJS requirements.
[EJS guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS).

## Existing artifact licensing (BUILD-001, P1, confirmed gap)

The repository's own license remains MIT (`LICENSE:1-21`). That license does not
replace licenses of bundled dependencies. `THIRD_PARTY_COMPONENTS.md:1-30` covers
only separately fetched FFmpeg/Deno, while the default EXE bundles Python, Qt,
yt-dlp and transitive code. Source/spec comments correctly say FFmpeg/Deno are not
bundled by default, but this is not a full third-party notice inventory.

Read-only `PyInstaller.archive.readers.CArchiveReader` inspection of the existing
64,252,067-byte EXE found 1,359 CArchive entries and 1,776 embedded PYZ modules.
The PYZ contains 48 `mutagen` modules, 68 `Cryptodome` modules, 19 `requests`
modules, and the engine/EJS packages; the CArchive includes Python and Qt DLLs.
License-named entries cover yt-dlp, EJS, websockets and one setuptools vendor,
but no Python/Qt/requests/mutagen license bundle was found. The surrounding ZIP
contains only EXE, README, project MIT LICENSE, THIRD_PARTY_COMPONENTS and
DEPENDENCIES. No complete notice or corresponding-source package is supplied by
the release script (`build_release_windows.ps1:26-29`).

The EXE SHA-256 is
`43213b319893e5f49d9b310bccce65001f2d2a7c6f5eed004dea704c8fef357e`, matching
the release asset digest retrieved in the Git baseline audit. Parsing the archive
does not execute the EXE or validate its runtime behavior. Embedded source comments
may contain notices; that does not establish distribution compliance.

The actual CArchive also contains `PySide6/Qt6VirtualKeyboard.dll`, along with
QML/Quick libraries, although the UI directly imports only Core/Gui/Widgets.
Qt's 6.11 module documentation identifies Virtual Keyboard as commercial or
GPLv3; do not assume every collected Qt module has an LGPL option. Determine why
the hooks collected it and review whether it is needed before a future packaging
change. [Qt Virtual Keyboard licensing](https://doc.qt.io/qt-6.11/qtvirtualkeyboard-index.html).

Before future redistribution: enumerate exact collected modules/native libraries;
include their actual license/notice texts; resolve GPL-covered mutagen and any
combined-work/source obligations; document Qt LGPL/GPL/commercial choice and
applicable replacement/relinking obligations; retain exact FFmpeg/Deno source/build
and notices if distributed or installed by the app. Review icon provenance:
`icon.ico` has no recorded source/permission. No font files are tracked; Segoe UI
and Inter are names in QSS, not proof of font redistribution.

Qt specifically calls out third-party license acknowledgements and licenses of
used components. [Qt for Python licenses](https://doc.qt.io/qtforpython-6/licenses.html).
Python carries PSF and incorporated-component notices.
[Python license](https://docs.python.org/3.12/license.html). PyInstaller's exception
permits application distribution while retaining dependency obligations.
[PyInstaller license](https://www.pyinstaller.org/en/stable/license.html).

This is an evidence-based unresolved compliance review, not an automatic decision
to change the project's license. Do not publish a V3 package until exact artifact
obligations have been resolved and checked. Required tests: archive SBOM/notice
completeness, correspondence of binary versions to source/notices, and clean
packaged smoke. Complexity medium; regression risk low for notice files, higher
if dependency composition changes. Target Phase 11; capture provenance in Phase 03.

## Engine maintenance finding (DEP-003, P2, confirmed)

No independent engine update service exists; Python packages in the frozen EXE are
fixed at build time. Recommend the staged managed executable strategy in
[ADR-001](../architecture/decisions/ADR-001-DOWNLOAD-ENGINE.md). This is a planned
maintenance capability, not a present security incident or a Phase 00 migration.
