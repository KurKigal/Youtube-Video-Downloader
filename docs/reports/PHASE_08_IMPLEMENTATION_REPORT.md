# Phase 08 implementation report

**PASS WITH LIMITATIONS**

## Settings and localization

- `SettingsStore` keeps typed preferences in the versioned `desktop` group of the existing app data directory's `settings.ini`. It validates language, theme, output folder, media defaults, advanced output flags, filename, rate, engine and geometry. It preserves unrelated keys and refuses to overwrite future schemas or unreadable files.
- Settings are saved automatically. The confirmed reset restores preference defaults and preserves queue, history, recovery records, components and media files. Geometry is saved after window changes and is clamped to a current screen's work area on startup. Browser authentication begins off and credential material is outside settings.
- Download defaults apply to the new-request form when idle. Queue and retry snapshots retain their original settings. A standalone preference takes effect when the component is available and existing engine eligibility rules still apply.
- Turkish and English use a shared UI message catalog with live text bindings. Navigation, forms, actions, summaries, statuses, confirmations and known application errors can switch language in place. Dates, byte sizes and decimal values follow the locale. Existing records retain stable identifiers and original media names. Raw upstream diagnostics and platform-owned text can retain their source language.
- System is the initial theme mode. The application reads Qt's system color scheme and listens for appearance changes. The palette is the fallback when the platform cannot report a scheme. Dark and Light override System immediately.

## Targeted verification

The initial Windows offscreen run passed 27 of 28 selected settings and UI cases. It exposed an untranslated live analysis status. The focused rerun passed 10 cases, including switching language and theme during analysis. All 28 distinct cases passed across the two runs. The three native cases passed at 150% Windows scaling. The Windows Qt backend reported `Light` and System applied the light palette. The automated appearance-change check used a simulated Qt signal.

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase08 tests/phase07/test_desktop_shell.py tests/phase07/test_ui_polish.py tests/phase02/test_ui_engine.py tests/phase04/test_queue_ui.py::test_queue_window_add_order_start_cancel_and_clear tests/phase05/test_history_ui.py tests/phase06/test_advanced_options_ui.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase08-targeted -q --tb=short
.\.env\Scripts\python.exe -m pytest tests/phase08/test_preferences_ui.py tests/phase07/test_desktop_shell.py::test_compact_navigation_keyboard_theme_and_form_survives tests/phase02/test_ui_engine.py::test_eng006_ui_separates_transfer_measurements_from_processing_and_item_progress tests/phase02/test_ui_engine.py::test_eng008_invalid_user_url_never_starts_worker tests/phase05/test_history_ui.py tests/phase06/test_advanced_options_ui.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase08-final -q --tb=short
$env:QT_QPA_PLATFORM = 'windows'
$env:QT_SCALE_FACTOR = '1.5'
.\.env\Scripts\python.exe -m pytest tests/phase08/test_preferences_ui.py::test_switch_language_and_theme_during_analysis_keeps_operation_and_inputs tests/phase08/test_preferences_ui.py::test_retranslate_history_rows_and_restart_geometry tests/phase07/test_desktop_shell.py::test_larger_font_keeps_core_actions_inside_compact_window -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase08-native -q --tb=short
```

## Captures and limits

Ten native Windows screenshots are stored in `.pytest-tmp/phase08-screenshots/`. The `settings-{tr,en}-{dark,light}.png` and `download-{tr,en}-{dark,light}.png` captures cover both pages in all four combinations. `settings-en-light-compact.png` and `download-tr-dark-compact.png` were captured at 150% scaling. Tests and captures used isolated settings locations.

Changing the physical OS theme, moving between physical monitors, native file-picker language, screen-reader behavior, Linux and packaged builds remain unverified. Native dialogs follow the platform's text where applicable. Phase 09 can reuse the typed preferences and message catalog for its optional desktop integrations.
