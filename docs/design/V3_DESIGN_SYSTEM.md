# V3 Modern Utilitarian design system

Proposal only. Phase 00 changes no QSS, sidebar, widgets, translations or runtime
settings. The product remains free, advertisement-free, account-free,
local-first, privacy-conscious and lightweight. No backend, cloud account,
subscription or analytics SDK is required.

## Baseline evaluation

The active interface is one PySide6 MainWindow with a scrollable layout,
responsive preview/options grid, playlist table and progress panel
(`ui/main_window.py:285-502`). Stacking occurs below width 980 (`522-540`), with
720x560 minimum window size (`261`). Existing strengths include clear grouped
controls, a real folder picker, preview aspect-ratio preservation, labels,
explicit browser choice and visible cancel/progress feedback. Preserve these
functional affordances during later changes.

`UI-001` (P2): the global hardcoded dark QSS (`41-214`) uses near-black/blue
surfaces, a saturated primary blue and 16px card radii. These differ from the
owner's neutral, compact Modern Utilitarian direction. Turkish strings are
embedded throughout the view, Segoe UI is forced at startup (`1067-1071`) and
there is no light/system-theme or translation mechanism. This is future design
work, not a reason to alter the Phase-00 runtime.

An automated Windows offscreen idle smoke constructed/shown/closed MainWindow
with dependency refresh mocked, verified its default cookie selection was None
and no active threads, and observed the minimum dimensions. It does not validate
human usability, real monitor scaling, screen readers, native dialogs, active
downloads, keyboard completeness or Linux rendering. No visual redesign was
implemented or approved by that smoke.

## Initial tokens

| Token | Dark | Light |
| --- | --- | --- |
| Background | `#181A1D` | `#F2F3F5` |
| Surface | `#212428` | `#FAFAFB` |
| Border | `#34383E` | `#D8DCE1` |
| Primary text | `#E2E4E7` | `#25282D` |
| Secondary text | `#A1A7AF` | `#656C76` |
| Accent | `#7C9FCE` | `#426B9C` |

Use neutral surfaces, restrained accent for the primary action/selection/focus,
clear typography and consistent spacing. Do not use glass effects, gradients,
neon/glow, heavy shadows, decorative dashboards, oversized cards or excessive
animation. Corners generally use 6-8px; functional tables and aligned rows can
remain square. Status colors need text/icon equivalents, not color alone.

### Contrast calculation

Calculated from the exact sRGB tokens using relative luminance and
`(lighter + 0.05) / (darker + 0.05)`; values below are rounded for display.
The initial text pairs meet the 4.5:1 normal-text target. These calculations do
not certify the unimplemented controls or a complete accessibility audit.

| Pair | Dark ratio | Light ratio |
| --- | --- | --- |
| Primary text / background | 13.69:1 | 13.32:1 |
| Primary text / surface | 12.23:1 | 14.18:1 |
| Secondary text / background | 7.19:1 | 4.78:1 |
| Secondary text / surface | 6.43:1 | 5.08:1 |
| Accent / background | 6.40:1 | 4.96:1 |
| Accent / surface | 5.72:1 | 5.28:1 |
| Border / surface | 1.32:1 | 1.32:1 |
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

## Proposed navigation and page ownership

| Page | Responsibility | State owner and scope |
| --- | --- | --- |
| New Download | URL(s), analysis preview, explicit format/profile/auth/output selection, submit action | Controller/engine analysis; no independent download implementation in widgets. Multiple URLs rely on Phase 04. |
| Downloads | Queue, active phase, progress, per-task errors, allowed cancel/pause/retry actions | QueueManager; unavailable pause is hidden/disabled with clear reason, not promised universally. |
| History | Search/filter local results, check output availability, open file/folder and explicit history removal | HistoryService/repositories from Phase 05; deleting history does not silently delete media. |
| Engine & Components | Active engine/component versions, origins, health, explicit update/repair consent and rollback | EngineManager/DependencyManager from Phase 03; distinguish missing, invalid and outdated. |
| Settings | Language/theme, defaults, output path and window behavior | Local SettingsService from Phase 08; no account requirement. |

Sidebar navigation is Phase 07 after these services exist. Do not create empty
pages that imply unfinished features work. The initial download form remains
the primary workflow; queue/history are functional lists rather than decorative
statistics dashboards.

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

Phase 07 builds modular page/components with these tokens, accessible states and
keyboard/HiDPI behavior. Phase 08 adds Light, Dark and System modes plus English
and Turkish. System mode follows platform appearance changes where Qt supports
them; explicit modes override system. Keep settings local and migrate them
without affecting downloads.

Use translation keys/Qt tooling consistently; avoid concatenating translated
sentences or embedding English plural assumptions. Test longer Turkish strings,
mixed Unicode titles, bidirectional filenames and numeric/date formatting.
Window geometry must be clamped to available displays on restore.

Required later validation: token contrast including focus/selected/disabled
states; keyboard-only operation; screen-reader names/roles; 100/125/150/200%
scaling; light/dark/system transitions; narrow windows; English/Turkish text;
high-contrast/system preferences; active-work errors/cancel; frozen Windows and
native Linux rendering. No theme or localization acceptance is claimed in
Phase 00.
