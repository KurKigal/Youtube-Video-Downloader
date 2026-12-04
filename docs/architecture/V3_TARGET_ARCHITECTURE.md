# V3 target architecture and incremental migration

Status: proposal for owner review; no directories, database or engine migration
are implemented in Phase 00. Baseline is V2.0.2 at
`536e764c06f1493ae9fdc5678dc130338261dcca`.

Retain Python and PySide6, local execution, existing media profiles and supported
formats. The intended independently managed engine is specified in
[ADR-001](decisions/ADR-001-DOWNLOAD-ENGINE.md). The original owner roadmap remains
the controlling phase sequence; extraction work must follow the safety fixes,
not delay them.

## Boundaries and dependency direction

```mermaid
flowchart TD
    View[PySide6 pages / dialogs / components] --> Control[application controller / Qt workers]
    Control --> Tasks[QueueManager: task state and scheduling]
    Control --> Direct[engine facade before persistent queue exists]
    Tasks --> Engine[EnginePort: analyze / download / cancel / health]
    Direct --> Engine
    Engine --> Embedded[existing Python module adapter during migration]
    Engine --> Managed[managed standalone process adapter in Phase 03]
    Managed --> Runner[per-job process runner / structured events]
    Runner --> Runtime[yt-dlp executable + EJS, external Deno / FFmpeg / FFprobe]
    Engine --> Media[media probe / safe converter / format resolver]
    Control --> Components[DependencyManager + EngineManager]
    Components --> Update[UpdateService: validated versioned transactions]
    Tasks --> Repos[task / history repositories]
    Repos --> DB[SQLite single-writer boundary from Phase 04]
    Control --> Settings[SettingsStore in Phase 08]
    Models[core dataclasses / enums / errors] -.-> View
    Models -.-> Engine
    Models -.-> Tasks
    Models -.-> Repos
```

`core` depends only on standard-library value types. `engine` imports core and
injected process/file/runtime interfaces, never Qt. `services` orchestrate engine
and repository calls, never widget access. `storage` maps core values to SQLite
and does not import UI. `ui/workers` adapt events to Qt signals; views render
state and send commands. A small controller can initially live beside the
existing main window; a general dependency-injection framework is unnecessary.

| Area | Responsibility | Existing seam and migration constraint |
| --- | --- | --- |
| `core/models`, enums, errors, utils | Immutable requests, task IDs, format capabilities, progress phases, typed failures; stable serialization values | Start from `core/models.py`, `results.py`, `errors.py`, `filenames.py`. Do not create a separate package for every small class. |
| `engine/analyzer.py` | Metadata and per-entry capability discovery using shared engine configuration | Extract `services/analyzer.py`; retain playlist UI until parity. |
| `engine/downloader.py` | One item execution; output manifest and terminal result | Extract `services/downloader.py` only after DATA/STAB regression coverage. |
| `engine/format_resolver.py` | Explicit height/FPS/HDR/codec policy and fallback explanations | Evolve `core/formats.py` in Phase 02 with captured upstream metadata fixtures. |
| `engine/media_probe.py`, `converter.py` | Required-stream validation, owned staging/output commit and subprocess cancellation | Reuse probe/compatibility implementation after Phase 01 safety corrections. |
| `engine/engine_manager.py` | Active engine version, adapter health, activation and rollback coordination | Phase 03; preserve embedded adapter until managed-executable parity. |
| `services/dependency_manager.py`, update service | Discover/validate external components; consented transactional installs | Split discovery and installation policy from existing dependency services in Phase 03. |
| `services/queue_manager.py` | Legal state changes, scheduling, concurrency limits, shutdown coordination | Phase 04 only; avoid a competing scheduler in the view. |
| `storage` | Tasks, attempts, artifacts, history and schema migrations | Add SQLite in Phase 04; Phase 05 adds history-facing queries. |
| `ui` | View state, presentation, user decisions and Qt worker adapters | Phase 07 mounts each page once in `DesktopShell`. `MainWindow` coordinates request state and workers. `themes.py` holds the palette tokens and shared QSS. |
| `services/settings.py` / notifications | Local settings and OS messages | Phase 08 uses typed `QSettings` and a desktop translation catalog. OS notifications belong to Phase 09. |

The proposed `core/models/` and `errors/` directories are logical groupings, not
mandatory packages while files remain small. Phase 08 keeps English and Turkish
desktop translations in the UI layer. Stored task keys remain language-independent.
Future modules are not placeholders to create now.

## Public interfaces

These are contract sketches, not committed production classes:

```python
EnginePort.analyze(config: EngineConfig, url: str, cancel: CancelToken) -> AnalysisResult
EnginePort.download(request: DownloadRequest, context: AttemptContext,
                    emit: Callable[[TaskEvent], None], cancel: CancelToken) -> EngineResult
EnginePort.health() -> EngineHealth
TaskController.submit(requests: list[DownloadRequest]) -> list[TaskId]
TaskController.cancel(task_id: TaskId) -> None
TaskController.shutdown(deadline_seconds: float) -> ShutdownResult
ArtifactStore.commit(staged: Path, reservation: OutputReservation) -> Artifact
ComponentManager.plan(requested: set[Component]) -> ComponentPlan
ComponentManager.apply(plan: ComponentPlan, consent: InstallConsent) -> UpdateResult
```

`EngineConfig` must be shared by analyze and download: engine version,
authentication intent, JS-runtime path, timeout/retry policy and plugin/config
policy. Authentication holds a browser name/profile reference only when the user
explicitly chooses it. Never serialize cookie values or include them in events.
An attempt captures immutable settings; changing UI options cannot mutate work
already running.

`TaskEvent` carries task ID, attempt ID, sequence, phase, optional byte counters,
optional fraction, and redacted message. `EngineResult` distinguishes completed,
failed and cancelled and includes verified artifact records. Unknown total size
uses indeterminate progress; processing is a separate phase, not transfer 100%
advertised as task completion. Structured errors preserve a stable code,
retryability and safe display message; raw diagnostic details stay local and are
redacted before optional export.

## State, event and process ownership

Before Phase 04, an application controller owns active operations and a monotonic
operation ID. It rejects overlapping analysis and stale callbacks. After Phase
04, QueueManager becomes the sole task-state authority. Widgets never decide a
task is complete from a progress percentage. See
[the state-machine contract](DOWNLOAD_TASK_STATE_MACHINE.md).

One per-attempt runner owns the entire child-process lifetime, stdout/stderr
draining, cancellation token and terminal result. Qt workers own no widget
state; they emit immutable snapshots. Cancellation must reach metadata,
transfer, probe and custom conversion phases. The adapter must wait for exit
and escalate after a bounded grace period; Windows job-object/process-group
and Linux process-group behavior require separate verification. Do not assume
`terminate()` kills descendants. Do not call QThread.terminate as normal cleanup.

Shutdown order is: stop accepting commands; mark active tasks interrupting in
memory; request cancellation; drain bounded terminal events; persist final or
interrupted state when storage exists; stop workers; wait for owned processes;
then close the window. If work cannot finish within the deadline, retain a clear
user decision and preserve staged data. A phase-01 implementation can establish
this contract without implementing Phase-04 persistence.

UI slots run on the GUI thread. Blocking dependency probes and filesystem-heavy
operations run outside it. Services must not show QMessageBox, process Qt events
or call widgets. Runtime refresh must not replace another attempt's converter
instance or lose its active-process handle.

Phase 07 shares the operation registry across all pages. Navigation changes the
visible widget and optionally requests a lazy history read when the registry is
idle. Read-only component health probes use the registry, while installation,
repair and rollback also honor the existing execution lease. The engine is
resolved again during download execution. Presentation reads the latest
component status snapshot for early repair guidance.

## Filesystem and component transactions

An attempt owns a unique staging directory and explicit output manifest. Reserve
new final names with collision protection; do not unlink a discovered neighbor
or a fixed `.old` file. Validate required video/audio streams and nonempty media
before committing. A final path must refer to this attempt's artifact; recovery
from an existing file is an explicit verified reuse decision. Symlinks/junctions
and resolved-root containment need a documented policy, including Windows tests.
Cross-volume moves require a copy/flush/verify strategy rather than assuming
rename atomicity.

Component updates use versioned directories on the same filesystem: resolve an
approved immutable version and platform asset; download into private staging;
verify expected integrity and provenance; inspect archive members and expansion
limits; validate all executables and compatibility as a set; atomically activate
a manifest/pointer; retain a known-good version; rollback on failed health check.
Use one updater lock across processes. Refuse activation while an old binary is
in use if the platform cannot safely retain it. An interrupted `.new` file must
never become the active executable by discovery. Linux system-managed components
remain an explicit supported option; do not silently replace package-manager
files. Security tradeoffs are in the ADR and security audit.

## Persistence and compatibility

SQLite stores local tasks, attempts, child relationships, artifact records and
history. Phase 08 keeps preferences in the separate local `settings.ini`.
The versioned desktop group validates defaults and geometry and preserves
other groups. Reset removes preference keys only. Request defaults apply to
new requests, with active and retry snapshots owned by their existing lifecycle.
No credentials/raw upstream metadata blobs are needed. `DependencyService`'s
existing `%LOCALAPPDATA%` / XDG-data convention is the initial discovery input.
Keep V2 repaired components readable during migration, but do not migrate/delete
them silently. Existing downloaded files remain user owned.

Queue writes, legal state transitions and attempt allocation form short database
transactions. Use one writer connection on its owning thread, separate read
connections, foreign keys, bounded busy timeout and tested WAL where appropriate.
Never share a connection casually across worker threads. A schema-version table
and transactional migrations require backups and forward/recovery tests. Store
portable enum values and normalized timestamps, not Python pickles. Details and
crash recovery rules are in the state-machine document.

## Incremental sequence and acceptance

1. **Phase 01:** correct DATA-001/DATA-002, stream validation, setup boundaries,
   operation guards and shutdown; keep existing module entry points and PySide6.
   Test native process lifecycle and synthetic collision failures before wider
   extraction.
2. **Phase 02:** unify analysis/download configuration and resolver semantics;
   introduce narrow engine-facing values and events around the existing module
   implementation. Capture representative playlists/codecs and auth-option
   parity with mocks; live public-media checks are separate.
3. **Phase 03:** introduce managed engine adapter and transactional components.
   Require same public behavior, frozen and source builds, cancellation and
   offline rollback tests. Keep a tested embedded fallback during rollout.
4. **Phases 04/05:** add persistent task ownership, SQLite queue, then history.
   Recover interrupted attempts without declaring completion or blindly
   resuming unsupported protocols.
5. **Phases 06-09:** add owner-scoped media options, pages, themes/localization
   and optional desktop integration, reusing established services.
6. **Phases 10/11:** validate native platforms, privacy, licensing and packaged
   artifacts before a separately authorized release.

At each extraction, keep a compatibility adapter until callers and tests move;
avoid simultaneous engine, UI and persistence rewrites. Rollback means reverting
the small phase commit and selecting the known-good engine/component version,
not resetting branches or deleting user data. Database rollback must preserve
newer data rather than pretending a destructive schema downgrade is safe.
