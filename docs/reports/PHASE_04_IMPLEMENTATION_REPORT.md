# Phase 04 implementation report

**Result — PASS WITH LIMITATIONS.** Phase 04 started at `9803b13144ed1e39bf7a66517482ea34e6e50a6e` on `feature/v3-development`. The production and checkpoint refs are `536e764c06f1493ae9fdc5678dc130338261dcca`. The owner archive SHA-256 is `acf30fa617a9c9210b65315dec99af91a58ba56ce1aa6ccb2b90e47bd196fe52`.

## Queue and storage

The existing desktop now offers multiple URL input, analyzed playlist selection, ordering, individual or queue start, explicit cancellation and retry, output opening and metadata-only removal or clearing. Progress shares the existing transfer and processing events. Qt keeps only one active operation and opens SQLite connections on workers. An OS execution lease excludes another participating desktop instance from running queue, immediate engine or component operations at the same time. The scheduler processes one task and one child at a time.

The application-data `queue.sqlite3` uses transactional schema version 1. The `tasks`, `items` and `attempts` tables hold stable IDs, source intent, request policy, order, state, attempt revision, timestamps and outcomes. The `publications` table holds unresolved finalization evidence. The queue stores the browser name when selected. Starting authenticated work requires explicit start with that same choice. Signed media URLs, cookies, headers and raw extractor or error payloads are omitted. Lock and corruption errors leave the database intact. See the [state machine](../architecture/DOWNLOAD_TASK_STATE_MACHINE.md).

## Interrupted work and output safety

The backend hashes the validated private artifact, then records its exact candidate path and filesystem identity at the cancellation decision boundary. The existing no-clobber publication follows. SQLite completion records the child result and consumes the intent in one transaction. Recovery converts abandoned active tasks to Interrupted and verifies the exact destination and bytes before reconciling an output. A missing or replaced destination remains uncertain and blocks retry. An interrupted task without an unresolved publication can be explicitly requeued. Completed playlist children survive cancellation and retry. Removing rows preserves files.

The queue keeps Phase 02's transfer checkpoint reuse within the live backend process. Fresh starts after application restart leave the old staging untouched. Phase 04 has no verified pause operation or durable HTTP checkpoint. Standalone and embedded routing, credential handling and process teardown keep the Phase 03 contracts. Queue and component recovery have separate storage.

## Targeted Windows verification

The first targeted run covered the new repository, scheduler and Qt code, native loopback publication and directly connected Phase 01/02 regressions. It returned **33 passed and 1 failed** in 10.66 s. The failure exposed Qt's string representation of format choices at the queue policy boundary. The UI now reconstructs the corresponding enums before creating requests.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase04 tests/phase01/test_embedded_engine_integration.py::test_phase04_native_embedded_backend_commits_queue_output tests/test_artifact_safety.py::test_data001_collision_created_during_publication_is_preserved tests/test_artifact_safety.py::test_data001_windows_rename_fallback_does_not_clobber_existing_destination tests/test_download_artifacts.py::test_stab002_accepted_precommit_cancellation_never_succeeds tests/test_download_artifacts.py::test_stab002_late_cancellation_preserves_committed_success tests/phase01/test_operation_lifecycle.py::test_stab001_conflicting_entry_points_reject_while_thread_owned tests/phase01/test_operation_lifecycle.py::test_stab002_close_defers_for_uninterruptible_work_and_rejects_new_work tests/phase01/test_operation_lifecycle.py::test_stab001_stale_terminal_progress_and_cleanup_cannot_touch_current tests/phase02/test_ui_engine.py::test_eng007_retries_failed_and_cancelled_items_independently_and_preserves_snapshot tests/phase02/test_safe_resume.py::test_eng007_native_interrupted_transfer_resumes_verified_suffix tests/phase02/test_safe_resume.py::test_eng007_cancel_during_resume_retains_new_checkpoint_without_publication -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase04-targeted -ra --tb=short
```

The follow-up covered changed configuration handling and lease entry, the new per-child recovery case and Qt. It returned **5 passed and 1 failed** in 16.09 s. The remaining offscreen event pump timed out while the worker was in filesystem checks. Isolated runs reproduced the timeout. Explicitly yielding the Python thread in the pump resolved it. Both current Qt cases passed in 0.87 s, including file and folder opening, clearing, restoration and cross-instance component exclusion.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase04/test_queue_ui.py tests/phase04/test_queue_execution.py::test_crash_before_playlist_child_database_commit_preserves_that_child_on_retry tests/phase04/test_queue_store.py::test_order_policy_auth_privacy_and_duplicate_child_identity tests/phase04/test_queue_store.py::test_separate_process_lease_excludes_recovery_until_owner_exits tests/phase02/test_ui_engine.py::test_eng007_retries_failed_and_cancelled_items_independently_and_preserves_snapshot -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase04-followup -ra --tb=short
```

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase04/test_queue_ui.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase04-ui-final -ra --tb=short
```

The final publication cases exercise a destination appearing after intent and the Windows no-replace rename fallback. **2 passed** in 0.19 s.

```powershell
.\.env\Scripts\python.exe -m pytest tests/phase04/test_queue_execution.py::test_publication_intent_follows_exact_no_clobber_destination -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase04-publication -ra --tb=short
```

The final playlist and shutdown cases verify frozen configuration and cleanup before the queue window closes. **2 passed** in 0.79 s.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase04/test_queue_execution.py::test_unanalyzed_playlist_uses_frozen_config_and_does_not_rescan_on_retry tests/phase04/test_queue_ui.py::test_close_waits_for_active_queue_backend_cleanup -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase04-playlist-shutdown -ra --tb=short
```

Controlled subprocess exits cover before intent, after intent, after publication and after child completion. Additional cases check an externally replaced or same-size modified file, duplicate playlist rows, the SQLite write boundary, stale revisions and simultaneous claims. The native loopback fixture exercises the actual embedded backend, FFprobe and user-visible publication. The Windows run used CPython 3.12.10 and offscreen Qt. No full suite, component-installation, live YouTube, Deno/EJS or engine-update regressions ran for Phase 04.

## Verification limits and Phase 05 handoff

Linux, packaged operation, network-backed storage and actual power loss remain unverified. The database and filesystem have separate commit boundaries and recover through publication evidence. Ambiguous results require review of the original recorded destination or removal of the queue record. The lease coordinates this desktop version and other participants using the same data directory. Existing Phase 03 regression-verification limitations remain Phase 10 work.

Phase 05 can build read-only outcome queries and history-specific retention on the task, item and attempt model. Keep queue clearing separate from any future history retention and preserve explicit user control over file operations. The current queue does not implement history.
