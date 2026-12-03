# V3 development roadmap

Production baseline `536e764c06f1493ae9fdc5678dc130338261dcca`. The owner approved Phase 01 and moved the minimum DEP-001 preservation work into its scope. The [Phase 01 report](../reports/PHASE_01_IMPLEMENTATION_REPORT.md), [acceptance criteria](PHASE_ACCEPTANCE_CRITERIA.md) and [debt register](../audits/TECHNICAL_DEBT_REGISTER.md) track the evidence and open work.

Global constraints: retain PySide6, current source and functionality; local-first/free/ad-free/account-free; no mandatory server, telemetry, analytics, payment system or access-control bypass. Separate incremental commits and reviewable tests; never reset the immutable checkpoint. Each phase is completed only after its deliverables, required tests, documented platform limitations and owner review. Restore a previous implementation by a reviewed revert on development, preserving user data; database/component rollback has additional rules below.

## Phase 00 — Baseline & Full Audit

- Objective/scope: verified Git baseline, full recursive inventory, environment/tests, candidate defect/security/license/build review, current/target diagrams, engine ADR, design and roadmap.
- Exclusions: runtime fixes, upgrades, UI rewrite, engine migration, DB/queue, release or Phase 01 implementation.
- Prerequisite/modules: existing main/tag/source plus owner request; all repository modules.
- Deliverables: documents linked by the implementation report, offline diagnostics, characterization cases, checkpoint and feature branches, scoped audit commit.
- Risks/rollback: tests may be mistaken for safety acceptance; label observed behavior. Revert only audit files; leave checkpoint and owner archive intact.
- Completion gate: all request items evidenced or explicit limitations; owner approval required before 01.

## Phase 01 — Critical Stability & Data Safety

- Objective/scope: collision-safe owned outputs, authoritative completed-file discovery, stream validation, worker terminal signals, cancellation, safe shutdown, exception boundaries and regressions. The owner advanced minimum DEP-001 staging, binary preservation, validation and ordinary rollback into this phase.
- Exclusions: engine replacement, persistence, quality redesign, UI redesign and automatic updates.
- Dependencies/modules: approved 00, compatibility/media_probe/downloader/results, workers, main_window and dependency_repair.
- Deliverables: safe file lifecycle, worker contracts and repair rollback with regressions for DATA-001/002, ENG-001/002, STAB-001/002/003/004 and the limited DEP-001 subset.
- Risks/rollback: mistaken source ownership, same-path replacement and Qt teardown deadlock; test failures before/after promotion. Revert code changes with existing downloads untouched and no automatic cleanup of unknown artifacts.
- Gate: owner sentinels survive, accepted operations settle exactly once and cancellation reaps direct app-owned children. Deferred close keeps the GUI responsive while embedded work returns to a checkpoint. Failed repair preserves or restores the prior files and reports any incomplete rollback. See the acceptance matrix.

## Phase 02 — Download Engine V2

- Scope covers ENG-003 through ENG-009 in the embedded engine. Shared authentication and runtime configuration, URL validation, playlist sampling, format intent, staged progress, selective retry, owned HTTP recovery and capacity estimates build on the Phase 01 ownership and operation contracts.
- The delivered controls show sampled playlist capabilities, explicit format fallback and separate failed-item and cancelled-item retries. Requests retain the original configuration, with the original authentication choice required at retry. See the [engine policy](../architecture/DOWNLOAD_ENGINE_POLICY.md).
- Phase 03 owns independent engine management. Phase 04 owns persistent queue and task state. Phase 06 owns advanced media options. Phase 07 owns the UI redesign.
- The selected gate covers option consistency, stable playlist rows, format and output validation, transfer and processing progress, Qt retry guards, controlled HTTP resume and restart, and storage-failure preservation. Platform and runtime limitations remain part of the phase disposition. See the [implementation report](../reports/PHASE_02_IMPLEMENTATION_REPORT.md) and [test report](../reports/PHASE_02_TEST_REPORT.md).
- A reviewed revert should preserve user outputs and leave unknown artifacts outside application cleanup. Session checkpoints use the owning attempt's lifecycle.

## Phase 03 — Dependency & Engine Management

- Objective/scope: ADR-guided independently maintainable yt-dlp; version compatibility, secure user-authorized updates, health checks, integrity, immutable version directories, atomic manifest activation, rollback and Windows/Linux strategy.
- Exclusions: UI redesign, automatic account/network services and production distribution publication.
- Dependencies/modules: 01 ownership and 02 engine/config boundary; dependencies/repair, new engine_manager/update_service and engine adapter.
- Phase 03 delivers opt-in standalone analysis and direct transfer, an explicit embedded parity boundary, independently managed Windows components, atomic generation activation and offline rollback. See the [implementation report](../reports/PHASE_03_IMPLEMENTATION_REPORT.md).
- Recovery selects a validated prior manifest after simulated corruption or interruption. Power-loss resilience, Linux and packaging are separate verification limits.
- Risks/rollback: executing untrusted bytes, mismatched EJS/runtime, mixed FFmpeg pair and executable locks. Retain previous complete version; atomic pointer rollback; never replace running binaries in place.
- Gate: bad hash/version/probe/interruption never activates an invalid install; parallel updates serialize; both platforms have evidence or explicit non-support.

## Phase 04 — Persistent Download Manager

- Objective/scope: SQLite queue/task state machine, multiple URLs, scheduling, bounded concurrency, cancellation, capability-dependent pause/resume and interrupted recovery.
- Exclusions: full history UI/search, cloud queue, arbitrary concurrent conversion and advanced media options.
- Dependencies/modules: 03 stable engine contract plus 01 lifecycle; proposed queue_manager/storage repositories and UI workers.
- Deliverables: durable parent/child tasks, transaction boundaries and crash recovery using [state machine](../architecture/DOWNLOAD_TASK_STATE_MACHINE.md).
- Risks/rollback: duplicate work after crashes, DB locking and migrations. Backup before schema migration, transactional migration ledger, preserve outputs; older app must refuse incompatible schema rather than corrupt it.
- Gate: deterministic legal transitions, bounded processes, no completed-child restart after recovery; interrupted processing restarts safely rather than claiming byte resume.

## Phase 05 — History & Local Storage

- Objective/scope: durable local history, search/filter, file availability, explicit open file/folder and history deletion, schema migrations.
- Exclusions: cloud synchronization, media-file deletion implied by history removal and redesign of all pages.
- Dependencies/modules: 04 database/repositories; history_service, storage, future history page.
- Deliverables: searchable outcomes linked to tasks and explicit retained/deleted metadata policy.
- Risks/rollback: stale paths, accidental deletion, old schema reads; transactionally migrate with backup, disable feature if incompatible, preserve actual media.
- Gate: missing/moved files handled safely; removing history cannot silently erase outputs; search results and migration rollback tested.

## Phase 06 — Advanced Media Features

- Objective/scope: audio quality, subtitles/download/embed, thumbnails/metadata, size estimates, filename templates, speed limits and playlist filtering.
- Exclusions: DRM bypass, new engine lifecycle, global UI redesign and exact size guarantee when upstream lacks totals.
- Dependencies/modules: 02 format/typed errors and 04 task persistence; formats/models/downloader/media_probe, future converter/settings interfaces.
- Deliverables: capability-checked media option schemas and per-feature fixtures with safe paths.
- Risks/rollback: destructive template collisions, failed embedding, bitrate misconceptions and estimates used as guarantees. Defaults backward compatible; persist option schema version and revert individual optional features.
- Gate: supported options round-trip, no traversal/overwrite, unsupported combination explains error, estimates label uncertainty.

## Phase 07 — Complete UI Redesign

- Objective/scope: Modern Utilitarian PySide6 pages/sidebar, New Download/Downloads/History/Engine & Components/Settings, accessible focus and HiDPI.
- Exclusions: framework migration, decorative dashboard, new business engine and localization implementation (08).
- Dependencies/modules: 04/05/06 stable view models; main_window, workers and [design system](../design/V3_DESIGN_SYSTEM.md).
- Deliverables: modular pages/components/dialogs/themes with existing workflows preserved, approved visual baselines.
- Risks/rollback: signal reconnection, lost selection/focus, scaling regressions. Move one page at a time; revert UI layer without state/storage downgrade.
- Gate: keyboard flow, contrast, long-text/scaling and parity tests on Windows/Linux; business operations remain outside widget code.

## Phase 08 — Settings & Localization

- Objective/scope: English/Turkish, Light/Dark/System, persistent default output/media preferences and geometry.
- Exclusions: online translation, telemetry and silent migration of media files.
- Dependencies/modules: 07 UI boundaries and 04 storage policy; proposed settings_service, translations and themes.
- Deliverables: versioned settings, Qt translation workflow, OS-theme behavior and recoverable defaults.
- Risks/rollback: bad settings prevent launch, translated labels used as identifiers. Use stable enum keys, validate/backup settings, fall back locally without discarding valid data.
- Gate: complete messages in both languages, no layout truncation, valid defaults across schema upgrade and invalid/corrupt files.

## Phase 09 — Desktop Integration & Quality of Life

- Objective/scope: optional clipboard detection, URL drag/drop, shortcuts, optional tray, desktop notifications, privacy-preserving local diagnostics/logging.
- Exclusions: clipboard surveillance by default, telemetry upload, mandatory tray service or background auto-download.
- Dependencies/modules: 07/08 UI/settings and 01 shutdown; proposed notification_service and desktop adapters.
- Deliverables: explicit opt-in integrations, bounded/redacted rotating logs and clear exit/tray semantics.
- Risks/rollback: private clipboard capture, forgotten background tasks and platform notification failure. Disable independent integrations via settings; preserve task lifecycle and normal exit.
- Gate: disabled integrations perform no monitoring; no cookie/token leakage, no unsolicited upload; close/quit distinction verified.

## Phase 10 — Full QA & Security Audit

- Objective/scope: comprehensive unit/integration/UI/regression, Windows/Linux, crash/resource/performance and security/data-safety review.
- Exclusions: production release and delaying earlier critical regression tests until this phase.
- Dependencies/modules: 01–09; whole app and packaging candidates.
- Deliverables: supported-platform matrix, reproducible test artifacts, fault injection, threat/third-party review and unresolved-risk disposition.
- Risks/rollback: false confidence from mocks or missing platform coverage. Keep native gates independent; security fix rollback must not restore unmitigated data-loss behavior without explicit containment.
- Gate: confirmed criticals resolved; measured cancellation/shutdown/DB recovery and bounded resources; no release-blocking license/security issue unresolved.

## Phase 11 — Build, Release & Distribution

- Objective/scope: reproducible PyInstaller Windows/Linux distributions, CI/CD, application update checks, integrity manifests, license compliance, docs and V3.0.0 readiness.
- Exclusions: release without explicit owner authorization, forced tags or main overwrite.
- Dependencies/modules: approved 10; spec/build script, future workflows, resources and update_service.
- Deliverables: provenance/SBOM/notices, platform artifacts, checksums/signature policy, upgrade and uninstall documentation, reviewed release candidate.
- Risks/rollback: artifact substitution, Qt licensing gaps, AV heuristic false positives and updater downgrade. Promote exact verified digest, keep prior signed distribution; no destructive data downgrade.
- Gate: reproducible clean builds or documented nondeterminism, native packaged smoke, license obligations fulfilled and owner publication approval.

## Separate audit recommendations

1. The owner approved the limited DEP-001 file-preservation adjustment above. Phase 03 retains component generation management and recovery from abrupt process or power loss.
2. Resolve BUILD-001 artifact licensing and establish minimal non-release CI before distributing any interim build; Phase 11 remains final distribution work. Early CI changes require separate review and were not added here.
3. Add tests with every implementation phase. Phase 10 expands evidence; it does not postpone data-safety tests.
