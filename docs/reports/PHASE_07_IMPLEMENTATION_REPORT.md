# Phase 07 implementation report

**PASS WITH LIMITATIONS**

## Delivered

- New Download keeps the URL and paste action, analysis preview, advanced media options, playlist filters and selection, actual source-size evidence, and browser authentication. The output path, download and enqueue actions stay visible at compact widths.
- Downloads shows the serial queue, task order, requested format and quality, stage, numeric progress where known, speed and ETA. Existing retry, cancellation, reconciliation and output actions remain available.
- History keeps SQLite paging, title/URL search, format and status filters, historical results, current file availability and primary/companion references. Clearing or removing records requires confirmation and preserves media.
- Engine & Components shows the discovered versions, source and health. Its update, install, repair and rollback actions use the existing guarded worker. The standalone preference applies only to eligible operations.
- Settings switches between dark and light for the current session. Dark is the initial appearance.

`DesktopShell` mounts each page once and displays one shared activity area. Pages retain their request fields during navigation. Central theme tokens, QSS, Qt-drawn icons and wrapping button groups provide consistent styling. `MainWindow` retains operation ownership and stale-event rejection. Component status and output checks run in workers. UI preflight uses the most recent component snapshot and the backend resolves runtime dependencies during execution. Phase 06 request data, storage, publication and execution lease retain their existing contracts.

## Targeted verification

33 passed on Windows with Qt offscreen. The run covered startup coordination, keyboard navigation, theme and contrast, compact layout at 12-point text, request and playlist options, queue actions, history filtering, component action routing, operation conflicts, stale delivery and deferred close.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
$cases = @(
    'test_stab001_conflicting_entry_points_reject_while_thread_owned'
    'test_stab001_repeated_enter_does_not_start_second_analysis'
    'test_stab001_stale_terminal_progress_and_cleanup_cannot_touch_current'
    'test_stab001_settled_subscriber_starting_new_work_suppresses_old_presentation'
    'test_stab001_startup_repair_offer_does_not_probe_during_active_work'
    'test_repair_success_notification_details_are_bounded_and_redacted'
    'test_phase03_component_actions_route_only_selected_component'
    'test_stab004_terminal_signal_does_not_release_still_running_thread'
    'test_stab002_close_defers_for_uninterruptible_work_and_rejects_new_work'
    'test_stab002_close_decline_keeps_operation_active'
    'test_stab002_completion_inside_close_confirmation_is_rechecked'
)
$lifecycle = $cases | ForEach-Object { "tests/phase01/test_operation_lifecycle.py::$_" }
.\.env\Scripts\python.exe -m pytest tests/phase07/test_desktop_shell.py tests/phase02/test_ui_engine.py tests/phase04/test_queue_ui.py tests/phase05/test_history_ui.py tests/phase06/test_advanced_options_ui.py @lifecycle -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase07-regressions-final -q --tb=short
```

5 passed through the native Windows Qt platform at 150% scale. A separate 200% native entry-point smoke verified startup and idle close in a 960×516 logical work area. The first passes exposed a moved option binding, dark table contrast and action overflow with larger text. The final passes exercised the corrections.

```powershell
$env:QT_QPA_PLATFORM = 'windows'
$env:QT_SCALE_FACTOR = '1.5'
.\.env\Scripts\python.exe -m pytest tests/phase07/test_desktop_shell.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase07-native-hidpi -q --tb=short
```

## Screenshot evidence

Native Windows Qt client captures with representative media, queue and history fixtures. Engine screenshots show the workstation’s discovered components. Captures were visually inspected and are kept outside production resources under `.pytest-tmp/phase07-screenshots/`.

| View | Dark | Light |
| --- | --- | --- |
| New Download | `dark-download.png` | `light-download.png` |
| Downloads | `dark-queue.png` | `light-queue.png` |
| History | `dark-history.png` | `light-history.png` |
| Engine & Components | `dark-engine.png` | `light-engine.png` |

Additional captures include `dark-advanced.png`, `dark-compact.png`, `windows-hidpi-compact.png`, `windows-hidpi-queue.png` and `windows-200-startup.png`.

## Limits and Phase 08 handoff

Native Linux, assistive technologies, multi-monitor moves, native file-picker interaction and packaged execution remain unverified. This phase ran synthetic Qt and presentation checks. Live YouTube extraction, component installation and the full regression suite are outside that evidence. Phase 08 owns theme persistence, system appearance and English/Turkish localization.
