# Proposed persistent download task state machine

Proposal for Phases 04/05, informed by baseline V2.0.2. No queue, database or
pause/resume feature is implemented in Phase 00. Current `core/results.py`
aggregates an in-memory list; `ui/workers.py:41-56` sequentially loops requests.
It is not this persistent state machine.

## States and legal transitions

| State | Meaning |
| --- | --- |
| Queued | Durable request accepted; no active runner. |
| Analyzing | Metadata/capability discovery for the current attempt. |
| Downloading | Media transfer with protocol-dependent checkpoint capability. |
| Processing | Merge, conversion, probing, validation and artifact commit. |
| Paused | Explicitly requested safe checkpoint; no active writer/process; resume capability verified. |
| Interrupted | Attempt lost ownership after crash/shutdown; requires recovery validation. |
| Completed | Owned output manifest committed and required stream validation succeeded. |
| Failed | Attempt reached a terminal classified error; retry remains an explicit new attempt. |
| Cancelled | User cancellation acknowledged after owned activity stopped; no background writer. |

```mermaid
stateDiagram-v2
    [*] --> Queued
    Queued --> Analyzing: scheduler claims attempt
    Queued --> Cancelled: cancel pending request
    Analyzing --> Downloading: capabilities and policy resolved
    Analyzing --> Failed: metadata/config error
    Analyzing --> Cancelled: stop acknowledged
    Analyzing --> Interrupted: process loss / shutdown recovery
    Downloading --> Processing: transfer finished
    Downloading --> Paused: supported checkpoint committed
    Downloading --> Failed: transfer error
    Downloading --> Cancelled: stop acknowledged
    Downloading --> Interrupted: process loss / shutdown recovery
    Processing --> Completed: validate and commit manifest
    Processing --> Failed: conversion/validation/commit error
    Processing --> Cancelled: stop acknowledged before commit
    Processing --> Interrupted: process loss / shutdown recovery
    Paused --> Queued: resume requested and checkpoint eligible
    Paused --> Cancelled: discard queued intent / preserve user outputs
    Interrupted --> Queued: recovery approved and reconciled
    Interrupted --> Failed: recovery impossible / invalid artifact
    Interrupted --> Cancelled: user abandons recovery
    Failed --> Queued: explicit retry creates new attempt
    Cancelled --> Queued: explicit restart creates new attempt
    Completed --> [*]
```

The diagram is the complete allowed edge set; deny other transitions, including
Queued-to-Completed and transfer-progress-to-Completed. Analyzing is mandatory
logically but may reuse a validated cached analysis, so there is no requirement
to make an extra network call on every attempt. Cancellation intent is a flag
separate from state: an active state remains active until the runner stops. If
artifact commit already completed, cancellation reports that completion instead
of rewriting a Completed task as Cancelled. Removing a history row is a separate
user operation and must not delete an artifact implicitly.

Completed is immutable for that task request. Re-downloading uses a new task
linked to the previous one. Failed/Cancelled retry allocates a new `attempt_id`
and preserves the old attempt outcome. Paused can return only through Queued,
letting the scheduler enforce current concurrency policy.

## Pause, cancel, retry and resume are different

- **Pause** is available only when the engine/protocol exposes a validated
  resumable transfer checkpoint and no active writer remains. Suppress the
  action otherwise. Phase 04 may ship with no pause support for some protocols.
- **Resume** validates engine version compatibility, stable media identity,
  selected formats, checkpoint metadata and partial-file ownership. Expired URLs
  require renewed extraction; range/fragment support determines reuse. Upstream
  `continuedl` alone is not proof that every task is resumable.
- **Cancel** stops owned work. Partial files are kept or removed only according
  to an explicit policy and their attempt manifest. User-owned final files are
  untouched. Cancelled does not mean paused.
- **Retry** is a new attempt after a classified failure. Completed playlist
  children remain completed. Reuse partial data only after the same validation
  applied to resume.
- **Processing** does not promise pause: ordinary FFmpeg transcodes cannot be
  resumed arbitrarily after termination. A validated downloaded intermediate may
  permit processing to restart from the beginning without redownloading.
- **Live streams** may be inherently non-resumable at the same point. Restart
  must disclose the limitation and must not imply restoration of missed content.

## Playlist parent and children

A parent stores playlist identity, selected child order and policy snapshots;
each child has its own request, attempts and artifacts. Sibling completion is
not rolled back when one child fails. Discover unavailable children explicitly
instead of treating a missing first item as a failed entire playlist.

Parent progress is a derived aggregate of children and never substitutes for
child states. Derive active phase from active children; record counts for
completed/failed/cancelled/pending. A parent is Completed only if all requested
children complete. With all children terminal and any failure, its aggregate is
Failed with a partial-success summary; cancellation intent gives a Cancelled
summary once its remaining children acknowledge cancellation. Preserve completed
child artifacts in either case. This avoids inventing an additional durable
Partial state while retaining truthful UX.

Parent cancel affects queued/active children but preserves terminal children.
Parent retry selects failed/interrupted/eligible cancelled children, never
completed children by default. Rescanning a changed remote playlist is a new
selection/version operation, not a silent mutation of an existing task.

## SQLite schema boundary

Initial logical tables:

| Table | Minimum purpose |
| --- | --- |
| `schema_migrations` | Monotonic schema version and applied timestamp. |
| `tasks` | ID, optional parent ID, URL/identity, selected options, state, revision, timestamps, cancellation intent and summary. |
| `attempts` | Attempt ID/task ID, engine/component versions, start/end, outcome/error code, safe diagnostic reference and checkpoint capability. |
| `artifacts` | Attempt ID, staging/final path, ownership token, required-stream validation, size and commit status. |
| `task_events` (optional) | Bounded local state-transition evidence for recovery/debugging; avoid unbounded verbose engine logs. |

Do not store browser cookie values, authorization headers, signed media URLs or
unbounded raw upstream dictionaries. Persist only a user-approved authentication
reference if necessary, and re-confirm privacy intent where required. Output
paths can be personal data; remain local and redact them in exports.

Task claim, attempt allocation and Queued-to-Analyzing transition are one short
write transaction with a revision predicate; only one scheduler wins. Each
state transition validates the previous state/revision and records the attempt.
Readers use independent connections; one repository writer serializes updates
and bounded busy retry. Workers send events rather than sharing sqlite
connections. Enable foreign keys; evaluate WAL with the local filesystem and
packaged app. Do not place an active SQLite DB inside cloud/network sync folders
by default. Store it in user application data.

Schema migration requires backup, transaction, version compatibility and failure
tests. Newer schemas must cause an older binary to refuse writes safely. A
rollback can select an older engine independently; it must not silently
downgrade or discard queue/history data.

## Crash recovery and output/database consistency

On startup, tasks persisted as Analyzing/Downloading/Processing without a live
owned runner become Interrupted in a recovery transaction. Do not set them
Queued or Completed automatically. Reconcile the artifact manifest and any
pending output commit before offering resume/retry.

Filesystem rename and SQLite commit are not one atomic transaction. Record a
prepared artifact with ownership token, perform a collision-safe final commit,
then finalize the artifact/task row. On crash between steps, reconciliation
must validate the specific file and token before concluding success. If a path
was replaced externally, preserve it and ask for an alternate output name.
Never discover completion by selecting the newest matching title/video ID.

Use per-application instance/scheduler ownership so two app instances cannot
claim the same active task. A stale lease/process ID alone is not sufficient
proof of safe deletion: operating-system PIDs can be reused. Bounded staging
cleanup operates only on manifests demonstrably owned by the application.

## Required acceptance tests before implementation is complete

Test every allowed and rejected transition; duplicate/out-of-order events;
revision conflicts and simultaneous scheduler claims; cancellation immediately
before/after commit; child retry without repeating completed siblings; crash at
each filesystem/database boundary; corrupt/missing partial checkpoints; expired
URLs; unsupported pause; FFmpeg restart behavior; unavailable disk; locked DB;
migration rollback and older-app/newer-schema refusal. Run native Windows and
Linux process-tree/crash tests and source/frozen execution. Characterization
tests from Phase 00 demonstrate current defects and are not this acceptance
suite.
