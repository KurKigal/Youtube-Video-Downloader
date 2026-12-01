# Reproducible development environment

Recorded 2026-12-01; baseline `536e764c06f1493ae9fdc5678dc130338261dcca`. No global installation, dependency upgrade, component download or repair was performed.

## Observed Windows environment

Windows 11 x64, OS build 10.0.26300; `.env` runs CPython 3.12.10 (AMD64), `include-system-site-packages=false`. Bare `python` is 3.14.3 and `py -0p` lists only 3.14; all application checks explicitly used `.env\Scripts\python.exe`. The existing venv's creation-location metadata is stale and is not published. CIM OS querying was access denied; OS identity was obtained through Python/platform and .NET RuntimeInformation instead.

| Component | Actual observation |
| --- | --- |
| Python support declaration | `>=3.12`, no upper bound; only 3.12.10 tested here, not all declared versions |
| PySide6 / shiboken6 | 6.11.2 |
| yt-dlp / yt-dlp-ejs | 2026.8.19 / 0.8.0, Python modules |
| requests | 2.34.2 |
| pytest / PyInstaller | 8.4.2 / 6.22.2 |
| setuptools / pip | 84.0.0 / 25.0.1; wheel distribution absent |
| FFmpeg / FFprobe selected by application | Existing repaired user-local Gyan 9.0.1 essentials; executable/version checks and native conversion passed |
| FFmpeg / FFprobe on PATH | Gyan 8.1 full build; version checks passed, lower discovery priority |
| Deno | Application reports unavailable; PATH WinGet link cannot launch (no application associated). Not repaired in Phase 00 |
| EJS | Distribution present/importable; real challenge solving unverified without working Deno/network exercise |
| Coverage/static tools | No coverage package, linter or type checker configured; none installed for this audit |

`pip check`: no broken requirements. This proves installed dependency metadata consistency, not extractor freshness, runtime availability or vulnerability freedom. Dependencies declared in pyproject and requirements agree, but version ranges/unbounded `yt-dlp[default]`, unlocked transitive dependencies and setuptools/wheel build requirements do not reproduce the tested environment. [Windows snapshot](environment/requirements-windows-py312.txt) is an observed version inventory without hashes, not a universal lock/security endorsement. Windows-only packages must not be copied wholesale to Linux. No fresh installation from this snapshot was attempted.

## Windows setup (documented recipe, not a fresh install executed here)

Install a trusted CPython 3.12 x64 interpreter and create a new isolated environment. If `py -3.12` is not registered, invoke the installed 3.12 executable explicitly.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
# For this observed Windows snapshot instead of newly resolved ranges:
# .\.venv\Scripts\python.exe -m pip install -r docs/reports/environment/requirements-windows-py312.txt
New-Item -ItemType Directory -Force .pytest-tmp | Out-Null
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m pytest -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/local -ra
.\.venv\Scripts\python.exe scripts/phase00_diagnostics.py syntax-imports
.\.venv\Scripts\python.exe scripts/phase00_diagnostics.py dependencies
.\.venv\Scripts\python.exe main.py
```

Do not run `build_release_windows.ps1` as an environment setup command: it installs ranged dependencies and deletes generated output directories. The setup recipe requires network/package availability and is not a verified lock-based rebuild. Source startup does not require installing the project package; testing the installed console entry requires `pip install -e '.[dev]'` in an isolated environment and separately satisfying build requirements; this packaging path was not exercised here.

FFmpeg and FFprobe must be a compatible trusted pair; Deno must be a supported upstream version compatible with the installed yt-dlp/EJS tuple. Use versioned official/provider packages or OS package management and record provenance and hashes. App discovery is repaired user bin -> source/release `bin` -> source/executable directory -> PATH. Bundled execution uses `sys.executable` for portable discovery, not the PyInstaller extraction directory. Do not replace existing binaries during baseline setup. Repair transaction weaknesses are tracked as DEP-001.

## Linux setup (not executed on this Windows host)

Use a distribution-supported Python >=3.12 with venv support, trusted system FFmpeg/FFprobe and Deno. Install the system libraries required by the chosen PySide6 wheel/platform plugin (X11/XCB or Wayland and graphics libraries); exact package names vary by distribution. No claimed universal apt command or Linux binary artifact is supplied.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt 'pytest>=8.3,<9'
mkdir -p .pytest-tmp
.venv/bin/python -m pip check
.venv/bin/python -m pytest -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/local -ra
.venv/bin/python scripts/phase00_diagnostics.py syntax-imports
.venv/bin/python scripts/phase00_diagnostics.py dependencies
.venv/bin/python main.py
```

`QT_QPA_PLATFORM=offscreen` permits a Qt construction smoke in headless CI; it does not validate a native compositor, keyboard focus, display scaling or visual layout. Automatic repair is Windows-only; Linux binaries are not downloaded by the app. XDG_DATA_HOME or `~/.local/share/YouTube-Downloader-V2` is the discovery root. No admin access is needed for Python venvs; OS runtime packages may need normal administrator-managed installation outside this phase.

## Recorded validation commands

See [baseline test report](BASELINE_TEST_REPORT.md) for commands, counts, errors and scope. Source/packaged differences and distribution obligations are in [dependency/license](../audits/DEPENDENCY_AND_LICENSE_AUDIT.md) and [packaging/CI](../audits/PACKAGING_AND_CI_AUDIT.md). No tested tuple should be called release-ready while Deno, Linux and packaged startup remain unverified.
