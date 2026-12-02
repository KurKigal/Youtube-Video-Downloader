# Phase 01 implementation report

Reviewed 2026-12-02. **PASS WITH LIMITATIONS.** The full Windows suite passed 235 cases. No P0 data loss or false successful output was reproduced after the Phase 01 changes. The [test report](PHASE_01_TEST_REPORT.md) records exact runs, corrected failures and platform limits.

## Starting point

Phase 01 starts from `79feeeaf20f00cddb1d63b0c70c559d7bb9745a3` on `feature/v3-development`. The Phase 00 commit is an ancestor of the branch. Both local and remote `main` and `checkpoint/pre-v3` were verified at `536e764c06f1493ae9fdc5678dc130338261dcca`. The initial tracked worktree was clean. The owner archive was present and its SHA-256 was `acf30fa617a9c9210b65315dec99af91a58ba56ce1aa6ccb2b90e47bd196fe52`.

The preimplementation review used the Phase 00 reports, source, debt register, acceptance criteria and characterization tests. The Windows 11 x64 CPython 3.12.10 environment matched the recorded app dependencies. Pip reported no broken requirements. The complete original suite passed all 54 cases. The selected FFmpeg and FFprobe were 9.0.1. The app still reported Deno unavailable.

## Implementation decisions

Stages B and C establish artifact identity, no-clobber publication and stream validation before lifecycle work depends on them. A download finishes only after the embedded engine identifies its current attempt's final artifact and the app validates and publishes it. Each playlist item has its own commit boundary. The UI retains operation ownership through Qt thread cleanup. The cancellation token makes authorization of each irreversible commit an explicit decision and keeps the GUI free of blocking waits. Repair uses a limited file-preservation transaction while retaining the existing dependency discovery layout.

The owner approved moving only the preservation and rollback subset of DEP-001 into Phase 01. Managed standalone yt-dlp, persistent queue/history, localization and UI redesign remain on the approved roadmap. The package version remains 2.0.2.

## File safety and output selection

Before Phase 01, compatible MP4 conversion removed an existing sibling or a fixed `.mp4.old` backup based on its name. The path resolver could also pick an older same-ID file or return a candidate it had already rejected as incomplete. The compatibility converter now borrows direct callers' input, writes a unique temporary file, validates it and uses no-clobber publication. Each download gets a private attempt directory and a final path reported at yt-dlp's `after_move` stage. Publication selects an unused name at the filesystem operation itself and cleanup checks recorded file identities. Failure and cancellation keep recoverable private artifacts. See [file ownership](../architecture/FILE_ARTIFACT_OWNERSHIP.md).

All completed audio and video requests use FFprobe. Media checks include genuine video dimensions, exclusion of cover pictures and still-image demuxers, requested audio properties and codecs, and the applicable compatibility profile. Native loopback tests exercise transfer, extraction to MP3, merge of separate audio/video streams and transfer-hook cancellation using the installed engine. These checks establish the required stream and container metadata. Full decode integrity is outside that contract.

Fresh retries use a new staging directory. A previous output or part file cannot qualify through basename, ID or modification time. A newer attempt can therefore transfer an existing video again. This is an intentional Phase 01 data-safety trade-off. Phase 02 can add explicit reuse of already validated artifacts and owned protocol checkpoints without weakening the publication boundary.

## Worker ownership and shutdown

Analysis, download and repair share one active operation registry in MainWindow. Every entry point checks the registry, including keyboard submission, retry and repair. The worker emits one typed terminal outcome, and the window retains the operation until Qt and its native thread have stopped. Progress, terminal results and cleanup are scoped to their operation and thread. A backend, setup or callback failure yields a terminal outcome and releases the UI after cleanup.

Closing during active work requests confirmation, sets cancelling state and returns to the event loop. Application-owned FFmpeg and FFprobe processes use timed polling followed by bounded termination and reaping when needed. The window closes after its worker returns and the thread stops. The embedded engine can remain inside an extraction, decoder, network request or internal postprocessor until the next checkpoint. Normal quit follows the guarded close route. Forced process exit is outside that route. Idle dependency health checks still run their bounded probes synchronously, tracked under ARCH-001. See [operation lifecycle](../architecture/OPERATION_LIFECYCLE.md).

## Repair boundary

The limited repair transaction verifies SHA-256 before safe extraction, checks staged executable identity and matching FFmpeg and FFprobe version banners, preserves original binaries and rolls back ordinary activation or post-activation health failure. The app defers conflicting work while the repair worker owns the operation. Finalization is the activation decision point, so cancellation before that decision preserves the previous set. After it, the worker completes validation and rollback as needed before settling. If recovery markers remain, discovery excludes the managed binaries, keeps any usable portable or system fallback and reports recovery pending. The fixed-path transaction can expose an interim set to external readers and has a crash window during abrupt process or power loss. Phase 03 retains versioned component generations, durable recovery, broader process ownership and update provenance. Checks of synthetic replacement health demonstrate the workflow. They do not certify an actual newly downloaded asset, its codecs or ABI.

## Completion evidence

| Area | Verification and limitation |
| --- | --- |
| File safety and output | Windows native collisions, no-replace rename, same-basename concurrency, symlink handling and sentinel preservation passed. Native media and loopback integration covered transfer, separate-stream merge, MP3 rename, in-place FFmpeg fixup and media validation. Linux filesystems and junction/network-storage combinations remain unverified. |
| Operation and shutdown | Real Qt event-loop tests verified exactly-one terminal results, stale callback rejection, repeated Enter, modal close, ordinary application quit and close during a native FFmpeg child. Direct Python/FFmpeg children were reaped and a separate child was preserved. The embedded engine and its own descendants remain cooperative. |
| Dependency repair | Synthetic and native Windows file-sharing tests verified staging, lock/permission failure and rollback. Retained recovery markers prevent a readiness claim. DEP-001 remains partially resolved while abrupt crash and external-reader handling await Phase 03. |
| Environment | Dependency metadata is healthy and the installed package snapshot matches Phase 00 exactly. Production version 2.0.2, requirements, build configuration and release permissions remain as at the start. WSL enumeration was denied. Linux, packaged execution, live YouTube, actual cookies and Deno/EJS readiness were outside the executed evidence. |
| Historical evidence | The tests began with 33 original cases and 21 Phase 00 cases. Fourteen unsafe observations were updated or moved, one already-correct case was carried forward and six Phase 02 observations were preserved. The [test migration](PHASE_01_TEST_MIGRATION.md) maps them to the corrected suite. Phase 00 report links point to its immutable original tests. |
| Scope and Git | Work is confined to `feature/v3-development`. Only that branch is eligible for push after validation. The protected baseline and checkpoint SHA and owner archive hash are verified before and after publication. GitHub Actions had zero workflows and runs at the pre-push check. The final handoff contains the resulting commit SHA and verified remote refs. |

The [debt register](../audits/TECHNICAL_DEBT_REGISTER.md#phase-01-disposition) gives the resolution of each scoped item, test evidence and remaining risks. Production changes span `core/{errors,models,operation,results}`, `services/{analyzer,artifacts,compatibility,dependencies,dependency_repair,downloader,media_probe,processes,thumbnail}` and `ui/{main_window,workers}`. This phase adds no package or release artifact.

## Phase 02 handoff

After the owner reviews Phase 01, preserve the `after_move` artifact boundary, validated output contract, per-item finalization, cancelled and partial outcomes, and UI operation guard while improving the embedded engine. The proposed order follows the dependencies between the open engine findings.

| Order and issue | Modules and required regression evidence |
| --- | --- |
| 1. ENG-003 and ENG-008, shared options and URL policy | `analyzer`, `downloader`, `core.models` and the UI boundary. Capture matching analysis and download options for explicit auth choices, malformed URLs and supported URL forms. Verify redaction with synthetic values. |
| 2. ENG-004 and ENG-005, playlist capabilities and format policy | `analyzer`, `core.formats` and request models. Cover unavailable first items, bounded representative sampling, differing heights, FPS, codecs and HDR, and exact selection or explained fallback without invented combinations. |
| 3. ENG-006, separate progress stages | `downloader`, workers and MainWindow. Replay transfer, postprocessor and validation events. Test unknown totals and cancellation with completion tied to publication. |
| 4. ENG-007 and ENG-009, retry, resume and capacity | `downloader`, `artifacts`, results and retry handling. Exclude committed children, validate resumable checkpoints, test no-space and multi-stage headroom with safe synthetic fixtures. Preserve completed artifacts and unowned bytes. |

ENG-010 remains planned for Phase 06. DEP-001's remaining transaction work and DEP-003's standalone adapter remain in Phase 03.
