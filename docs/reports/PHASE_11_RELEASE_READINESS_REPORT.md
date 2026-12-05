# Phase 11 release readiness · 3.0.0

Local preparation on `feature/v3-development` starts at Phase 10 commit `6b152c3ece8771a7b199a5e8db13c501d28b558c`. The project retains its MIT license, application data directory and storage schemas. Publication requires separate owner authorization.

## Production preflight follow-up

This report preserves the original Phase 11 evidence. The official Windows x64 package uses a subsequent build. The production review found OpenSSL 3.5.7 duplicates and Universal CRT files carried in from the build host. These files are now excluded and the build enforces native-library provenance. CPython 3.14.10 uses the official CPython OpenSSL 3.5.10 binaries. The 3.5.10 fixes applicable to the 3.5 series are rated Low by OpenSSL. The two XML extensions are rebuilt with Expat 2.11.0 from the CPython 3.14 backport because the embedded engine parses remote XML. The HTTP decompressor uses Zstandard 1.6.0 because urllib3 accepts Zstandard responses. The production build manifest records the exact inputs. The production release page carries the new artifact checksums and verification results. [OpenSSL 3.5 notes](https://www.openssl-library.org/news/openssl-3.5-notes/) · [OpenSSL Windows update](https://github.com/python/cpython/pull/162951) · [Expat backport](https://github.com/python/cpython/pull/162501) · [Zstandard update](https://github.com/python/cpython/pull/162631)

## Reproducible Windows build

Windows 11 x64 build 26300, PowerShell 7, CPython 3.14.10 from the official x64 NuGet package, Qt/PySide6 Essentials and Shiboken 6.12.1, PyInstaller 6.22.2 and hooks 2026.10, pytest 9.0.3, SQLite 3.50.4 and OpenSSL 3.5.9. The toolchain manifest pins the CPython archive SHA-256 `f54ba67c9951c3d773ea47d2bb095150c037c399f0423a968bcda22809241784`. The 24-wheel lock records PyPI filenames, origin, exact versions and digests. `pip check` passed. The build used freshly installed wheels and no Phase 10 overlay. [CPython release](https://www.python.org/downloads/release/python-31410/)

```powershell
$phase11Cache = '.pytest-tmp/phase11'
$managed = (Resolve-Path '.pytest-tmp/phase10-managed-data/YouTube-Downloader-V2/components').Path
$engine = (Get-Content -Raw (Join-Path $managed 'active.json') | ConvertFrom-Json).active.'yt-dlp'
$env:PHASE03_TEST_STANDALONE = Join-Path $managed ('generations/' + $engine.generation + '/yt-dlp.exe')
.\build_release_windows.ps1 -OutputDirectory 'release/v3.0.0-windows-x64-verified' -PythonPackage "$phase11Cache/python.3.14.10.nupkg" -Wheelhouse "$phase11Cache/wheels" -SourceCache "$phase11Cache/sources"
```

The driver runs `python -m pytest -o addopts= -o faulthandler_timeout=45 -p no:cacheprovider --basetemp <output>/tests --junitxml <output>/tests.xml -ra --tb=short` in the locked environment. The final JUnit report records **496 collected, 496 passed, 0 failed, 0 skipped, 0 errors**. Pytest finished in **114.60 s** with 247 deprecation warnings from path and Qt drag-event APIs. The standalone adapter cases use the hash-verified official executable. Earlier runs passed 493 of 493, 494 of 494 and 495 of 495 cases. Each later full run followed a packaged finding that required a production fix. Source Python is declared for versions 3.12–3.14. A targeted update and localization run passed 12 checks. The app update check uses a fixed official API, stable numeric versions, bounded requests and an in-memory cache. The official release page opens on a separate explicit action.

The first package analysis pulled build tooling through yt-dlp's hook-discovery package, and the inventory check misclassified a standard `.log` module name. The rebuilt spec excludes build modules and retains runtime extractors, networking and EJS. The first archived build exposed a Windows defect in a PATH containing only system directories. Deno added a hard link to itself during JavaScript execution, so the managed component integrity check correctly rejected the shared file on the next operation. Two of three tasks failed and the candidate was moved to the isolated QA evidence directory. The app now opts out of Deno's automatic Node shim in its Windows process before any worker starts. The link-count and verified-generation guards still apply. The focused startup and generation selection passed **10 cases**, and the changed startup behavior required a new full regression and build. An already re-linked component can be reinstalled in Engine to get a new verified generation. [Deno shim implementation](https://github.com/denoland/deno/blob/v2.9.8/cli/node_compat_shim.rs)

The superseded `v3.0.0-windows-x64-rc` build completed both video jobs and exposed an MP3 failure after an in-place yt-dlp M4A fixup. A real FFmpeg loopback regression reproduced the same ownership error. A completed built-in fixup now refreshes the identity of its matched, previously checked private path before the next processor starts. The existing directory, file type and hard-link checks apply, and final publication still requires `after_move` and media validation. The fix passed **16 targeted cases** before the final build.

The superseded `v3.0.0-windows-x64-final` build completed the embedded MP4 and MP3 jobs. It also reached the actual standalone subprocess for the direct 360p stream, which rejected format `18`. yt-dlp treats an unquoted numeric selector as a number, while the format ID is stored as text. The adapter now quotes the validated ID. Its exact command selector passed a regression using yt-dlp's parser, and the three focused standalone cases passed with the official Windows executable.

```powershell
$out = 'release/v3.0.0-windows-x64-verified'
$python = "$out/env/Scripts/python.exe"
# The build driver ran these assembly commands after the final test pass.
& $python -I -m PyInstaller --noconfirm --distpath "$out/dist" --workpath "$out/build" YouTubeDownloader.spec
& $python -I scripts/windows_distribution.py "$out/artifacts" --stage "$out/dist/YouTubeDownloader" --sources .pytest-tmp/phase11/sources
& $python -I scripts/windows_distribution.py "$out/artifacts"
```

The GitHub workflow uses read-only repository permissions and pinned action commits. It builds and verifies the locked Windows ZIP on pull requests and manual runs. The workflow retains test and inventory evidence. No workflow was dispatched during Phase 11. Local build inputs are fixed and ZIP member order and metadata are deterministic. Byte-for-byte reproducibility across clean hosts and Authenticode are separate gates.

## Candidate artifacts

Files are under `release/v3.0.0-windows-x64-verified/artifacts/`. All 253 ZIP entries and each companion source file passed SHA-256 verification. The PE file and product version are 3.0.0 and the machine type is AMD64.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `YouTubeDownloader-v3.0.0-windows-x64.zip` | 42,709,264 | `52f31f0256672a0fb4c04e99d49758d033e0df635b43d799331fa9196ef981d9` |
| `build-manifest.json` | 55,796 | `0dae83afeb328114b6ae8369a3dad29fa8903b9d49296c783717127231b607f6` |
| `component-inventory.json` | 34,133 | `3e1ca23461aef52791b31b988a75d0dc65ddb0009d8e084850c5355296309abb` |
| `SHA256SUMS.txt` | 1,048 | `b91fae5f2c330206695dbcf35189d7ed9b6f07da9e9385066db76fbb0d40dd4f` |

`SHA256SUMS.txt` covers the ZIP, both external JSON files and all seven files under `source/`. Independent comparison verified all 65 input hashes in the build manifest against the working tree anchored at Phase 10. The archive inventory found no test tree, data stores, logs, legacy icon, owner archive or bundled FFmpeg, FFprobe, standalone yt-dlp or Deno executable.

## Packaged Windows verification

The smoke tests extracted the portable archive into isolated folders, set a Windows-only PATH and used separate AppData and Deno directories. The copied legacy data layout used `%LOCALAPPDATA%\YouTube-Downloader-V2`, schema 3 queue and history storage, persisted preferences and hash-verified managed generations. UI Automation exercised the native Widgets window and allowed confirmation of the visible 3.0.0 title and English controls. The test media was the Blender Foundation's open movie trailer under CC BY 3.0. [Trailer license](https://commons.wikimedia.org/wiki/File:Big_Buck_Bunny_Trailer_1080p.ogv)

| Workflow on the verified ZIP | Observed result |
| --- | --- |
| Embedded video and eligible standalone video | Both 360p MP4 downloads completed. The official standalone process executed the transfer for the eligible direct HTTPS source. Both files were 2,306,174 bytes and decoded fully with FFmpeg. |
| Embedded audio | The download, M4A fixup and MP3 conversion completed. The 794,925-byte MP3 decoded fully with FFmpeg. |
| Queue, history and collision protection | Three completed tasks and three matching history entries persisted after process exit. The duplicate filename received ` (1)`, the original retained its exact bytes and the unrelated sentinel remained intact. Successful attempts cleaned their private staging. The active component files retained a single hard link. |
| Cancellation and safe shutdown | A separate rate-limited task was cancelled by confirming the app's close prompt. The process exited with code 0 and the task persisted as cancelled with no final output. Normal exit also returned code 0. |
| Application version check | The explicit Settings action queried the official release API and displayed the expected up-to-date result. |
| Component update, installation and rollback | The separate managed yt-dlp update query completed. Rollback and re-selection restored the exact FFmpeg generation. Deno repair downloaded, checked and activated a new 2.9.8 generation, and the package exited with code 0. |
| Offline startup and preferences | A restart using unreachable loopback proxies recovered the existing local data, restored Turkish labels and retained the dark theme preference. The clean startup and shutdown used no media or remote update action. |
| Native folder selection | The Windows folder picker opened and accepted the isolated output directory. The persisted output preference matched the test folder after a clean exit. |
| Bounded resource smoke | Across 18 native Downloads/History reopen cycles, working set was 156,078,080 → 156,143,616 bytes. Handle and thread counts stayed at 1,106 and 11. This samples repeated navigation, while long transfer and all-day usage remain unmeasured. |

The managed generations used during QA came from their upstream releases. The portable ZIP contains the embedded runtime and the tools below are separate downloads.

| Managed component | Version and origin | Upstream asset SHA-256 |
| --- | --- | --- |
| FFmpeg and FFprobe | `n9.1-10-g918444b930-20261204`, FFmpeg-Builds | `f44eb79cd12cb432aace5e8a81f43924081cbbccd9931dec17ec132b36cf85da` |
| Deno | `2.9.8`, Deno Releases | `cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf` |
| Standalone yt-dlp | `2026.11.23`, yt-dlp Releases and signed checksum manifest | `622ed48023cac1daa52a3bf3a6ac38f03514de214b5f0fa069389fd0f6d17e5c` |

The isolated UI sessions exposed accessibility names. Physical OS theme changes, cross-app clipboard and drag/drop, native desktop toast presentation, hands-on keyboard focus and Narrator are owner checks. Authenticated browser profiles were outside the smoke session. The app update API check and the managed engine update query were separate actions.

## Security and distribution

- A version-specific OSV check returned no matches for the final 24-wheel set. An initial pytest advisory was addressed by pinning 9.0.3. Qt was advanced to 6.12.1 on the reviewed Windows line. The package uses the CPython release's OpenSSL 3.5.9. OpenSSL 3.5.10 was released after this CPython build and addresses low-risk issues in specific features. Reassess this exact native stack before approving an external release. [OSV](https://osv.dev/docs/#tag/api) · [pytest advisory](https://github.com/advisories/GHSA-6w46-j5rx-g56g) · [Qt advisories](https://www.qt.io/security-advisories) · [OpenSSL 3.5 notes](https://www.openssl-library.org/news/openssl-3.5-notes/)
- The package omits the former unproven icon, Qt Virtual Keyboard, Qt Quick/QML and Mutagen. FFmpeg handles the supported metadata operations and thumbnails are separate. CPython and wheel notices, the OpenSSL license, Qt release sources and the PyInstaller bootloader source accompany this candidate. Qt/PySide and Shiboken libraries are separate, replaceable files. Redistribution needs equivalent access to matching source alongside the ZIP, as documented in the [third-party notice](../../THIRD_PARTY_COMPONENTS.md). [Qt LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations) · [yt-dlp licensing](https://github.com/yt-dlp/yt-dlp#licensing)
- Microsoft Visual C++ DLLs are a system prerequisite. Use the official x64 redistributable where needed. The app contacts upstream for separately managed FFmpeg/FFprobe, Deno and standalone yt-dlp. Their exact executable versions and terms remain distinct from the embedded runtime. Recheck upstream advisories and corresponding-source status if mirroring any of those executables. [Microsoft redistributable](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist) · [FFmpeg advisories](https://ffmpeg.org/security.html) · [Deno advisories](https://github.com/denoland/deno/security/advisories) · [yt-dlp advisories](https://github.com/yt-dlp/yt-dlp/security/advisories)

## Readiness decisions

| Area | Decision | Evidence and remaining work |
| --- | --- | --- |
| Phase 11 | PASS WITH LIMITATIONS | The locked build, release documentation and local Windows candidate are complete. The platform and physical checks below cover the remaining scope. |
| Windows x64 | PASS WITH LIMITATIONS | Verify distribution on a second Windows profile or machine with the documented runtime. Review current native-library advisories and local signing expectations before public distribution. |
| Linux | BLOCKED | No supported native test environment was available. The only WSL distro is Docker's internal distro, and its engine is unavailable. Linux packaging and native workflow verification remain pending. |
| Overall publication | BLOCKED | The owner must approve the platform scope and the exact release materials. Any public scope that includes Linux requires its native verification. |

## Owner publication checks

1. Review the exact Windows ZIP, digests and corresponding-source files. Confirm the planned public platform scope before a Windows-only publication.
2. Verify the candidate on a separate clean Windows x64 profile with the documented CRT prerequisite. Check physical system theme, cross-app clipboard and drag/drop, OS toast presentation, keyboard focus and Narrator. Use only authorized media and a separately authorized test browser profile for authenticated flows.
3. Verify Linux natively before advertising a Linux artifact. The available WSL listing contains only Docker's system distro and its Linux engine is unavailable.
4. Approve the exact candidate revision, hashes, source materials, release title and release notes before any push, merge, tag, upload or GitHub Release operation.

**Proposed release title** YouTube Downloader 3.0.0

**EN** V3 adds a persistent download queue and history, verified file publication, per-item retry, optional standalone yt-dlp, advanced media controls and a bilingual desktop. See the [changelog](../../CHANGELOG.md) for feature scope.

**TR** V3 sürümü kalıcı indirme kuyruğu ve geçmiş, doğrulanmış dosya kaydı, öğe bazında yeniden deneme, isteğe bağlı bağımsız yt-dlp ve Türkçe/İngilizce masaüstü sunar. [Değişiklik günlüğü](../../CHANGELOG.md)
