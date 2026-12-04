# Phase 05 implementation report

**Result — PASS WITH LIMITATIONS.** Phase 05 starts at `32d7b972ab990249ac435cab2d45aa24424040b2` on `feature/v3-development`. Production and checkpoint remain at `536e764c06f1493ae9fdc5678dc130338261dcca`. The owner archive SHA-256 remains `acf30fa617a9c9210b65315dec99af91a58ba56ce1aa6ccb2b90e47bd196fe52`.

## Schema, outcomes and retention

The existing application-data database migrates transactionally from SQLite schema 1 to 2. `history` stores terminal item outcomes for queued and immediate requests. Opaque `history_events` keys identify each origin, task, item and attempt. Keys survive history removal to prevent replay from recreating deleted records. `immediate_publications` retains unresolved finalization receipts for immediate downloads. Queue and attempt records are preserved across migration. Older databases supply only the surviving terminal items and available timestamps. Legacy actual quality, verified size and identity remain unknown when the earlier schema did not record them.

Completed records require successful validated publication to the recorded destination. Queue histories commit with the item update. Immediate downloads use the same pre-publication callback and preserve a receipt if the subsequent history write fails. Recovery requires the exact recorded destination and digest. Partial playlists retain their child outcomes, playlist name and original positions. A retry receives a separate attempt identity. Stored errors are classified, redacted codes. History omits credentials, signed media URLs and raw extraction metadata.

Queue removal preserves retained history. History removal affects only history display metadata and preserves queue state, pending publication evidence and media. The Qt panel queries 40 records per page, newest first. It provides title and source search, status and format filters, file and folder actions, source copy, individual removal and confirmed clearing. Readability and recorded file identity are checked on a worker through metadata and an open check. Historical completion remains intact when media is missing, inaccessible or replaced.

## Targeted Windows verification

The connected suite passed **33 of 33** in 13.83 s. It covered the history UI and store, the affected queue contracts, the native embedded publication fixture and selected cancellation and retry behavior.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase05 tests/phase04 tests/phase01/test_embedded_engine_integration.py::test_phase04_native_embedded_backend_commits_queue_output tests/phase01/test_operation_lifecycle.py::test_stab002_late_cancel_preserves_committed_child_and_cancels_unstarted tests/phase02/test_ui_engine.py::test_eng007_retries_failed_and_cancelled_items_independently_and_preserves_snapshot -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase05-targeted -ra --tb=short
```

The metadata follow-up returned **6 passed, 4 failed** in 3.31 s. The four failures shared a missing parent-row reference introduced while adding playlist labels. The correction keeps the row returned by the ownership lookup. The final focused run passed **5 of 5** in 1.94 s, including the four prior failures and the cancellation path affected by the label change.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase05 tests/phase04/test_queue_store.py::test_schema_initialization_and_transactional_failed_migration tests/phase04/test_queue_execution.py::test_crash_before_playlist_child_database_commit_preserves_that_child_on_retry tests/phase01/test_embedded_engine_integration.py::test_phase04_native_embedded_backend_commits_queue_output -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase05-history-final -ra --tb=short
```

```powershell
.\.env\Scripts\python.exe -m pytest tests/phase05/test_history_storage.py::test_queue_history_retention_partial_playlist_duplicates_and_retry tests/phase05/test_history_storage.py::test_reconciliation_history_atomic_on_write_failure_and_clear_preserves_evidence tests/phase04/test_queue_execution.py::test_crash_before_playlist_child_database_commit_preserves_that_child_on_retry tests/phase04/test_queue_execution.py::test_late_cancellation_preserves_committed_child_and_cancels_remaining_children tests/phase01/test_embedded_engine_integration.py::test_phase04_native_embedded_backend_commits_queue_output -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase05-publication-fix -ra --tb=short
```

Tests include rollback of a populated version 1 migration, confirmed retention separation, immediate and queue receipt reconciliation, replay after removal, a forced history write failure, missing and replaced files, privacy, bounded search and Qt actions. The native local fixture confirmed the recorded size and actual video quality from FFprobe. The full suite and unrelated engine, component and packaging suites were outside this verification.

## Limits and Phase 06 handoff

Legacy outputs can show unknown identity, size and quality. Reconciled records use the time their completion could be established. Linux, packaged operation, network storage and real power loss remain unverified. Phase 06 can use the existing verified publication boundary to record advanced media output metadata while preserving normalized requests, retention independence and file safety.
