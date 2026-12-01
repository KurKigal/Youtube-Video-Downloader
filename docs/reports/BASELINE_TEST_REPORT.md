# Phase 00 baseline test report

Date: 2026-12-01, Windows 11 x64 (10.0.26300), existing isolated CPython 3.12.10 / pytest 8.4.2, baseline `536e764c06f1493ae9fdc5678dc130338261dcca`. No runtime source/dependency changes. Commands ran at repository root. Personal paths and machine-local traceback prefixes are intentionally omitted. [Environment/setup](DEVELOPMENT_ENVIRONMENT.md) records versions and reproducibility limits.

## Automated executions

| Exact command | Collected | Passed | Failed | Skipped | Errors | Actual result |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `.\.env\Scripts\python.exe -m pytest --basetemp .pytest-tmp/phase00-baseline -ra` | 33 | 32 | 0 | 0 | 1 | 0.61 s; FileNotFoundError WinError 3 creating basetemp because parent `.pytest-tmp` did not exist. Two existing cache-write warnings (WinError 5). This was an invocation/environment setup error, preserved here. |
| `.\.env\Scripts\python.exe -m pytest -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase00-baseline-corrected -ra` | 33 | 33 | 0 | 0 | 0 | 0.35 s, after `New-Item -ItemType Directory -Force .pytest-tmp`; original tests unchanged. |
| `.\.env\Scripts\python.exe -m pytest tests/phase00/test_engine_characterization.py -q --basetemp .pytest-tmp/phase00-engine` | 16 | 16 | 0 | 0 | 0 | One existing cache permission warning. Offline mock/temp observations. |
| `.\.env\Scripts\python.exe -m pytest tests/phase00/test_lifecycle_repair_characterization.py --basetemp .pytest-tmp-phase00-lifecycle -rA` | 5 | 5 | 0 | 0 | 0 | 5.61 s; one existing cache permission warning. Generated scratch removed after verifying its workspace location. |
| `.\.env\Scripts\python.exe -m pytest tests/phase00/test_lifecycle_repair_characterization.py --basetemp .pytest-tmp/lifecycle -p no:cacheprovider -rA` | 5 | 5 | 0 | 0 | 0 | 1.01 s; clean targeted rerun without cache warnings. |
| `.\.env\Scripts\python.exe -m pytest -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase00-final -ra` | 54 | 54 | 0 | 0 | 0 | 1.55 s, complete original + added suite; no warnings. |

**The 21 added passing cases characterize current behavior, including defects. They do not prove those defects are fixed.** They intentionally show existing sibling/backup deletion using synthetic bytes, wrong/temporary output success, empty batch completion, missing video acceptance, option divergence, unavailable first playlist entry, combined nonexistent HDR/FPS, lower AVC selection, identical profiles, processing at 100%, late cancellation success, replacement without rollback, worker terminal-signal loss and overlapping analysis scheduling with fake threads. Phase 01/02/03 must replace/invert the corresponding observed-bug assertions as the intended contract changes; do not change tests merely to hide a failure.

Baseline tests use pytest, eight modules/33 cases. No baseline UI, actual network download, process cancellation, update transaction or native conversion integration tests existed. `tests/test_dependencies.py::test_user_bin_is_under_localappdata_on_windows` silently returns on non-Windows; here its Windows assertion did execute. Existing subprocess/HTTP test doubles do not prove executable installation succeeds. Added fake-thread test does not exercise a native concurrent Qt event loop.

## Other commands and actual results

These diagnostics are not pytest collections; collected/pass/fail/skip counts are **not applicable**. A successful command is limited to its stated assertion.

| Exact command | Status | Actual observation / limitation |
| --- | --- | --- |
| `.\.env\Scripts\python.exe -m pip check` | Verified | `No broken requirements found.` No package upgrades or installation. |
| `.\.env\Scripts\python.exe -m pip list --format=json` and `-m pip freeze --all` | Verified inventory | Snapshot saved without personal paths; not a hashed lock or clean-install validation. |
| `.\.env\Scripts\python.exe scripts/phase00_diagnostics.py syntax-imports` | Verified syntax/import subset | 29 source/test/legacy Python files parsed by AST, 17 active entry/package modules imported. Legacy modules parsed but not imported (obsolete GUI dependencies); scripts/spec are additionally parsed during final artifact verification. No lint/type analysis claim. |
| `.\.env\Scripts\python.exe scripts/phase00_diagnostics.py dependencies` | Partially verified runtime | yt-dlp 2026.8.19/EJS0.8.0 present; selected FFmpeg/FFprobe9.0.1 work; Deno unavailable. Python `find_spec` alone does not exercise JS solving. |
| `.\.env\Scripts\python.exe scripts/phase00_diagnostics.py ui-smoke` | Partially verified UI | Actual MainWindow constructed, shown on Qt offscreen platform, processed events and closed idle; title V2, minimum720x560, cookie selection None, no active threads. Dependency refresh mocked to prevent probes/dialogs; real health checked separately. No screenshot/native interaction/scaling/active close validation. |
| `.\.env\Scripts\python.exe scripts/phase00_diagnostics.py media-smoke` | Verified narrow native integration | Real selected FFmpeg/FFprobe processed 0.2 s synthetic64x64 10FPS MKV (mpeg4/AAC) -> H264/AAC MP4. Output exists, expected source removal occurred entirely in a new owned temp directory. No real download or user-owned media used. |
| `ffmpeg -version`, `ffprobe -version`, `ffmpeg -L` | Verified PATH binaries only | Gyan8.1 full build; GPLv3-or-later license reported. App selects higher-priority existing user-local9.0.1 essentials. Separate selected `-L` command also reports GPLv3-or-later/enable-gpl/enable-version3. |
| `deno --version` | Failed | WinGet PATH alias cannot launch: no application associated with the specified file. App discovery reports no available Deno. No repair/install attempted. |
| `.\.env\Scripts\python.exe -c "import importlib.util; print(importlib.util.find_spec('coverage') is not None)"` | Not applicable coverage | False; coverage plugin absent, no configured coverage threshold. No percentage invented or permanent dependency added. |
| `.\.env\Scripts\python.exe scripts/phase00_diagnostics.py inventory` | Verified enumeration | Recursive local/ignored/generated inventory; dynamic counts in repository inventory. Does not certify every environment/library file's behavior. |

A preliminary ad hoc call to nonexistent `DependencyService.inspect()` failed with AttributeError; inspection was corrected to the actual `check_all()` API and the reusable diagnostic uses it. A preliminary inline inventory command failed PowerShell quoting; the checked-in Python diagnostic replaced it. These were audit command errors, not application findings. Plain `python --version` returned3.14.3; that interpreter was not used to validate the app. `Get-CimInstance Win32_OperatingSystem` was denied; Python/.NET provided OS identity.

Native selected-license command (reproduce without publishing personal executable paths):

```powershell
@'
from youtube_downloader.services.dependencies import DependencyService
import subprocess
p = DependencyService().ffmpeg_path()
r = subprocess.run([p, "-L"], capture_output=True, text=True)
print(r.stdout)
print(next((line for line in r.stderr.splitlines() if "configuration:" in line), "unavailable"))
'@ | .\.env\Scripts\python.exe -
```

## Unverified and failed scenarios

- **Failed prerequisite:** working Deno absent; EJS challenge execution not verified. Runtime readiness is not PASS merely because metadata and pip check pass.
- **Not verified:** Linux tests/GUI/packaging; Python3.14 behavior; native Windows clipboard/tray/HiDPI/focus/accessibility; packaged executable startup/download/cancel; actual browser cookie access and restricted/private media; live YouTube/network extraction; large/heterogeneous playlists; resume across protocol types; concurrent real analyses; active-work close, native process-tree cleanup and long-run memory/CPU behavior; native locked binary/ACL/junction/interrupted repair.
- **Partially verified:** cancellation/shutdown and installer safety are source/mock observations. Actual local media conversion works in the narrow successful path; failure/interruption and user-path collision platform behavior need future native fixtures.
- **Not applicable in Phase 00:** DB migrations, queue/history persistence and future features; no database was created.
- **Not executed:** unconfigured lint/typecheck, coverage measurement, release script, PyInstaller build, CI workflows or production releases. No external large media, executable versions or authenticated sessions were accessed.

Audit completion is **PASS WITH LIMITATIONS**, not production certification. See [candidate review](../audits/DEFECT_CANDIDATE_REVIEW.md), [security](../audits/SECURITY_AND_PRIVACY_AUDIT.md), and [Phase 01 gates](../roadmap/PHASE_ACCEPTANCE_CRITERIA.md).

Final artifact review additionally AST-parsed31 Python/spec files (including diagnostics and build spec), checked every local Markdown file link across17 documents including README (zero missing targets), mechanically counted31 unique debt IDs with the recorded severity totals, confirmed the owner archive SHA-256 unchanged and verified an empty production-source/configuration diff. Secret/private-path pattern review found no matches in added documentation/scripts/tests. This is scoped content review, not a comprehensive historical secret scanner or malware scan.
