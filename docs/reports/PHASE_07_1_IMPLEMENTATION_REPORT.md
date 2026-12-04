# Phase 07.1 refinement report

**PASS WITH LIMITATIONS**

- The light theme separates the workspace, surfaces and table headers with a stronger neutral palette. Both themes use clearer focus, hover, selected and disabled styles.
- Engine & Components shows short versions, full diagnostic tooltips and distinct check, installation, repair and rollback groups.
- Downloads and History retain their tables and action bindings. Both show status markers beside text. Downloads renders an inline bar for a known transfer fraction and preserves percentage, speed and ETA. Unknown processing remains indeterminate in the shared activity area. History sizes use content-based widths, and pagination has its own row.
- New Download keeps its preview and fixed output controls. Advanced Options starts collapsed and groups subtitles, naming, transfer settings and additional outputs. The shared activity strip replaces old transfer details when another operation starts. The compact sidebar exposes missing component names through accessible text and its tooltip.

## Verification

12 distinct targeted Qt cases passed across the Windows offscreen checks. The initial run passed 11 cases and exposed insufficient History cell padding. Four table and compact cases passed after the sizing correction. Four activity, navigation and action-binding cases passed after the final status changes. Two Phase 07 navigation and compact-layout cases also passed on the native Windows Qt platform at 150% scale.

The targeted checks used `test_ui_polish.py`, selected desktop shell and transfer-progress cases, and the existing queue, history and advanced-options UI cases. The engine, database, dependency installation and conversion suites were outside this presentation pass.

## Screen captures

12 native Windows captures are stored in `.pytest-tmp/phase07.1-screenshots/`. The eight standard captures reuse Phase 07 fixtures at 1100×720. The advanced capture uses 1100×830 to display all sections. The compact view uses 720×560, with two additional compact views at 150% Windows scaling.

| View | Dark | Light |
| --- | --- | --- |
| New Download | `dark-download.png` | `light-download.png` |
| Downloads | `dark-queue.png` | `light-queue.png` |
| History | `dark-history.png` | `light-history.png` |
| Engine & Components | `dark-engine.png` | `light-engine.png` |

Additional files are `dark-advanced.png`, `dark-compact.png`, `windows-hidpi-compact.png` and `windows-hidpi-queue.png`. The captures were inspected for contrast, alignment and overflow. Hashes of the original Phase 07 captures matched after the new captures.

Native Linux, screen-reader behavior, multi-monitor transitions and packaged execution remain unverified for this refinement. Phase 08 remains responsible for theme persistence, system appearance and localization.
