# Phase 00 repository inventory

Audit date: 2026-12-01 (Europe/Istanbul). Source baseline: `536e764c06f1493ae9fdc5678dc130338261dcca`, production tag `v2.0.2`. References below describe that commit; Phase 00 adds documentation and diagnostics only.

## Repository and preservation

Initial branch `main`, tracked tree clean, one untracked owner file `eski versiyon.zip` (137,644 bytes; SHA-256 `acf30fa617a9c9210b65315dec99af91a58ba56ce1aa6ccb2b90e47bd196fe52`). It remains untracked and unchanged. Its ZIP directory was inspected without extraction: 65 entries, 343,967 uncompressed bytes. It is owner material of unverified provenance, not an active entry point or a source to restore from.

Live `git ls-remote --heads --tags origin` verified main and the peeled `v2.0.2` tag at the baseline. Local `HEAD...origin/main` was `0 0`, with no diff. Remote URL is `https://github.com/KurKigal/Youtube-Video-Downloader.git`. Local branches initially: main, master (`5243979`), v2-rc1 (`e723f27`). Remote branches: main, v1.1 (`729e753`), v2-rc1 (`e723f27`). Historical references were preserved. New `checkpoint/pre-v3` stays at baseline; all changes are on `feature/v3-development`. No resets, stashes, main commits, tags or release operations.

## Complete tracked file map

| File(s) | Responsibility and execution status |
| --- | --- |
| `main.py` | Active script entry; calls `ui.main_window.run_app`. |
| `youtube_downloader/__init__.py` | Active package version `2.0.2`, agrees with pyproject and changelog. |
| `core/models.py` | Active mutable analysis/entry/progress/result dataclasses, immutable requests and enums; no persistent task model. |
| `core/formats.py` | Active height grouping, yt-dlp selector strings, audio postprocessors and expected extensions. |
| `core/results.py` | Active in-memory batch terminal summary; empty set becomes completed. |
| `core/errors.py` | Active text-pattern classification and Turkish user messages; retains raw technical text. |
| `core/humanize.py` | Active speed and ETA formatting for hooks. |
| `core/filenames.py` | Sanitizer tested in isolation; no active production caller found. yt-dlp owns actual download filename sanitization. Retain pending contract decision. |
| `services/analyzer.py` | Active embedded yt-dlp metadata/flat playlist extraction; first entry quality sampling, no browser cookie options. |
| `services/downloader.py` | Active embedded Python engine, yt-dlp hooks/options, cancellation event, output discovery and compatibility delegation. |
| `services/compatibility.py` | Active custom FFmpeg conversion/remux; subprocess ownership, probe and filesystem replacement. |
| `services/media_probe.py` | Active FFprobe JSON subprocess and codec/container interpretation. |
| `services/dependencies.py` | Active Python package presence/version and executable discovery/version probes; app-local then portable then PATH. |
| `services/dependency_repair.py` | Active Windows HTTPS archive/checksum download, extraction, individual binary replacement and validation. Linux repair unsupported. |
| `services/thumbnail.py` | Active thumbnail HTTP fetch; worker calls it after analysis, 8 MiB check occurs after buffering. |
| `ui/main_window.py` | Active 1,076-line module: QSS, preview widget, UI layout/responsiveness, validation, dependency dialogs/repair, analysis, playlist selection, request construction, worker wiring, progress, retry and completion dialogs. Most orchestration resides here. |
| `ui/workers.py` | Active three QObject workers: analysis, serial batch download, dependency repair; moved to window-owned QThreads. |
| `tests/test_compatibility.py` | Four pure conversion-plan/fraction cases; no FFmpeg execution. |
| `tests/test_dependencies.py` | Four discovery/flag cases; Windows-only assertion silently returns on other platforms. |
| `tests/test_dependency_repair.py` | Six checksum/lookup/architecture/flag cases; mocked requests/subprocess. |
| `tests/test_errors.py` | Six text-classification cases. |
| `tests/test_filenames.py` | Three sanitizer cases, not engine filename integration. |
| `tests/test_formats.py` | Three grouping/selector cases; baseline does not prove actual stream selection. |
| `tests/test_humanize.py` | Four speed/ETA formatting cases. |
| `tests/test_results.py` | Three cancellation/failure aggregation cases; no empty batch case at baseline. |
| `legacy/downloader-windows.py` | Preserved V1 CustomTkinter monolith; own main guard, threading, browser integration and automatic FFmpeg install. Not imported by V2 or spec. |
| `legacy/downloader-linux.py` | Preserved separate CustomTkinter/Linux implementation; not current Linux V2 entry. |
| `pyproject.toml` | setuptools metadata, Python >=3.12, runtime ranges, pytest dev extra, console entry `youtube-downloader`. No lint/type/coverage configuration. |
| `requirements.txt` | Duplicated runtime declarations; same direct requirements as pyproject, no lock. |
| `requirements-build.txt` | Runtime requirements plus pytest/PyInstaller ranges; not a resolved build lock. |
| `YouTubeDownloaderV2.spec` | Active Windows one-file, GUI-mode PyInstaller build, collects yt-dlp and EJS; embeds icon, not FFmpeg/Deno. |
| `build_release_windows.ps1` | Installs ranged dependencies, runs tests, deletes build outputs and constructs executable/ZIP. Audited, deliberately not executed. |
| `README.md`, `CHANGELOG.md` | Active Turkish setup/features and patch history; absence of environment lock, exact platform evidence and audit entry points addressed by additive Phase 00 docs. |
| `THIRD_PARTY_COMPONENTS.md` | External FFmpeg/Deno sources and repair description; incomplete notices for Python/Qt/transitive frozen dependencies. |
| `LICENSE` | MIT application source license, unchanged. Does not override third-party licenses. |
| `icon.ico` | Active PyInstaller icon; provenance/license not established from Git. No fonts/translations shipped separately. |
| `.gitignore` | Excludes bytecode, virtualenvs, pytest caches/temp, build/dist/release, part/ytdl/log and `ffmpeg_temp.zip`; does not generally exclude credentials/cookies/all archives. No files added to ignore merely to conceal owner material. |

## Recursive generated and local inventory

`scripts/phase00_diagnostics.py inventory` recursively enumerated files, including hidden/ignored directories, without executing/extracting their contents. Snapshot before docs writes: `.env` 12,089 files / 743,465,943 bytes; `.git` 195 files / 484,843 bytes; `build` 14 files / 80,542,649 bytes; `dist` one executable / 64,252,067 bytes; `release` six files / 128,091,186 bytes; `legacy` two files / 56,518 bytes. Counts for tests, caches, Git and docs change during the audit and are not immutable source manifests. Pytest-created `*current` links exist only inside ignored test scratch; no tracked source symlink was found.

`.env/` is an existing isolated Windows Python environment, with stale creation-location metadata; it runs but should be recreated rather than relocated as a reproducibility strategy. `.pytest_cache`, bytecode and `.pytest-tmp` are generated and not deliverables. `build/` includes PyInstaller TOC/PYZ/PKG/warning artifacts; `dist/` and `release/` contain previous binaries, inspected as archives/metadata, not launched. The existing executable hash matches the published v2.0.2 asset (see packaging audit). No runtime executable is tracked; `icon.ico` is a binary resource. No database, queue, settings store, translation tree, bundled runtime bin folder or frontend/npm/EJS application build exists.

All investigation targets in the request exist **except `.github/workflows/`**. No `.github` path occurs in `git log --all -- .github`; live GitHub API reports zero workflows and zero runs. This is an absent CI configuration, not evidence of a deleted workflow to restore. EJS means `yt_dlp_ejs` challenge-solving distribution, not a Node template/UI dependency.

## Execution, coupling and debt

`main.py` / console script -> `run_app` -> `MainWindow` -> Qt workers -> services -> embedded yt-dlp or subprocesses. Legacy scripts and filename sanitizer have no active V2 callers. `COMMON_HEIGHTS` in formats and the unused analyzer `Callable` import are potential cleanup only; do not delete in Phase 00. No import cycle was found among application modules. UI depends on services/core; services depend on core; core does not import Qt.

The source architecture and diagrams are in [current architecture](../architecture/CURRENT_ARCHITECTURE.md). The [debt register](TECHNICAL_DEBT_REGISTER.md) consolidates actionable defects and documentation, test, build and design gaps. README promises around validation/cancellation/dynamic quality must be interpreted with [candidate review](DEFECT_CANDIDATE_REVIEW.md), rather than treated as tested guarantees. No missing source has been guessed or restored.
