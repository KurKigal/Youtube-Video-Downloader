# Phase 10 QA and release readiness

Phase 10 starts at `87418eb3a7e0acef8f71766a1ea0d465f598ba65` on `feature/v3-development`. The application remains `2.0.2`. The feature freeze remains in effect.

**Phase 10 status — PASS WITH LIMITATIONS.** Windows release readiness, Linux release readiness and overall distribution readiness are **BLOCKED**.

## Verification and fixes

Windows 11 x64 build 26300, Python 3.12.10, SQLite 3.49.1, pytest 8.4.2, embedded yt-dlp 2026.8.19 and EJS 0.8.0. The initial environment used Qt/PySide6 6.11.2, external FFmpeg/FFprobe 8.1 and Deno 2.9.6. The final regression uses an isolated dependency overlay with Qt/PySide6 6.11.3, urllib3 2.8.0, certifi 2026.10.19 and Brotli 1.2.1. The local verification artifacts are under the ignored `.pytest-tmp` directory.

- Initial regression collected 478 cases. Progress showed 320 passes and one queue lease failure before the run stalled in Phase 07 and was interrupted. It produced no overall elapsed-time or skip/error summary. The two isolated cases passed in 1.37 s. The remaining desktop and root test selection passed 157 cases in 84.83 s.
- The initial thumbnail implementation fetched the full response before its size check. It now streams with an 8 MiB buffer cap, a read deadline and cancellation checks. Seven focused cases passed in 0.66 s.
- A Windows smoke observed a finished Qt thread with a stored result and the operation registry still occupied. The GUI now checks for a stopped thread while an operation is registered and settles it with the same identity and cleanup guard. The check stops when the registry clears. A regression case disconnects queued results and verifies one terminal outcome. The lifecycle and desktop follow-up passed 37 cases in 73.07 s.
- The first post-fix full run collected 481 cases and stopped at a Windows access violation in repeated `QApplication.setStyle` calls during UI fixture setup. Initialization now reuses the active Fusion style and equivalent font. The queue execution and store follow-up passed 20 cases in 5.19 s. The lifecycle and style follow-up passed 41 cases in 12.33 s. The application-wide style change required the consolidated full run.
- Windows twice refused to rename the validated FFmpeg directory after its executable probes, including with a bounded retry. The installer now moves prepared bytes before the probe and activates the manifest after health verification. An unreferenced generation remains invisible to discovery. Nine component generation tests passed in 0.59 s after the placement correction.
- The audited dependency floors now exclude versions affected by selected Qt, urllib3, certifi and Brotli advisories. OSV returned no matches for the 16 Python distributions sampled in the patched environment. The separate Qt and native binary advisory review remains required. [OSV API](https://osv.dev/docs/#tag/api) · [Qt advisory index](https://www.qt.io/security-advisories)
- The consolidated full run collected **482 cases** and completed in **116.32 s** with **480 passed, 2 failed, 0 skipped and 0 errors**. Both failures were Windows fixture defects. The venv launcher exited before its Python child released the stream capture file or the queue lease. The fixtures now launch the actual interpreter with the test import path where needed. A first focused run had seven passes and one import-path failure in 1.44 s. After restoring the import path, all eight affected tests passed in **1.89 s**. Production code stayed fixed after the consolidated run.

### Commands

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$env:PYTHONIOENCODING = 'utf-8'
.\.env\Scripts\python.exe -m pytest -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase10-baseline -ra --tb=short
.\.env\Scripts\python.exe -m pytest tests/phase04/test_queue_store.py::test_separate_process_lease_excludes_recovery_until_owner_exits tests/phase07/test_desktop_shell.py::test_compact_navigation_keyboard_theme_and_form_survives -o addopts='' -o faulthandler_timeout=20 -p no:cacheprovider --basetemp .pytest-tmp/phase10-triage -vv --tb=short
$phase10RootTests = @(Get-ChildItem -LiteralPath tests -Filter 'test_*.py' -File | ForEach-Object FullName)
.\.env\Scripts\python.exe -m pytest tests/phase07 tests/phase08 tests/phase09 $phase10RootTests -k 'not test_startup_reads_components_off_gui_and_restores_queue' -o addopts='' -o faulthandler_timeout=25 -p no:cacheprovider --basetemp .pytest-tmp/phase10-baseline-tail -ra --tb=short
.\.env\Scripts\python.exe -m pytest tests/phase01/test_analysis_cancellation.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase10-thumbnail -ra --tb=short
.\.env\Scripts\python.exe -m pip install --only-binary=:all: --retries 0 --timeout 15 --target .pytest-tmp/phase10-patched 'PySide6==6.11.3' 'urllib3==2.8.0' 'certifi==2026.10.19' 'brotli==1.2.1'
$env:PYTHONPATH = (Resolve-Path .pytest-tmp/phase10-patched).Path
.\.env\Scripts\python.exe -m pytest tests/phase01/test_operation_lifecycle.py tests/phase07/test_desktop_shell.py::test_compact_navigation_keyboard_theme_and_form_survives tests/phase09/test_desktop_integration.py::test_shortcuts_keep_worker_admission_and_tray_explicit_qt_quit_is_safe -o addopts='' -o faulthandler_timeout=35 -p no:cacheprovider --basetemp .pytest-tmp/phase10-lifecycle -ra --tb=short
.\.env\Scripts\python.exe -m pytest tests/phase03/test_component_generations.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase10-component-placement -ra --tb=short
$env:LOCALAPPDATA = Join-Path (Resolve-Path .pytest-tmp).Path 'phase10-final-data'
$phase10Components = (Resolve-Path .pytest-tmp/phase10-managed-data/YouTube-Downloader-V2/components).Path
$phase10Engine = (Get-Content -Raw -LiteralPath (Join-Path $phase10Components 'active.json') | ConvertFrom-Json).active.'yt-dlp'
$env:PHASE03_TEST_STANDALONE = Join-Path $phase10Components ('generations/' + $phase10Engine.generation + '/yt-dlp.exe')
.\.env\Scripts\python.exe -m pytest -o addopts='' -o faulthandler_timeout=45 -p no:cacheprovider --basetemp .pytest-tmp/phase10-final --junitxml .pytest-tmp/phase10-final.xml -ra --tb=short
.\.env\Scripts\python.exe -m pytest tests/phase04/test_queue_execution.py tests/phase04/test_queue_store.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase10-lease-detail -ra --tb=short
.\.env\Scripts\python.exe -m pytest tests/phase01/test_operation_lifecycle.py tests/phase07/test_desktop_shell.py -o addopts='' -o faulthandler_timeout=25 -p no:cacheprovider --basetemp .pytest-tmp/phase10-style -ra --tb=short
$env:PYTHONPATH = (Resolve-Path .pytest-tmp/phase10-patched).Path + ';' + (Resolve-Path .pytest-tmp).Path
.\.env\Scripts\python.exe -m pytest -o addopts='' -o faulthandler_timeout=45 -p no:cacheprovider -p phase10_observe --basetemp .pytest-tmp/phase10-consolidated --junitxml .pytest-tmp/phase10-consolidated.xml -ra --tb=short
$env:PYTHONPATH = (Resolve-Path .pytest-tmp/phase10-patched).Path
.\.env\Scripts\python.exe -m pytest tests/phase01/test_owned_processes.py tests/phase02/test_progress.py::test_eng006_streamed_process_stdout_observer_cancellation_reaps_owned_child tests/phase04/test_queue_store.py::test_separate_process_lease_excludes_recovery_until_owner_exits -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase10-direct-child -ra --tb=short
.\.env\Scripts\python.exe -m pytest tests/phase01/test_owned_processes.py tests/phase02/test_progress.py::test_eng006_streamed_process_stdout_observer_cancellation_reaps_owned_child tests/phase04/test_queue_store.py::test_separate_process_lease_excludes_recovery_until_owner_exits -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase10-direct-child-fixed -ra --tb=short
```

## Verification matrix

| Area | Status | Evidence and limits |
| --- | --- | --- |
| Phase 03 connected regression | VERIFIED | The JUnit inventory maps all historical connected selectors to **183 passing current cases** in one run. Phase 03's original 21 failures followed fixtures referencing earlier adapter locations. The three adapter cases used the verified official standalone executable via `PHASE03_TEST_STANDALONE`. The direct-child fixture follow-up also passed. [Phase 03 evidence](PHASE_03_IMPLEMENTATION_REPORT.md#targeted-windows-evidence) |
| Engine and file integrity | PARTIALLY VERIFIED | Loopback fixtures exercise embedded and standalone delivery, compatible MP4, stream merge, MP3/M4A and requested bitrate, both subtitle sources, embedding, metadata and thumbnail. Native FFmpeg fully decoded five generated primary outputs with `-xerror`, covering queue, merge, both subtitle cases and audio. |
| Public YouTube and EJS | PARTIALLY VERIFIED | Application analysis of Blender's *Big Buck Bunny* found 24 quality choices embedded and 25 standalone. Both calls resolved managed Deno. Embedded and standalone-preferred queue runs against the open trailer each published and fully decoded a 2,333,089-byte compatible MP4 and wrote history. Both reported analysis, transfer, processing and completion. EJS package and bundle health are distinct from explicit challenge tracing. Authenticated media remains open. [Blender Studio](https://studio.blender.org/projects/big-buck-bunny/) · [Public trailer](https://www.youtube.com/watch?v=GJVwbyAY4Sk) · [Upstream EJS setup](https://github.com/yt-dlp/yt-dlp/wiki/EJS) |
| Component activation and trust | VERIFIED | Isolated Windows install and discovery verified Deno 2.9.8, signed standalone yt-dlp 2026.11.23 and FFmpeg/FFprobe `n9.1-10-g918444b930-20261204`. The update check reported current. Offline rollback and re-selection preserved version identity. Fixture cases cover rejected signatures, unhealthy bytes, interruption and writer exclusion. Deno and FFmpeg rely on publisher HTTPS and validated release digests. |
| Persistence and storage | PARTIALLY VERIFIED | Tests exercise schema migration, immutable policy, independent queue/history retention, stable duplicate IDs, session resume, lock and corruption failures, related artifacts and conservative publication recovery. Child processes exited at recorded intent/publication/SQLite boundaries and were terminated during lease ownership. Physical power loss and network volumes require separate evidence. |
| Windows desktop | PARTIALLY VERIFIED | Native Qt selected all five pages at 720×560 and 150% scale with both languages and all three themes. The window hid to the tray during an actual loopback download, then restored and exited. The native folder picker opened and cancelled in a temporary directory. Qt tests cover cancellation, clipboard opt-in, validated drag and drop, queue admission, notification payloads and close while active. Physical theme changes, accepted picker selection, cross-app input, screen reader, multi-monitor transitions and displayed OS notifications remain manual. |
| Resource lifecycle | PARTIALLY VERIFIED | Nine native loopback downloads produced nine validated files and history records, with zero leftover staging directories and zero running Qt worker threads at the three checkpoints. Working set was 171.08, 187.60 and 188.90 MiB before transfer, after one transfer and after nine. Process handles were 1,116, 1,141 and 1,164. Idle CPU used 0.52% of one core over three seconds and logs occupied 1,248 bytes. The DB could be opened with exclusive file access after normal exit. The observed handle growth and short sample leave long-session and large-playlist behavior open. |
| Windows internal package | PARTIALLY VERIFIED | PyInstaller 6.22.2 built one isolated 64,637,733-byte candidate before the fixes. Its native window opened, startup recovery initialized SQLite schema 3 and a window close exited cleanly. It contains Qt Virtual Keyboard, Mutagen, EJS, Brotli and the certifi CA bundle. SHA-256 `956f50168e94691b795fa91c9862472ef5abb706e3eab48383416ee2755adb9a`. The candidate is local QA evidence. |
| Linux | NOT VERIFIED | WSL listed only the `docker-desktop` system distro and the Docker Linux engine was unavailable. No supported native desktop or package environment was available. |
| Repository hygiene | PARTIALLY VERIFIED | Tracked-tree filename and credential-pattern scans found no private key, common raw access-token marker, or generated DB/log/archive artifact. This was a bounded tracked-tree review. |
| Distribution obligations | FAILED | The candidate includes bundled copyleft components and notices and corresponding-source obligations remain unresolved. This blocks release approval. |

## Security and distribution review

- The application uses argument lists for subprocess launch, fixed component hosts, size and digest limits, the pinned standalone checksum signer and authenticated TLS. Publication verifies ownership and refuses collisions. Archive extraction checks member types and containment. The SQLite queries bind external values; dynamic SQL fragments come from fixed clauses. The reviewed Windows process tests cover owned children. External PATH executables and publisher trust for Deno and FFmpeg remain trust decisions. Linux process trees and native ACL or junction races lack complete coverage.
- Settings and queued records can contain an output path and a supported browser selector. History intentionally keeps normalized source URLs, titles and verified artifact paths locally. Raw browser credentials, signed extractor URLs, clipboard offers and subprocess dumps are excluded from persisted diagnostic summaries. The existing local error view can include path information. No authenticated extraction was performed.
- For the candidate's dependencies, urllib3 2.7.0, certifi 2026.7.22 and Brotli 1.2.0 matched advisories. The certifi trust issue is material to HTTPS component and media downloads. The Brotli decoder finding matters because this package can decode network responses. The patched Python overlay is test evidence. It does not change the pre-hardening executable or upstream standalone distributions. [urllib3 advisories](https://github.com/urllib3/urllib3/security/advisories) · [certifi advisory](https://github.com/certifi/python-certifi/security/advisories/GHSA-6q48-6c7w-9gw2) · [Brotli advisory](https://github.com/advisories/GHSA-9v8h-qqgm-4m35) · [FFmpeg advisories](https://ffmpeg.org/security.html) · [Deno advisories](https://github.com/denoland/deno/security/advisories)
- Final Qt/PySide6 packaging must provide the applicable LGPL/GPL or commercial terms, exact notices and corresponding Qt source or a valid source offer where applicable. The final package must enable replacement or relinking as required under LGPL. Qt Virtual Keyboard has GPLv3 or commercial terms. Confirm whether it is needed, then exclude unused payloads or resolve their terms. The project license was preserved. [Qt for Python licensing](https://doc.qt.io/qtforpython-6/commercial/index.html) · [Qt module licenses](https://doc.qt.io/qt-6/licensing.html)
- The yt-dlp wheel uses the Unlicense. The upstream standalone Windows bundle is GPLv3+ with bundled third-party terms. Mutagen is GPL-2.0-or-later and is present in the application archive. EJS includes Unlicense, MIT and ISC material. Managed FFmpeg/FFprobe selected the GPL build line. Deno is MIT with dependency notices. Record corresponding-source/build provenance when redistributing GPL binaries and exact licenses and notices for all included components. Verify `icon.ico` permission and provenance. [yt-dlp licensing](https://github.com/yt-dlp/yt-dlp#licensing) · [Mutagen COPYING](https://github.com/quodlibet/mutagen/blob/main/COPYING) · [EJS](https://github.com/yt-dlp/ejs) · [FFmpeg legal](https://ffmpeg.org/legal.html) · [Deno license](https://github.com/denoland/deno/blob/main/LICENSE.md)

## Reproducible smoke evidence

```powershell
.\.env\Scripts\python.exe -m PyInstaller --noconfirm --distpath .pytest-tmp/phase10-package/dist --workpath .pytest-tmp/phase10-package/work YouTubeDownloaderV2.spec
.\.env\Scripts\python.exe -u .pytest-tmp/phase10-packaged.py
.\.env\Scripts\python.exe -u .pytest-tmp/phase10-components.py
.\.env\Scripts\python.exe -u .pytest-tmp/phase10-live.py embedded
.\.env\Scripts\python.exe -u .pytest-tmp/phase10-live.py standalone
.\.env\Scripts\python.exe -u .pytest-tmp/phase10-public-transfer.py
$env:QT_QPA_PLATFORM = 'windows'
$env:QT_SCALE_FACTOR = '1.5'
.\.env\Scripts\python.exe -u .pytest-tmp/phase10-native.py
.\.env\Scripts\python.exe -u .pytest-tmp/phase10-picker.py
```

## Release gates and owner checks

- Windows release readiness is **BLOCKED** on clean packaging from reviewed dependencies, actual artifact advisories, notices, source provision and the remaining native workflow checks. Linux readiness is **BLOCKED** on a native build and desktop/engine validation. Overall distribution is **BLOCKED** on both platform gates and unresolved licensing and provenance.
- On an isolated Windows profile, change the OS appearance with System selected, move the window across scaling levels, use the native folder picker and Narrator, and observe actual tray notifications and cross-app clipboard and drag/drop. With separate approval use an isolated browser account for protected-media checks. Recheck working Windows packages for download, cancellation, recovery, component update/rollback and exit.
- On a supported Linux desktop, verify startup, DB recovery, both languages, accessibility, native tray and desktop behavior, embedded transfers and child-process cancellation. Exercise a disposable network-backed output directory and controlled VM crash or storage faults with owner-file sentinels. Record real power-loss evidence separately if available.
- Phase 11 can use these gates to resolve the exact release dependency set, provide notices and source, inventory artifacts and licenses, check provider digests and signatures and verify fresh Windows and Linux packaging. Publication requires the owner's separate approval.
