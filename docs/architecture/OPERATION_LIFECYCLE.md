# Phase 01 operation, worker and cancellation lifecycle

Implemented on `feature/v3-development`; validation recorded 2026-12-02. This is
a small in-memory ownership contract around the existing PySide6 application,
not a persistent queue, new engine or V3 scheduler. The historical V2 snapshot
remains in [CURRENT_ARCHITECTURE.md](CURRENT_ARCHITECTURE.md). File safety and
publication are specified in [FILE_ARTIFACT_OWNERSHIP.md](FILE_ARTIFACT_OWNERSHIP.md).

## One authoritative operation owner

`ui/main_window.py::ActiveOperation` holds a UUID, operation kind, cancellation
token, QThread, worker and optional semantic terminal outcome. MainWindow has
one `_active_operation`; the previous independent analysis/download/repair
thread aliases are removed. The record is allocated before worker construction
so construction/connect/start exceptions can also settle the accepted command.
URL/selection validation can reject a command before acceptance.

`ui/workers.py::OperationOutcome` identifies the operation and one of Completed,
Failed or Cancelled, with its existing analysis/batch/repair payload and optional
exception. `_OperationWorker` guards run dispatch and terminal publication so
an accidental second run cannot execute work or emit another terminal event.
All three workers catch ordinary operational exceptions. DownloadWorker also
classifies an unexpected per-item backend exception and preserves other item
results. Widget methods are never called by workers.

```mermaid
flowchart TD
    Command[Analyze / Download / Retry / Repair] --> Admission{Idle and no close prompt?}
    Admission -->|no| Reject[Reject conflicting command]
    Admission -->|yes| Owner[MainWindow ActiveOperation: ID + token]
    Owner --> Thread[Parented QThread]
    Thread -->|started: direct connection in native thread| Worker[QObject worker]
    Worker --> Service[Existing synchronous service, shared token]
    Worker -->|progress ID: queued| Progress[GUI slot rejects obsolete or cancelled progress]
    Worker -->|one typed terminal: queued| Result[GUI stores terminal but keeps owner]
    Worker -->|terminal: direct thread-safe quit| Thread
    Thread -->|finished| DeleteWorker[worker.deleteLater]
    Thread -->|finished: queued| Poll[GUI checks thread.wait zero]
    Poll -->|not yet stopped| Timer[QTimer retries without blocking]
    Timer --> Poll
    Poll -->|native completion confirmed| Release[Clear registry, deleteLater thread]
    Release --> Settled[operation_settled signal]
    Settled --> Latest{No newer accepted operation?}
    Latest -->|yes| Display[Present result / allow next command]
    Latest -->|no| Ignore[Suppress older presentation]
```

Semantic completion and native resource cleanup are deliberately distinct.
`_operation_terminal` does not enable another operation. `_finish_stopped_operation`
waits asynchronously until `thread.wait(0)` succeeds before releasing the record
or closing the window. This also covers native cleanup after QThread.finished.
Only the identity-matching sender can trigger cleanup. Progress and terminal
callbacks include operation identity, so obsolete signals cannot mutate newer
work. A synchronous `operation_settled` subscriber may submit new work; the
older result is then prevented from rendering over that new operation.

The started-to-run connection is explicitly DirectConnection because `started`
is emitted from the new native thread. A regression caught a Python subclass
slot override being delivered on the GUI thread with automatic connection; the
explicit connection and execution-thread assertion protect this seam. UI
progress/result/thread-finished connections are explicitly queued. Terminal to
QThread.quit is direct because quit is thread-safe, avoiding reliance on GUI
delivery to let a finished worker exit.

These details agree with [Qt's QThread lifecycle documentation](https://doc.qt.io/qt-6/qthread.html)
(consulted 2026-12-02). The actual tests use installed PySide6 6.11.2 on Windows;
consulting current upstream documentation does not substitute for those tests.

## Conflict and retry policy

Phase 04 runs queue commands and execution in the same Qt operation registry. The desktop also shares a nonblocking OS execution lock across running queue tasks, startup reconciliation, immediate engine operations and component actions. An active queue stops after current cancellation and preserves committed children. Database control operations run on workers. See the [task state machine](DOWNLOAD_TASK_STATE_MACHINE.md).

| Current owner | New analysis | New download | New repair | Retry timer | Cancel | Close |
| --- | --- | --- | --- | --- | --- | --- |
| Idle | Accept validated command | Accept nonempty analyzed selection | Accept supported request | Accept only if originating completion is still current | No-op | Close normally |
| Analysis | Reject | Reject | Reject | Reject | Request shared-token cancellation | Confirm, cancel and defer |
| Download / processing | Reject | Reject | Reject | Reject | Request shared-token cancellation | Confirm, cancel and defer |
| Repair | Reject | Reject | Reject | Reject | Request shared-token cancellation before activation boundary | Confirm, cancel and defer |
| Cancelling / semantic result awaiting thread exit | Reject | Reject | Reject | Reject | Idempotent / no-op after terminal | Continue waiting asynchronously |
| Close confirmation / closing | Reject | Reject | Reject | Reject | Existing cancellation remains in force | Repeated close does not repeat the prompt |

Every operation entry point checks `_can_start_operation`; disabled buttons are
additional feedback, not the concurrency guarantee. Controls derive from the
record, including URL input, options and playlist selection. Starting analysis
invalidates the previous analysis so failed/new analysis cannot enable a stale
download. The startup repair offer checks admission before running health probes.

`_schedule_retry` captures the originating completed outcome and rechecks it when
the timer fires. A newer operation invalidates the timer even if that newer work
has already finished. Phase 02 adds separate failed-item and cancelled-item
actions. Each request also checks the current batch revision and browser
selection. The original positions, request snapshots and committed results stay
with the batch. Each retry takes a new operation ID and older callbacks are
rejected by the same registry. See [DOWNLOAD_ENGINE_POLICY.md](DOWNLOAD_ENGINE_POLICY.md).

The existing idle startup and pre-download dependency version checks still run
synchronously with bounded individual subprocess timeouts. They are not invoked
by active-work close/cancel. Removing all GUI-thread health checks is ARCH-001
work beyond this limited lifecycle change; no claim of universally stall-free
startup is made.

## Cancellation and finalization

`core/operation.py::CancellationToken` is per accepted operation. `cancel()` is
idempotent; `check()` raises the shared OperationCancelled type. `finalize()`
checks under a short decision lock, then permits that one commit without holding
the lock during I/O. Cancellation before entry prevents that finalization.
Cancellation after entry cannot retroactively undo a successful authorized
commit; it stops later work. The token is reusable across playlist children,
not globally sealed by the first completed item.

| Operation | Cancellation checks | Completion boundary |
| --- | --- | --- |
| Analysis | Before discovery, before/after embedded extraction and playlist detail; before/after thumbnail request | Worker authorizes the complete metadata/thumbnail snapshot in `token.finalize()` |
| Download item | Backend setup, hooks, owned subprocesses and before publication | Validated, operation-owned artifact safely published; `output_validated=True` |
| Download batch | Before each child; callbacks; explicit cancelled results for all unstarted children | Each child retains its own committed outcome; batch summary reflects the complete requested set |
| Component repair | Download/extraction/staging/health checks and before activation | Repair transaction authorizes activation, validates active set and settles with rollback/recovery rules below |

A committed final item is not reclassified merely because cancellation arrives
after its final hook/commit. Earlier completed playlist children remain completed
when later children are cancelled. Mixed success/cancellation is Partial rather
than all Completed or all Cancelled. Empty results are Failed and cannot display
a success dialog. `summarize_results` is pure: the validation flag records what
the backend established at finalization. Subsequent external deletion of a user
output is not silently treated as an application-owned cleanup operation.

Analysis checks around embedded yt-dlp calls are cooperative boundaries, not an
instant interrupt mechanism. The application keeps a truthful Cancelling state
and retains the window if extraction/postprocessing has not returned. Thumbnail
requests have existing request timeouts and explicit response close; they are
not asynchronously aborted mid-read. The existing full-buffer 8MiB check remains
SEC-004/Phase 02 work. Authentication/format/playlist policy is otherwise unchanged.

Direct FFmpeg, FFprobe and component-health children owned by the application use
`services/processes.py::run_owned`: bounded polling, cancellation, terminate,
bounded wait, kill fallback and reaping of that exact process object. No process
is selected by executable name. This does not establish ownership of arbitrary
descendants or yt-dlp's internal subprocesses. The embedded integration remains
in place; broader native process-tree control belongs to later engine work.

## Window and application shutdown

```mermaid
flowchart TD
    Quit[Window close / normal QApplication.quit] --> Active{Owned operation?}
    Active -->|no| Close[Accept close / normal quit]
    Active -->|yes| Prompt{Confirm cancel and close}
    Prompt -->|decline| Keep[Keep window and operation]
    Prompt -->|confirm| Closing[Set closing; reject all new work]
    Closing --> Cancel[Request token cancellation]
    Cancel --> Ignore[Ignore current close / consume Quit event]
    Ignore --> Wait[GUI remains responsive while worker finishes]
    Wait --> Terminal[Receive semantic result]
    Terminal --> Native[Confirm native thread exit with wait zero]
    Native --> Release[Release owner and Qt resources]
    Release --> FinalClose[Schedule normal close; no result dialogs or retries]
```

`closeEvent` ignores an active close before showing confirmation. A close-prompt
flag also guards nested event-loop activity: if work finishes while the modal
question is open, result presentation is deferred and ownership is rechecked
after the answer. Declining then shows the completed result; confirming closes
only after cleanup. Repeated close requests do not stack confirmation dialogs.

An application event filter consumes QEvent.Quit while work or its close prompt
is owned and routes it through the same closeEvent path. This was tested with
actual QApplication.exec/quit in an isolated local child process. A direct
QCoreApplication.exit or forced OS/process termination can bypass normal quit
handling; it is not claimed to be deferred. Qt documents that distinction in
[QCoreApplication.quit](https://doc.qt.io/qt-6/qcoreapplication.html#quit).

There is no GUI-thread indefinite wait/join, no normal QThread.terminate, no
termination by process name and no blanket kill of Python/FFmpeg/Deno. If an
embedded operation cannot yet return, the safe behavior is to remain open and
explain that cleanup is pending, rather than destroying its running QThread.

## Minimum dependency repair transaction

Phase 03 routes the component UI through an atomic generation store. Workers still own the operation through cleanup and activation still uses the cancellation decision boundary. The standalone runner assigns the suspended Windows child to a Job Object before execution and stops owned descendants on cancellation or exit. Embedded runs retain cooperative checkpoints. See the [Phase 03 report](../reports/PHASE_03_IMPLEMENTATION_REPORT.md).

This Phase 01 subset preserves binaries without introducing the Phase 03 engine
manager, new executable versions or a new auto-update channel.

```mermaid
flowchart TD
    Consent[Explicit repair request and idle operation guard] --> Lock[Exclusive .repair.lock; refuse pending recovery]
    Lock --> Stage[Owned same-filesystem .repair staging directory]
    Stage --> Verify[Preserved SHA-256; bounded safe ZIP extraction; unique required members]
    Verify --> Health[Staged executable identity and matching FFmpeg / FFprobe health]
    Health --> Backup[Preserve old identities / digests / backups and transaction journal]
    Backup --> Recheck[Recheck target and old snapshots]
    Recheck --> Finalize{Token finalization authorized?}
    Finalize -->|cancelled| Preserve[Keep active binaries; owned staging cleanup]
    Finalize -->|yes| Activate[Replace existing fixed paths; no-clobber link absent destinations]
    Activate --> Probe[Bounded active-set health with fresh token]
    Probe -->|success| Commit[Commit journal and owned cleanup]
    Activate -->|ordinary failure| Rollback[Reverse activated entries only if identity still matches]
    Probe -->|failure| Rollback
    Rollback -->|complete| Failure[Report failed repair with prior binaries preserved]
    Rollback -->|incomplete| Recovery[Retain backups / journal / lock; report manual recovery]
    Commit --> Pending{Recovery marker still present?}
    Pending -->|yes| Unready[Report unready failure; discovery excludes managed set]
    Pending -->|no| Ready[Return successful verified repair]
```

Individual replacements are not multi-file crash atomic. Discovery excludes
repaired components while a lock/pending transaction exists, including managed
paths encountered through PATH, and can use an unaffected portable/system
fallback. Ordinary exception rollback is tested; interrupted transactions retain
recovery evidence and are not automatically repaired. Noncooperating external
readers and crash/power-loss atomic activation remain Phase 03 limitations.
Late cancellation after an authorized successful commit does not rewrite it as
cancelled; failed cleanup that leaves discovery-blocking markers is explicitly
unready rather than a silently successful install. Recovery instructions and
successful warning details are shown locally with bounded redaction.

## Evidence and limits

`tests/phase01/test_operation_lifecycle.py` and
`test_analysis_cancellation.py` exercise exactly-one terminal events, pre-start
cancellation, real QThreads/queued GUI delivery, repeated Enter, every conflicting
operation kind, stale callbacks/cleanup, early terminal versus late thread return,
settled-subscriber reentry, obsolete retry timers, modal confirmation races,
repeated close/cancel, partial/empty outcome UX and normal application quit.

A native Windows composition test runs existing FFmpeg against a tiny local
lavfi source with null output, closes its real Qt window, verifies the owned
direct child was reaped, and verifies an unrelated synthetic Python child is
still running. No installed binary is replaced and no media is downloaded.
The current targeted lifecycle/analysis run has 39 passing cases; exact commands,
initial failures, later integration counts and race-repeat evidence belong in
[PHASE_01_TEST_REPORT.md](../reports/PHASE_01_TEST_REPORT.md).

Verified Qt tests are Windows offscreen event-loop/native-thread tests, not
native GUI accessibility/display-scaling tests. Linux, packaged execution, real
YouTube extraction/authentication, Deno/EJS challenge execution and immediate
interruption of all embedded-engine work are not claimed. No user browser-cookie
database was accessed. yt-dlp warnings/errors and UI technical details use the
shared bounded redactor; useful stable error classifications remain intact.
