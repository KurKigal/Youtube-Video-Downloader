# V3 Modern Utilitarian design system

Phase 07 implements the Modern Utilitarian design in PySide6. The product
remains free, advertisement-free, account-free, local-first and lightweight.

## Desktop shell

Five sidebar destinations keep their widgets mounted during navigation. The
sidebar narrows to labeled icon buttons at compact widths. The app opens on
New Download, where layout managers stack the preview and form when necessary.
Output actions stay visible below the form, and a shared activity strip follows
the current operation across pages. Native window decorations remain in use.

## Theme tokens

| Token | Dark | Light |
| --- | --- | --- |
| Background | `#181A1D` | `#EDF0F4` |
| Surface | `#212428` | `#FCFCFD` |
| Border | `#34383E` | `#BEC8D3` |
| Primary text | `#E2E4E7` | `#25282D` |
| Secondary text | `#A1A7AF` | `#566373` |
| Accent | `#7C9FCE` | `#426B9C` |
| Table header and activity surface | `#25292E` | `#E2E8EF` |
| Disabled surface | `#1C1F23` | `#E7EBF0` |

Use neutral surfaces, restrained accent for the primary action/selection/focus,
clear typography and consistent spacing. Do not use glass effects, gradients,
neon/glow, heavy shadows, decorative dashboards, oversized cards or excessive
animation. Corners generally use 6-8px; functional tables and aligned rows can
remain square. Status colors need text/icon equivalents, not color alone.

### Contrast calculation

Calculated from the exact sRGB tokens using relative luminance and
`(lighter + 0.05) / (darker + 0.05)`; values below are rounded for display.
The text pairs meet the 4.5:1 normal-text target. The targeted tests also
verify enabled control boundaries, accent-filled text and focus contrast.

| Pair | Dark ratio | Light ratio |
| --- | --- | --- |
| Primary text / background | 13.69:1 | 12.94:1 |
| Primary text / surface | 12.23:1 | 14.42:1 |
| Secondary text / background | 7.19:1 | 5.36:1 |
| Secondary text / surface | 6.43:1 | 5.97:1 |
| Accent / background | 6.40:1 | 4.82:1 |
| Accent / surface | 5.72:1 | 5.37:1 |
| Border / surface | 1.32:1 | 1.65:1 |
| White / accent fill | 2.72:1 | 5.50:1 |
| `#181A1D` / accent fill | 6.40:1 | 3.17:1 |

Use dark text `#181A1D` on the dark-theme accent button; white on its light-theme
accent button. Default border tokens are suitable for decorative separators,
but insufficient as the sole required control boundary/focus indication. Use a
stronger control boundary or accent focus ring meeting at least 3:1 against
adjacent surfaces; keyboard focus must also remain visible on accent-filled
controls. Validate hover, pressed, checked, warning, error and selection states
individually. Do not lower secondary text contrast in enabled controls.

The quantitative targets follow
[W3C text contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html)
and [W3C non-text contrast guidance](https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html),
consulted 2026-12-01. These web criteria are useful desktop design targets, not
a claim of complete desktop accessibility conformance.

## Typography, spacing and layout

- Windows: Segoe UI/system font. Linux: the platform's Qt/system sans-serif;
  avoid requiring a proprietary font or bundling fonts without license review.
- Prefer readable point-size defaults and font metrics instead of fixed text
  heights. Use monospace only for versions, hashes, paths or optional technical
  details. Titles should establish hierarchy without dominating the workflow.
- Approximately 4px spacing grid: 4/8px within related controls, 12/16px between
  groups, 20/24px main padding where viewport permits. Density must remain usable
  at 100%-200% display scaling.
- Use Qt layouts, stretch and size policies. Test 720px-wide windows and larger
  text without clipping; wrap translated labels and allow tables to scroll.
- Keep focus order predictable. Every action needs a keyboard path, accessible
  name and visible focus. Enter should submit only the eligible current action;
  repeated Enter during analysis must be guarded (`STAB-001`).
- Support HiDPI assets without blurred upscaling. Avoid fixed layouts tied to one
  screenshot; test fractional scaling and multi-monitor moves on native systems.

## Navigation and page ownership

| Page | Responsibility |
| --- | --- |
| New Download | Media analysis, file size evidence, output path, authentication, format selection and Phase 06 options. Requests remain coordinated by MainWindow. |
| Downloads | Serial queue, task order, stages, progress, cancellation, retries, recovery and output actions through QueueManager and QueueStore. |
| History | Local pages, title/URL search, status and format filters, file availability and companion references through HistoryService. Confirmed removal preserves media. |
| Engine & Components | Actual versions, sources and health. The standalone preference shares the download configuration. The existing component service owns updates, verification, installation and rollback. |
| Settings | Functional dark and light theme preview for the current session. |

The palettes and shared QSS live in `ui/themes.py`. The shell draws the five
line icons with Qt at multiple pixel densities. Reusable surface, label and
scroll helpers live in `ui/components.py`.

Phase 07.1 strengthens the light-theme surface hierarchy and groups related table
actions. Text labels accompany status markers. An inline bar represents a known
transfer fraction, and the shared activity area remains indeterminate during
processing with an unknown duration. Component version cells show a short version
while their tooltips retain the full probe text.

## Feedback and interaction

Analysis, downloading and processing use distinct descriptions. Show known byte
fractions only when meaningful and indeterminate progress otherwise. Transfer
100% must not imply validated completion (`ENG-006`). Preserve completed
playlist children when another fails and explain how many remain. Errors show a
concise action and an optional redacted technical section, with explicit retry
scope. Keep long diagnostic content copyable without exposing cookies/tokens.

Component downloads require the existing explicit install/repair choice;
present source, destination and version when Phase 03 enables managed updates.
Browser-cookie access remains opt-in, local and off by default. Clipboard
detection/notifications/tray behavior stay optional future features. No hidden
network work should be added by a design refresh.

## Themes, language and delivery gates

System is the initial appearance for new installations. Phase 08 persists
System, Dark and Light, and switches Turkish/English text in place while
retaining the existing page and operation boundaries.

The [Phase 07 report](../reports/PHASE_07_IMPLEMENTATION_REPORT.md) records
Windows captures and keyboard, resizing and parity checks. Native Linux,
screen-reader behavior, multi-monitor moves, system appearance and packaged
execution remain separate validation gates.
