# Phase 00 defect candidate review

Audit date: 2026-12-01. Source baseline: `536e764c06f1493ae9fdc5678dc130338261dcca` (V2.0.2).
Line references below refer to that production source, which Phase 00 does not modify.

**Method:** independently read the call paths and execute offline characterization tests.
`Confirmed` means the stated implementation behavior is established by source or a
specified synthetic experiment; it does not imply a real YouTube download or a
native close-during-work experiment. `Partially confirmed` separates a reproducible
mechanism from a stronger product claim that the evidence does not establish.
No browser profiles, cookies, real user media, external authenticated endpoints,
or new executable downloads were used.

The added [engine characterization tests](../../tests/phase00/test_engine_characterization.py)
explicitly assert current observations, including unsafe outcomes. Their passing
result reproduces defects; it is **not** proof of correct V3 behavior. The future
regression tests below must assert the opposite safety contract. The sibling and
backup deletion experiments use pytest temporary files and a fake FFmpeg process.
See [baseline results](../reports/BASELINE_TEST_REPORT.md) for executions and
[the debt register](TECHNICAL_DEBT_REGISTER.md) for consolidated work items.

## Candidate index

| # | Candidate | Status | Debt ID | Severity | Recommended phase |
|---|---|---|---|---|---|
| 1 | Conversion can delete existing user MP4 | Confirmed | DATA-001 | P0 | 01 |
| 2 | Wrong/stale/temporary output discovery | Confirmed | DATA-002 | P1 | 01 |
| 3 | Empty download result reported successful | Confirmed for batch; backend empty extraction rejected | ENG-001 | P1 | 01 |
| 4 | MP4 validation without video stream | Confirmed | ENG-002 | P1 | 01 |
| 5 | Overlapping analysis | Confirmed | STAB-001 | P1 | 01 |
| 6 | Active-work shutdown/lifecycle | Confirmed implementation gap; native stress unverified | STAB-002 | P1 | 01 |
| 7 | Repair replaces binary before validation | Confirmed | DEP-001 | P1 | 03; safety gate before broad use |
| 8 | Failed installation lacks rollback | Confirmed | DEP-001 | P1 | 03; safety gate before broad use |
| 9 | Output mkdir outside error boundary | Confirmed | STAB-003 | P1 | 01 |
| 10 | Different analysis/download authentication | Confirmed | ENG-003 | P1 | 02 |
| 11 | Cookies applied only to download | Confirmed | ENG-003 | P1 | 02 |
| 12 | Playlist quality based on first item | Confirmed | ENG-004 | P1 | 02 |
| 13 | Unavailable first item blocks later items | Confirmed | ENG-004 | P1 | 02 |
| 14 | Codec preference lowers resolution | Partially confirmed: actual selection; intent is explicit | ENG-005 | P2 | 02 |
| 15 | Inaccurate combined FPS/HDR capability | Confirmed | ENG-005 | P2 | 02 |
| 16 | Profiles behave identically | Confirmed; intentional placeholder in source | ENG-005 | P2 | 02 |
| 17 | Misleading processing progress | Confirmed | ENG-006 | P2 | 02 |
| 18 | Batch retry includes completed items | Confirmed at request scheduling level | ENG-007 | P2 | 02 |
| 19 | Incomplete URL validation | Confirmed application boundary gap | ENG-008 | P2 | 02 |
| 20 | No disk capacity preflight | Confirmed absence | ENG-009 | P2 | 02 |
| 21 | Restricted audio bitrate | Confirmed product constraint | ENG-010 | P3 | 06 |
| 22 | No independent engine updater | Confirmed architecture limitation | DEP-003 | P2 | 03 |

No candidate is classified `Invalid` wholesale: the most important qualification is
#3 (empty batch versus empty extractor), #14 (documented preference versus exact
resolution), and #18 (re-scheduling versus necessarily retransferring bytes).
Platform-specific effects and live service behavior remain unverified where stated.

## 1 — DATA-001: destructive conversion collision

- **Evidence/root:** `services/compatibility.py:57-59,95-110`,
  `CompatibilityService.ensure_universal_mp4`. Existing sibling `.mp4` is explicitly
  unlinked before replacement. Existing `.mp4.old` is unconditionally unlinked for
  an in-place MP4 conversion. Ownership is never established. PID-based temporary
  names and `-y` also do not provide exclusive temporary-file ownership.
- **Safe reproduction/actual:** `test_observed_data_001_conversion_removes_existing_sibling_or_backup`
  creates synthetic `.webm` + owner `.mp4`, and separately `.mp4` + owner `.mp4.old`,
  mocks conversion and probe success, then observes lost pre-existing bytes.
- **Expected/impact:** unrelated files survive and completed outputs have a
  collision policy; current behavior can irreversibly destroy media or backup data.
- **Resolution/phase/tests:** Phase 01, reserve unique task-owned output/temp paths,
  reject or choose a distinct name on collision, validate before publish, never
  unlink an unowned sibling or backup. Regress sibling and backup collisions,
  same-extension conversion, interrupted replacement, probe failure, symlink/junction
  aliases, concurrent conversions, and cleanup restricted to task-owned files.

## 2 — DATA-002: output identity not established

- **Evidence/root:** `services/downloader.py:113-115,184-227`,
  `download` / `_resolve_final_path`. Existing original candidate is checked before
  the expected postprocessed suffix; directory fallback accepts any matching ID
  and chooses newest mtime. The final fallback returns the candidate even when the
  earlier loop rejected its `.part` suffix. The caller checks only existence.
- **Reproduction/actual:** `test_observed_data_002_original_candidate_precedes_completed_audio`
  returns existing `.webm` before completed `.mp3`;
  `test_observed_data_002_temporary_candidate_can_be_reported_success` reports a
  synthetic `.part` as successful under BEST_QUALITY. A matching stale ID file or
  newest thumbnail can also satisfy the untyped directory search by inspection.
- **Expected/impact:** only the current task's completed, nonempty, expected media
  output is reported. Users can receive the wrong path, incomplete stream or stale file.
- **Resolution/phase/tests:** Phase 01, capture authoritative final postprocessor
  events and task-owned artifacts, distinguish reused existing output explicitly,
  validate type/streams/size, remove arbitrary mtime discovery. Test source+final
  coexistence, stale same-ID file/thumbnail, fragment files, zero bytes, missing
  output, extension changes, audio and all three video profiles.

## 3 — ENG-001: empty batch classified completed

- **Evidence/root:** `core/results.py:26-44` defaults to COMPLETED without any
  successful result; `ui/workers.py:42-56` breaks before appending if cancelled;
  `ui/main_window.py:955-982` then reports zero successful downloads.
- **Reproduction/actual:** `test_observed_eng_001_empty_batch_is_completed` passes
  `[]`. A pre-cancelled worker can emit this list. Conversely,
  `test_empty_extractor_response_without_output_is_rejected` confirms that plain
  `extract_info(...) -> None` with no existing candidate is correctly rejected.
- **Expected/impact:** an empty/pre-start-cancelled batch is not successful;
  current UI can display a false completion after cancellation.
- **Resolution/phase/tests:** Phase 01, carry batch intent/cancellation and planned
  item count into summary, require completed outputs for success. Test empty input,
  pre-start cancellation, cancellation between items, partial success and failure.

## 4 — ENG-002: container validation permits no video

- **Evidence/root:** `services/media_probe.py:18-23,62-70`,
  `ProbeResult.is_universal_mp4`; `None` is accepted for both stream codecs and
  `"mp4" in container` is the container check. Optional FFmpeg maps in
  `compatibility.py:60` also permit missing streams.
- **Reproduction/actual:** `test_observed_eng_002_no_video_stream_is_accepted`
  covers an MP4-family container with AAC-only and no streams. Both return true.
  This is a predicate test, not an actual FFprobe media-decode experiment.
- **Expected/impact:** a video request requires a real video stream and sensible
  dimensions/duration; an audio-only/empty stream list must not validate as video.
- **Resolution/phase/tests:** Phase 01, make probe validation aware of requested
  media type; distinguish container/stream/decode checks. Test no-video, corrupt,
  audio-only, cover-art-only, zero dimensions, optional no-audio video, and real
  tiny synthetic fixtures on FFmpeg-equipped platforms.

## 5 — STAB-001: analysis re-entry and stale completion

- **Evidence/root:** `ui/main_window.py:326,756-783,1057-1059`; Enter remains
  connected to `analyze_url`, which has no running guard even when the button is
  disabled. New analysis overwrites the single worker/thread references; an older
  thread's cleanup unconditionally clears them.
- **Reproduction/actual:** start a blocking fake analyzer, call `analyze_url` again
  (or press Enter again) before completion. Two workers may run; last completion
  wins and old cleanup can erase current ownership. Source/mocked lifecycle evidence
  is recorded in [current architecture](../architecture/CURRENT_ARCHITECTURE.md).
- **Expected/impact:** one active analysis or explicit operation identities;
  stale results cannot overwrite the active URL. Current behavior risks mismatched
  displayed metadata, enabled controls and live thread references.
- **Resolution/phase/tests:** Phase 01, centralized operation guard/token and
  sender-specific cleanup; disable/reject Enter during work. Test repeated Enter,
  out-of-order completions, older-thread cleanup and analysis during download/repair.

## 6 — STAB-002: shutdown and cancellation ownership gaps

- **Evidence/root:** no `closeEvent` or `aboutToQuit` cancellation/join path in
  `ui/main_window.py`; workers are parent-window QThreads. `compatibility.py:74-79`
  waits on `communicate()` without timeout; `cancel:38-42` only terminates a single
  registered custom FFmpeg process. Embedded yt-dlp owns additional postprocessors.
  `downloader.py:68-69,118-123` checks cancellation only at progress callbacks or
  before the compatible-profile conversion, not before every successful return.
- **Reproduction/actual:** source inspection establishes absent coordinated shutdown;
  `test_observed_stab_002_cancel_after_last_hook_can_still_report_success` demonstrates
  a BEST_QUALITY result marked successful after cancellation. Native forced close,
  process-tree termination and a hung FFmpeg experiment were not performed.
- **Expected/impact:** bounded cooperative stop, subprocess reaping and thread join
  precede window destruction; cancellation has coherent terminal status. Current
  design risks Qt thread-destruction abort, orphaned processing or false success.
- **Resolution/phase/tests:** Phase 01, operation registry, cancellation checkpoints,
  bounded terminate/wait/kill and subprocess ownership, deferred close until cleanup.
  Test shutdown in analysis/download/probe/conversion/repair, cancellation races,
  a nonresponsive fake subprocess, repeated cancel and eventual thread completion.

## 7 — DEP-001: replacements executed before validation

- **Evidence/root:** `services/dependency_repair.py:110-114,144-146,226-230`.
  `_atomic_copy` publishes each executable; `_verify_executable` subsequently executes
  it. A verified archive digest establishes download consistency, not binary health,
  architecture or compatibility. FFmpeg and FFprobe are published separately.
- **Reproduction/actual:** use synthetic staged executables and mock verification
  failure after `_atomic_copy`; existing destination bytes have already changed.
  See `tests/phase00/test_lifecycle_repair_characterization.py`.
- **Expected/impact:** validate staged replacements before selecting them; otherwise
  repair can break a previously usable installation.
- **Resolution/phase/tests:** Phase 03, transactional staging/versioned component
  directories, validate exact executable identity/version and complete pair, then
  atomically change the active manifest. Add before-publish failure and pair tests.
  Prioritize this safety work before enabling broader update operations.

## 8 — DEP-001: no rollback for partial repair

- **Evidence/root:** same publication path as #7. There are no saved prior versions
  or rollback transaction; `repair` collects failures after individual operations.
- **Reproduction/actual:** allow first FFmpeg copy to succeed and fail second copy
  or validation. New/old mixed state or a failed replacement remains selected.
  Failure can be reported honestly while the prior installation remains lost.
- **Expected/impact:** previous working component set remains usable after any
  failed or interrupted installation; current repair can reduce availability.
- **Resolution/phase/tests:** consolidate with DEP-001, Phase 03. Regress second-file
  failure, permission errors, process interruption, wrong architecture, manifest
  switch failure, startup recovery and rollback health. No real user binary replaced.

## 9 — STAB-003: output setup escapes worker error boundary

- **Evidence/root:** `services/downloader.py:59-60` refresh/mkdir run before `try`
  at line 103; `DownloadWorker.run:41-56` has no enclosing exception handler.
- **Reproduction/actual:** `test_observed_stab_003_output_directory_error_escapes_result`
  uses a synthetic file as a parent; `OSError` escapes instead of a DownloadResult.
  A native signal-slot exception handling outcome was not simulated.
- **Expected/impact:** every task emits a terminal error and allows cleanup;
  permission/unavailable-drive errors can currently leave UI/thread lifecycle stuck.
- **Resolution/phase/tests:** Phase 01, include setup inside task error boundary and
  guarantee worker terminal signal/finally cleanup. Test denied mkdir, parent file,
  disconnected output path, dependency-discovery exception and progress callback error.

## 10 — ENG-003: divergent authentication configurations

- **Evidence/root:** analyzer `_base_options`, `services/analyzer.py:83-92`, receives
  neither browser choice nor FFmpeg location; downloader `_build_options:140-185`
  reads the browser value from DownloadRequest. UI analysis calls accept only URL.
- **Reproduction/actual:** `test_observed_eng_003_analysis_does_not_share_explicit_cookie_option`
  inspects offline options: selected Firefox is present only for download. A live
  restricted video is not accessed; exact service-specific error remains unverified.
- **Expected/impact:** explicit user-selected auth is consistent for analysis and
  execution. An authorized user may be unable to analyze content they can download.
- **Resolution/phase/tests:** Phase 02, immutable shared analysis/download session
  configuration with explicit consent; test selected/unselected browser propagation,
  playlist detail calls, cancellation, extraction errors and secret redaction.

## 11 — ENG-003: browser cookies only applied to download

- **Evidence/root/reproduction:** same option path as #10; `ui/main_window.py:900`
  is the only transfer of the cookie combo into an operation configuration;
  `services/downloader.py:174-175` is the only `cookiesfrombrowser` assignment.
- **Expected/actual/impact:** selected auth should apply consistently; metadata
  currently always uses unauthenticated application options. This is a duplicate
  symptom, not a second independently counted debt item or evidence of cookie theft.
- **Resolution/phase/tests:** ENG-003 in Phase 02; the shared configuration regression
  suite above. Never read/export actual browser data during automated tests.

## 12 — ENG-004: first-entry-only playlist qualities

- **Evidence/root:** `services/analyzer.py:32-50`, `analyze` calls
  `analyze_single(entries[0].url)` and uses only `detailed.qualities`.
- **Reproduction/actual:** supply two fake playlist entries, first with 720p only,
  second with 2160p; options will be first-entry-derived. The warning honestly says
  per-video formats differ, but the selectable ceilings still omit later capability.
- **Expected/impact:** representative/bounded scan or explicit per-item capability
  policy; later videos can have unavailable quality choices in the UI.
- **Resolution/phase/tests:** Phase 02, bounded accessible-entry discovery plus
  clearly labeled per-item fallback and optional deeper scan. Test heterogeneous
  heights/FPS/HDR, huge playlists, unavailable entries and limited requests.

## 13 — ENG-004: unavailable first playlist item aborts

- **Evidence/root:** `analyzer.py:23,33,38,62-65`; truthy unavailable entry metadata
  can enter `entries`; first detail exception propagates with no fallback loop.
  `None` entries are filtered, so a literal first `None` alone does not reproduce it.
- **Reproduction/actual:** `test_observed_eng_004_unavailable_first_playlist_item_aborts_analysis`
  supplies two truthy entries, makes first detail fail, and confirms second never
  visited. No network was involved.
- **Expected/impact:** continue within a bounded accessible-item policy and show
  unavailable items explicitly; currently one item can prevent a usable playlist.
- **Resolution/phase/tests:** Phase 02, same ENG-004 work; test first missing/private,
  first None, all unavailable, errors midway, auth configuration and scan bounds.

## 14 — ENG-005: codec preference versus resolution ceiling

- **Evidence/root:** `core/formats.py:52-62`; slash fallbacks choose any qualifying
  AVC stream before trying a higher VP9/AV1 stream. No minimum/exact height exists.
- **Reproduction/actual:** `test_observed_eng_005_compatible_profile_prefers_1080_avc_over_2160_vp9`
  exercises the installed yt-dlp selector with synthetic sorted formats: a 2160
  ceiling produces 1080 AVC when 2160 VP9 exists.
- **Expected/qualification/impact:** selection policy must be understood and actual
  output explained. `QualityOption.label` explicitly says “up to” and profile says
  H.264/AAC preferred; exact 2160 is not currently promised. Therefore the strong
  claim of a broken exact-resolution guarantee is **not established**. Surprise
  lower resolution is a product/selection-fidelity concern, not P0 data loss.
- **Resolution/phase/tests:** Phase 02, owner-approved priority rules and actual
  selected capability feedback; test profile/height/codec matrices and absent-height
  formats. Avoid silently redefining current compatibility preference in Phase 00.

## 15 — ENG-005: fabricated capability combinations

- **Evidence/root:** `core/formats.py:18-43` groups by height, takes maximum FPS
  independently from the last non-SDR range; `core/models.py:38-45` combines both
  in one label. UI stores only height at `main_window.py:811-813`.
- **Reproduction/actual:** `test_observed_eng_005_quality_label_combines_disjoint_capabilities`
  supplies SDR60 AVC plus HDR30 VP9 at 1080; option advertises HDR60 though no
  such stream exists. Codec itself is not represented as an enforceable option.
- **Expected/impact:** labels reflect achievable tuples or clearly state aggregated
  capabilities; current labels can mislead even when ceiling selection is correct.
- **Resolution/phase/tests:** Phase 02, model resolution/FPS/range/codec tuples or
  present only guaranteed dimensions. Test disjoint capability combinations,
  mixed codecs, missing metadata, fractional FPS and actual selected-format feedback.

## 16 — ENG-005: identical source-codec profiles

- **Evidence/root:** `core/formats.py:65-67` explicitly shares selector for
  BEST_QUALITY and ORIGINAL; neither has video postprocessors or compatibility
  conversion (`downloader.py:118`, `formats.py:70-74`).
- **Reproduction/actual:** `test_observed_eng_005_original_and_best_profiles_select_identically`.
  Distinct combo labels currently resolve equivalently; source comment acknowledges
  it is a placeholder for future divergence.
- **Expected/impact:** profile choices should have documented meaningful policies
  or be consolidated in a later authorized UX change. This is P2 clarity debt.
- **Resolution/phase/tests:** Phase 02, define policy differences before changes;
  test selectors, container/postprocessor outcomes and user-facing descriptions.

## 17 — ENG-006: processing at 100 percent

- **Evidence/root:** `downloader.py:87-99,121-126`; transfer-finished,
  postprocessor-started and compatibility checks all emit 100. UI
  `main_window.py:937-948` directly displays it with no stage-specific total.
- **Reproduction/actual:** `test_observed_eng_006_processing_progress_is_already_100`
  runs fake hooks and observes 100% before processing is complete. Status text does
  say processing; duration estimate for conversion itself is not implemented.
- **Expected/impact:** distinguish transferred bytes from whole-task completion;
  users can interpret 100% as done during lengthy conversion.
- **Resolution/phase/tests:** Phase 02, typed stage events, indeterminate processing
  unless measured, terminal 100 only when validated. Test multiple streams, retries,
  playlist indices, slow processing, unknown totals and cancellation transitions.

## 18 — ENG-007: retry reconstructs entire selected batch

- **Evidence/root:** `main_window.py:882-904,1015,1046-1049,694-695` calls
  `start_download` again, rebuilding requests from all checked rows. Completed item
  identity/results are not persisted or supplied as an exclusion.
- **Reproduction/actual:** simulate first child success and second FFmpeg failure;
  choose retry and inspect resulting requests: both selected URLs are scheduled.
  yt-dlp `overwrites=False` / `continuedl=True` may avoid transferring existing
  bytes, so **retransferring every completed file is not proven**. Analysis and
  postprocessing may still repeat and user progress becomes misleading.
- **Expected/impact:** retry failed children with stable prior success records;
  current behavior causes unnecessary reprocessing/scheduling risk and confusion.
- **Resolution/phase/tests:** Phase 02, retry request subset with per-item IDs and
  outputs; Phase 04 persists it. Test partial success, failed conversion, missing
  completed output, changed selection, retries after repair and cancellation.

## 19 — ENG-008: URL boundary only rejects empty strings

- **Evidence/root:** `main_window.py:756-760` checks only empty input, then delegates
  to yt-dlp; `analyzer.py:16-27,95-102` does not normalize/validate scheme or host.
- **Reproduction/actual:** enter nonempty malformed input; it reaches extractor
  rather than a local validation message. Non-YouTube URLs can reach yt-dlp's
  broader extractor behavior. No SSRF, file-read or command-injection exploit is
  established by this fact; upstream has its own URL/protocol checks.
- **Expected/impact:** explicit supported URL policy, structured parsing and clear
  feedback while preserving authorized supported sites. Current boundary is unclear.
- **Resolution/phase/tests:** Phase 02, URL parser/policy shared across UI/engine;
  test Shorts/watch/playlist forms, userinfo, IDN/lookalike hosts, whitespace,
  unsupported schemes, huge inputs and malformed percent-encoding. Security review
  must distinguish local application behavior from network-service threat models.

## 20 — ENG-009: no capacity preflight

- **Evidence/root:** no free-space query or estimate in `downloader.download`,
  conversion planning or UI request setup; `core/errors.py:55-56` classifies an
  already-occurring disk-full exception only (string-pattern dependent).
- **Reproduction/actual:** inspect output/request flow; no disk check runs before
  transfer or conversion. A real disk was not filled for this audit.
- **Expected/impact:** conservative estimate includes download fragments plus
  conversion headroom, warns when known capacity is inadequate, handles runtime
  exhaustion safely. Missing estimate is P2 reliability debt, not proof every download fails.
- **Resolution/phase/tests:** Phase 02; retain Phase 01 file-preservation guarantees
  under ENOSPC. Mock capacity on destination/temp volumes, unknown media size,
  permission errors, network filesystems and mid-conversion exhaustion.

## 21 — ENG-010: fixed audio bitrate

- **Evidence/root:** `core/formats.py:76-82` hardcodes MP3 preferred quality 192;
  `main_window.py:383` labels that choice. DownloadRequest has no bitrate field.
- **Reproduction/actual:** inspect generated audio postprocessor options or select
  MP3 in UI; no alternate bitrate control exists. Other codecs use upstream quality
  `0`, so it is inaccurate to claim all audio formats are fixed to 192 kbps.
- **Expected/impact:** future explicit per-codec quality choices for users who need
  them; current behavior is a documented product constraint, not a critical defect.
- **Resolution/phase/tests:** Phase 06 per owner roadmap; validate supported
  per-codec ranges and distinguish bitrate from source quality and lossless encoding.

## 22 — DEP-003: no independent engine update channel

- **Evidence/root:** `analyzer.py:5,26`, `downloader.py:8,106` import embedded
  Python `yt_dlp`; `YouTubeDownloaderV2.spec:5-6` collects installed yt-dlp/EJS.
  Repair handles FFmpeg/FFprobe/Deno, not Python engine package replacement.
- **Reproduction/actual:** packaged engine is fixed at build time. A developer can
  manually alter their virtualenv package, but packaged users have no independent
  app-managed engine update/rollback. No claim is made that yt-dlp upstream lacks updates.
- **Expected/impact:** securely maintainable engine separate from GUI release cadence;
  extractor breakage currently requires application redistribution or manual setup.
- **Resolution/phase/tests:** Phase 03, see [ADR-001](../architecture/decisions/ADR-001-DOWNLOAD-ENGINE.md).
  Test signed/trusted manifests or recorded trusted digests, explicit update consent,
  version/CLI compatibility, JSON/progress parsing, offline last-known-good operation,
  failed-update rollback and process cancellation. Do not self-modify a frozen Python bundle.

## Additional engine observations for the consolidated audit

- Cancellation after the last progress callback can report success (STAB-002);
  the diagnostic above confirms it without running native subprocesses.
- Conversion deletes a pre-existing `.mp4.old`, beyond the originally named MP4
  sibling risk (DATA-001). Unexpected errors during probing/publishing also lack a
  comprehensive task-owned cleanup transaction.
- Media validation is performed only for COMPATIBLE_MP4 video. BEST_QUALITY,
  ORIGINAL and audio return success on path existence alone (DATA-002 / ENG-002);
  no generalized decoder/stream validity claim is justified by existing tests.
- Error classification in `core/errors.py` is based on message substrings and
  returns raw technical text. Treat structured engine errors and redacted diagnostics
  as later boundaries; see the security audit for privacy-specific work items.
