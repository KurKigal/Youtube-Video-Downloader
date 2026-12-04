# Persistent download task state machine

Phase 04 adds a serial SQLite queue. The existing Qt operation registry still owns the active worker and remains held through native thread cleanup. The queue invokes the same analyzer and download backend as an immediate download. The engine, media validation and no-clobber rules are shared.

## States and legal transitions

| State | Meaning and allowed next state |
| --- | --- |
| Queued | Durable request awaiting explicit selection. Can enter Analyzing or Cancelled. |
| Analyzing | The current attempt has a claim. This step validates or resolves the saved selection. Can enter Downloading, Failed, Cancelled or Interrupted. |
| Downloading | A child is in transfer. Can enter Processing, Failed, Cancelled or Interrupted. |
| Processing | Merge, conversion, probe or publication. Can enter Downloading for the next child, Completed, Failed, Cancelled or Interrupted. |
| Interrupted | The runner lost ownership or publication is uncertain. Explicit retry can requeue it when there is no unresolved publication. Recovery can mark it Completed when every child has a verified commit. |
| Completed | All children have committed outputs. This state is terminal. |
| Failed / Cancelled | The attempt stopped. Explicit retry can requeue the unresolved children. |
| Paused | Reserved for a verified engine pause boundary. Phase 04 exposes no pause transition. |

The parent tracks the active child's phase, and committed child rows are immutable. Interrupted tasks do not start automatically. A queued retry is separate from starting work. A new attempt gets a fresh ID and revision. Stale progress is rejected by the Qt operation ID and stale database changes by the task, revision and attempt combination. Late cancellation preserves already committed children.

## Storage and ownership

SQLite `user_version` starts at 1 for the queue schema. `tasks` stores queue order, normalized source, video or playlist intent, request configuration, state, attempt identity and UTC timestamps. `items` stores the selected order, independently assigned child IDs, availability, state and committed output references. `attempts` records the durable claim and outcome. `publications` stores unresolved finalization evidence. Only normalized YouTube links, allowlisted format policy, browser selection and classified error codes are persisted. Resolver URLs and credentials are omitted.

Schema version 2 adds `history`, opaque `history_events` keys for replay protection and `immediate_publications` for immediate-download recovery. Queue terminal item records and their history writes share a SQLite transaction. A history deletion removes display metadata while retaining the event key and any pending publication evidence. History references use stable identifiers without queue-table foreign keys, so queue deletion preserves retained history. See the [Phase 05 report](../reports/PHASE_05_IMPLEMENTATION_REPORT.md).

Schema version 3 adds nullable companion references to history. Older request JSON uses default advanced options. A bundle receipt belongs to one child and attempt. Recovery requires every recorded member before completing the child. An incomplete bundle keeps the item interrupted and blocks retry until reconciled.

Use short per-operation SQLite connections in Qt workers with foreign keys, a bounded lock timeout and transactional writes. A partial unique index permits one active task, and a second permits one active child per task. The desktop runner also holds a nonblocking OS file lock shared by immediate operations, component actions and queue execution or recovery. Another participating instance can read the queue while the owner is active. Initial schema creation is transactional. An incompatible schema or corrupt DB produces an error and the file is preserved.

## Publication and restart

1. The backend selects and probes the attempt-private file. It hashes the validated bytes and captures the stable filesystem identity.
2. At the cancellation gate, it persists the exact candidate path, output-directory identity, file identity, size, modification time and SHA-256 for that child and attempt.
3. The backend publishes with no-clobber semantics. After success, the queue records the child output and removes the intent in one database transaction.
4. Startup recovery acquires the lease and marks stale active records Interrupted. It promotes a pending child only when the exact destination and its recorded identity and digest match. It can complete a parent whose children are all already committed. The SQLite transaction and publication are separate.

If evidence is missing before any intent, a user can requeue the interrupted work and explicitly start it. If an intent exists with an absent or changed destination, the entry remains Interrupted. The user can recheck the original destination or remove the queue record. Recovery never searches for a similar filename, adopts a partial file or erases user media. A verified earlier commit remains recorded if the user later moves its output.

Existing Phase 02 resume remains an in-process attempt capability for eligible transfers. The queue stores the child identity needed to reuse that capability during the same session. A restarted application has no prior HTTP checkpoint. Queue recovery and component-generation recovery operate separately. See the [engine policy](DOWNLOAD_ENGINE_POLICY.md), [file ownership contract](FILE_ARTIFACT_OWNERSHIP.md) and [Phase 04 implementation report](../reports/PHASE_04_IMPLEMENTATION_REPORT.md).
