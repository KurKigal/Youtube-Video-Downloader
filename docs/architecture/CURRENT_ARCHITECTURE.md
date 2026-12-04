# Current architecture: V2.0.2 baseline

Audit date: 2026-12-01. Source baseline: `536e764c06f1493ae9fdc5678dc130338261dcca`.
This document describes the existing implementation. Proposed changes belong in
[V3_TARGET_ARCHITECTURE.md](V3_TARGET_ARCHITECTURE.md). Source line numbers refer to
that baseline, not generated build copies.

**Phase 01 addendum (2026-12-02):** the sections below remain the historical
V2.0.2 audit. Current production changes now establish one transient operation
registry, typed worker outcomes, guarded queued callbacks, native-thread cleanup
and deferred close/cancellation. See [OPERATION_LIFECYCLE.md](OPERATION_LIFECYCLE.md)
for the implemented worker/thread/repair diagrams and limits, and
[FILE_ARTIFACT_OWNERSHIP.md](FILE_ARTIFACT_OWNERSHIP.md) for safe artifact
validation/finalization. No queue, database, engine migration or UI redesign was
introduced. Source line numbers below intentionally still refer to the baseline.

**Phase 02 addendum:** the embedded engine now uses shared URL and authentication
policy, bounded playlist sampling and per-item format selection. The download
worker tracks typed transfer and processing stages and supports ordered item
retry. Verified session-only transfer checkpoints and capacity checks run within
Phase 01's artifact boundaries. See [DOWNLOAD_ENGINE_POLICY.md](DOWNLOAD_ENGINE_POLICY.md)
and the [Phase 02 implementation report](../reports/PHASE_02_IMPLEMENTATION_REPORT.md).

**Phase 03 addendum.** The opt-in standalone yt-dlp adapter uses structured metadata and progress, with Windows process-tree ownership. The common backend retains the embedded path for operations that need guarded recovery or native yt-dlp processing. Components now install into immutable private generations and select an active set atomically. See [ADR-001](decisions/ADR-001-DOWNLOAD-ENGINE.md) and the [Phase 03 report](../reports/PHASE_03_IMPLEMENTATION_REPORT.md).

**Phase 04 addendum.** The desktop uses a SQLite download queue in application data. A serial scheduler reuses the existing analyzer and backend, preserves committed playlist children and reconciles interrupted publication against durable file evidence. See the [task state machine](DOWNLOAD_TASK_STATE_MACHINE.md) and the [Phase 04 report](../reports/PHASE_04_IMPLEMENTATION_REPORT.md).

**Phase 05 addendum.** Queue and immediate downloads share a local, paged history in SQLite schema version 2. History retention is independent of queue entries and media files. Availability checks run on a worker and compare file metadata. Publication recovery retains stronger byte validation. See the [Phase 05 report](../reports/PHASE_05_IMPLEMENTATION_REPORT.md).

**Phase 06 addendum.** Immediate and queued requests share immutable advanced media options. The analyzer exposes subtitle inventory and selected-stream size hints. The backend uses owned FFmpeg processing and publishes validated companion files with the primary artifact. SQLite version 3 retains verified companion references. See the [Phase 06 report](../reports/PHASE_06_IMPLEMENTATION_REPORT.md).

**Phase 07 addendum.** `ui/shell.py` owns the five-page sidebar and shared activity display. The download form, component controls and session theme picker live in `ui/pages/`. The existing queue and history panels are mounted once as pages. `ui/themes.py` applies two palettes to shared QSS. `MainWindow` retains the operation registry, request construction and service routing. Component probes and output path checks run in workers. The scheduler, SQLite schema and artifact validation retain their existing ownership. See the [Phase 07 report](../reports/PHASE_07_IMPLEMENTATION_REPORT.md).

**Phase 08 addendum.** `services/settings.py` validates typed desktop preferences in a versioned `QSettings` INI group. `MainWindow` applies changes to the new-request controls when idle and keeps existing queue and retry snapshots. `ui/localization.py` rerenders bound messages in Turkish or English without recreating views. `ui/themes.py` observes Qt system appearance for System mode. See the [Phase 08 report](../reports/PHASE_08_IMPLEMENTATION_REPORT.md).

## Components and dependency direction

`main.py:1-5` and the console entry in `pyproject.toml:19-20` both call
`youtube_downloader.ui.main_window.run_app`. The active package has 16 Python files
including its package initializer. `legacy/` is not imported by the active entry.
The current engine is the imported `yt_dlp` Python module, not an independently
updated executable. FFmpeg, FFprobe and Deno are discovered external programs.

```mermaid
flowchart TD
    Entry[main.py / console entry] --> UI[MainWindow and global QSS]
    UI --> Workers[AnalysisWorker / DownloadWorker / DependencyRepairWorker]
    UI --> Discovery[DependencyService]
    Workers --> Analyze[MediaAnalyzer]
    Workers --> Download[YtDlpBackend]
    Workers --> Repair[DependencyRepairService]
    Workers --> Thumb[fetch_thumbnail]
    Analyze --> YT[embedded yt_dlp module + EJS]
    Download --> YT
    Analyze --> Discovery
    Download --> Discovery
    Download --> Compat[CompatibilityService]
    Compat --> Probe[MediaProbeService]
    Compat --> FF[FFmpeg subprocess]
    Probe --> FP[FFprobe subprocess]
    YT --> Deno[Deno runtime / yt-dlp postprocessors]
    Repair --> Provider[HTTPS Gyan / Deno GitHub release assets]
    Repair --> LocalBin[user-local bin directory]
    Discovery --> LocalBin
    Analyze --> Models[core models and format helpers]
    Download --> Models
    UI --> Models
```

There are no source-level import cycles among active modules: UI imports workers
and services; workers import services; services import core and dependencies;
core does not import UI. The services are already useful extraction seams.
Coupling is primarily orchestration and shared instances rather than a circular
import problem.

| Module | Responsibility and important coupling |
| --- | --- |
| `ui/main_window.py:257-1063` | Constructs widgets; owns selection, output path, analysis, three thread/worker reference pairs, dependency status, retry action, progress and error dialogs. Contains download-request policy and repair/retry orchestration. |
| `ui/workers.py:12-75` | Qt signal adapters around synchronous services. Analysis also fetches thumbnails. Downloads run sequentially and mutate progress objects to add playlist position. |
| `services/analyzer.py:12-110` | Extracts flat playlist metadata, fully analyzes one representative item, maps upstream dictionaries into dataclasses. |
| `services/downloader.py:28-227` | Options, engine invocation, progress, cancellation flag, path discovery, compatibility conversion, error classification. |
| `services/compatibility.py:31-112` | Probes, plans remux/transcode, owns one custom FFmpeg process, validates output and replaces source files. |
| `services/media_probe.py:39-71` | Blocking FFprobe execution and JSON-to-`ProbeResult` mapping. |
| `services/dependencies.py:25-133` | Runtime package availability and executable discovery/version probes. |
| `services/dependency_repair.py:40-249` | Windows binary download, digest verification, extraction, installation, validation and repair result. |
| `core/models.py` / `core/results.py` / `core/errors.py` | Request/result data, batch aggregation and text-based error classification. No persistence. |

`MainWindow` is the main excessive-responsibility class (`ARCH-001`): more than
800 lines cover view construction and application orchestration. The backend is
the next policy concentration, but splitting it wholesale before output safety
tests would increase regression risk.

## Startup and runtime discovery

`run_app:1066-1076` creates/reuses QApplication, sets Segoe UI 10pt and the global
dark QSS, constructs the window, sizes it against primary-screen geometry, shows
it and schedules a Windows repair offer after 350ms. `MainWindow.__init__:264-283`
creates shared dependency/analyzer/backend/repair instances. Default output is
the user's Downloads directory, falling back to the home directory.

Discovery is synchronous on the GUI thread (`_refresh_dependencies:568-580`):
`check_all` checks `yt-dlp`, `yt-dlp-ejs`, FFmpeg, FFprobe and Deno. Executable
version checks may each wait up to five seconds (`dependencies.py:107-113`), so
three stalled binaries can delay window construction by roughly 15 seconds.
Checks are repeated before downloads and after repair. Missing PySide6 or yt-dlp
can fail imports before the dependency-status UI exists.

```mermaid
flowchart TD
    Start[Construct MainWindow] --> Check[check_all on GUI thread]
    Check --> Python[find_spec + package metadata]
    Check --> Find[find_executable for each binary]
    Find --> User[user-local bin first]
    User --> Portable[release bin / executable directory or source root]
    Portable --> Path[system PATH]
    Path --> Version[run version command with 5s timeout]
    Version --> Status[update status label]
    Status --> Missing{Windows and missing runtime?}
    Missing -->|user chooses Install / Repair| Worker[repair QThread]
    Missing -->|declines / other OS| Idle[remain available with warning]
    Worker --> Hash[fetch checksum then stream and hash archive]
    Hash --> Extract[extract into TemporaryDirectory]
    Extract --> Replace[copy to fixed .new then os.replace]
    Replace --> Validate[execute installed replacement]
    Validate --> Refresh[refresh backend and check_all]
    Refresh --> Retry[optional scheduled analyze/download retry]
```

The diagram's replace-before-validate ordering is actual behavior, not the target
transaction design (`DEP-001`). Linux repair returns an unsupported result
(`dependency_repair.py:49-50`); it does not invoke a package manager.

## Download lifecycle

```mermaid
sequenceDiagram
    participant U as User / MainWindow
    participant A as AnalysisWorker / MediaAnalyzer
    participant Y as embedded yt-dlp
    participant W as DownloadWorker / backend
    participant C as CompatibilityService / FFprobe / FFmpeg
    U->>A: analyze_url(nonempty string)
    A->>Y: extract_info(download=False)
    opt playlist
        A->>Y: analyze_single(entries[0].url)
    end
    A-->>U: metadata, quality rows, thumbnail bytes
    U->>U: select height/profile/audio/browser/output/items
    U->>W: list of immutable DownloadRequest values
    loop sequential selected items
        W->>Y: extract_info(download=True), hooks
        Y-->>U: transfer and postprocessing progress
        W->>W: resolve final path from candidates / ID scan
        opt compatible MP4 profile
            W->>C: probe, optional remux/transcode, validate, replace
        end
        W-->>W: DownloadResult
    end
    W-->>U: results list
    U->>U: summarize_results and completion/error/repair dialog
```

1. URL input checks only whitespace/nonempty (`main_window.py:756-760`); no
   application URL policy exists. Return and the Analyze button both call the
   same slot (`326`, `330`).
2. Metadata and video qualities come from analyzer (`analyzer.py:16-81`). A
   playlist's first non-null flat item is the sole full representative. Available
   audio codecs/bitrates are not separately discovered for UI selection.
3. UI quality rows retain height only (`main_window.py:811-814`), while labels
   can display FPS/HDR. Audio UI is a static list (`382-389`).
4. `start_download:860-935` checks media runtimes, captures options and selected
   URLs into requests, resets the shared backend cancellation flag and starts a
   worker. The backend creates the output directory before its try boundary
   (`downloader.py:59-60`, `103`), so setup exceptions can escape the worker.
5. `_build_options:140-185` controls selector, templates, retries, fragment
   concurrency, browser cookies, Deno and FFmpeg paths. Analysis has no matching
   browser-cookie configuration (`ENG-003`).
6. Download hooks check a threading event (`68-90`), capture filenames and emit
   speed/ETA. Transfer finished and postprocessing use 100%, even while expensive
   work remains (`90`, `99`, `119`).
7. Final-path resolution (`187-227`) tries upstream paths and substituted
   extensions, then the newest matching video-ID file. It does not establish
   ownership/freshness (`DATA-002`).
8. Compatible-MP4 validation/conversion applies only to that video profile.
   Conversion accepts missing video streams and can overwrite sibling files;
   details are in [the candidate review](../audits/DEFECT_CANDIDATE_REVIEW.md).
9. Backend errors inside its try become `DownloadResult` with a classified code
   and raw technical detail (`126-138`). Other profiles/audio use existence as
   output validation. Batch completion and partial/cancel/error UX are handled
   by `_download_finished:950-1030`.
10. Retry schedules `start_download` using the still-selected item set
    (`1046-1049`), not failed-child identity. No queue/history exists.

## Thread ownership, cleanup and shutdown

```mermaid
flowchart LR
    GUI[GUI thread / MainWindow] -->|creates parented QThread| AT[analysis thread]
    GUI -->|creates parented QThread| DT[download thread]
    GUI -->|creates parented QThread| RT[repair thread]
    AT --> AW[AnalysisWorker moved to thread]
    DT --> DW[DownloadWorker moved to thread]
    RT --> RW[DependencyRepairWorker moved to thread]
    AW -->|finished / failed| Slots[GUI slots + thread.quit]
    DW -->|finished only| Slots
    RW -->|finished / failed| Slots
    Slots --> Cleanup[thread.finished: worker.deleteLater, thread.deleteLater, clear references]
    DW --> Backend[shared backend + threading.Event]
    Backend --> CP[CompatibilityService active-process lock]
    CP --> Proc[custom FFmpeg child process]
    GUI -->|cancel direct call| Backend
```

The GUI owns QThreads as QObject children and stores a single reference pair per
operation type. Connections are at `main_window.py:656-670`, `770-783`, `923-935`.
Worker signals cross to GUI slots, while service calls run synchronously inside
the worker. There is no single task owner, operation generation ID or immutable
event envelope. Shared services are reused across operations.

Confirmed lifecycle gaps:

- `STAB-001`: disabling Analyze does not disable the URL field's Return signal or
  guard the slot. A second analysis overwrites references; a late result can
  replace newer metadata and an old thread's unconditional cleanup can clear
  newer references (`1057-1059`). Download/repair controls also do not provide a
  central operation guard. The characterization uses fake threads, not real
  racing network calls.
- `STAB-002`: there is no `closeEvent`, `aboutToQuit`, worker stop/wait contract or
  subprocess-tree shutdown. Normal terminal signals arrange cleanup; closing
  during work is outside that path. Exact native crash/orphan outcomes need
  active-work tests on Windows and Linux.
- `STAB-004`: DownloadWorker has no outer exception/finally and no failed signal
  (`workers.py:31-56`). A directory/setup exception can prevent finished and
  thread.quit; a safe direct-run characterization confirms no terminal signal.
- `ARCH-001`: dependency version probes block the GUI; QSS and orchestration
  live in the same module. Ordinary metadata/download/repair networking is
  already moved to workers.

Cancellation is cooperative for yt-dlp at progress-hook boundaries. Only the
custom conversion process is retained by CompatibilityService; cancel calls
`terminate` without wait/kill escalation (`compatibility.py:38-42`). FFprobe has
a 30-second timeout but no cancellation token. Custom conversion's
`communicate()` has no timeout (`74-79`). yt-dlp-owned postprocessor children are
not explicitly owned by this application. Analysis and repair have no cancel
API. Therefore current retry/continuedl is not a general pause/resume contract.

There is no durable application state: analysis, selected entries, progress and
results disappear at exit. No settings file/database migration is needed in
Phase 00. No production behavior was changed to produce this document.
