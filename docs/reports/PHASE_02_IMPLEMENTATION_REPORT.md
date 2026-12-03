# Phase 02 implementation report

The branch `feature/v3-development` started at `795bf499eb6f6490614d530bcfa91acec5324257`, the accepted Phase 01 commit. The local and remote `main` and `checkpoint/pre-v3` started at `536e764c06f1493ae9fdc5678dc130338261dcca`. Phase 01 is an ancestor of the working branch. The starting owner archive SHA-256 was `acf30fa617a9c9210b65315dec99af91a58ba56ce1aa6ccb2b90e47bd196fe52`.

Phase 02 addresses ENG-003 through ENG-009 using the existing Python/PySide6 application and embedded yt-dlp. The unchanged production version is 2.0.2. The [test report](PHASE_02_TEST_REPORT.md) distinguishes selected Phase 02 verification from the historical Phase 01 full run.

## Configuration and URL interpretation

`services.engine_config` supplies the same immutable browser selection, runtime paths and common network settings to `services.analyzer` and `services.downloader`. Analysis uses flat playlist metadata or detail options as appropriate. Download supplies its own transfer and postprocessing hooks. The UI requires fresh analysis if the browser selector changes. Each operation receives a fresh options dictionary. No browser is selected by default. Shared diagnostics redact URL and credential strings before presentation.

`core.urls.normalize_youtube_url` accepts HTTP(S) YouTube watch, short, Shorts, explicit playlist and supported live paths on an exact host allowlist. It emits canonical HTTPS, retains supported video/list and timing parameters and rejects credentials, malformed input, unsupported ports and public input targeting non-YouTube hosts, including private addresses. A `watch` or short URL with `list` context is still a video request. Only `/playlist?list=…` establishes list intent. An item backend rejects a direct playlist request. Native loopback tests inject a confined URL policy at service construction. The production path always uses the public policy.

## Playlist capability discovery and selection

`services.analyzer` retains the original playlist positions, including unavailable and duplicate entries. Availability and capability evidence are separate. It chooses up to six distinct eligible IDs spaced across the playlist, preserves the other rows and continues when a sample fails. The UI labels the resulting quality choices as observed samples. Each download or retry resolves its own formats from fresh extraction.

`core.formats` and `core.models` expose genuine combinations of resolution, frame rate, dynamic range, codecs, container and audio availability. Best Quality ranks fidelity. Original prefers an already muxed source at equivalent quality. Compatible MP4 can convert higher-resolution SDR and prefers compatible streams among equivalent choices. The compatibility transcode declines known HDR that would need tone mapping. Audio profiles keep their existing codecs and conversion settings. A resolution ceiling is inclusive. An exact choice requires its known source attributes and can use an alternate only with explicit opt-in and at or below the ceiling. The result reports source, reason for fallback, processing and verified output separately. `services.media_probe` enforces the actual ceiling, exact height and any provable exact FPS or transfer-family contradiction. Stream probing also enforces audio when selection established a soundtrack.

## Transfer stages and item retries

`core.progress`, `services.downloader`, `services.compatibility` and `services.processes` report active-transfer bytes and known or estimated totals, stream identity, speed and ETA. Merge, conversion and validation have individual stages. Opaque stages are indeterminate. Owned FFmpeg conversion can report processed timestamp against available media duration. Item completion follows authoritative `after_move`, FFprobe and cancellation-guarded no-clobber publication. Qt shows transfer progress and playlist item progress separately and rejects events from obsolete operation IDs.

`core.batch`, `ui.workers` and `ui.main_window` retain ordered item results in the active batch. Separate actions retry failed and cancelled items using the original browser selection, folder and quality request. Duplicate playlist rows have distinct logical keys. A missing committed output is reported and the original result retained. A retry cannot take the window while another operation owns it.

## Resume and storage

`services.recovery` can resume an interrupted, unauthenticated, unfragmented direct transfer through yt-dlp. It uses a bounded in-memory checkpoint table and only an owned `.part` prefix up to 64 MiB. A fresh extraction must resolve the same request and representation. The backend takes a sole claim, verifies identity and digest, and makes an exclusive copy into its new staging directory. The server must honor the exact offset with `If-Range`, a strong ETag and a matching 206 response. Unsupported or changed representations use new staging for a full transfer. Merges, fragment streams, active live streams, browser-cookie sessions and oversized or unverifiable prefixes use a fresh attempt. Conversion and extraction restart from the beginning. Committed output is outside the transfer recovery path.

`services.capacity` checks volume identity and current free space before transfer, processing and publication. Estimates account for simultaneous stream files, new processing output, margin and already allocated reusable prefix bytes. Unknown remote size is allowed with local space available. `core.errors` maps typed ENOSPC, quota, Windows disk-full and equivalent upstream diagnostics to a disk-space result. Failure evidence and recoverable owned artifacts are retained under the existing ownership contract.

## Disposition and evidence limits

| Record | Disposition | Current evidence boundary |
| --- | --- | --- |
| ENG-003 | Implemented | Explicit shared settings and redaction verified using synthetic options. Live browser cookies and YouTube authentication remain unverified. |
| ENG-004 | Implemented | Synthetic lists cover unavailable entries, duplicates, sample failures and per-item resolution. |
| ENG-005 | Implemented | Deterministic format selection and native FFprobe/FFmpeg fixtures cover requested, selected and actual quality. Some output HDR features cannot be inferred from transfer metadata alone. |
| ENG-006 | Implemented | Hook replay, offscreen Qt and native conversion verify typed progress and publication semantics. Opaque engine processing is indeterminate. |
| ENG-007 | Implemented within supported scope | Qt selective retry and native interrupted HTTP transfer verify ownership, suffix validation and safe restart. Checkpoints are session-only and exact-resource matching can make CDN URLs ineligible. |
| ENG-008 | Implemented | Supported URL, intent and rejection cases use deterministic inputs. |
| ENG-009 | Implemented | Capacity and write faults are injected. Small native artifacts exercise the normal path. Headroom estimates cannot reserve disk space or guarantee encoded size. |

**Phase result: PASS WITH LIMITATIONS.** The [test report](PHASE_02_TEST_REPORT.md) records the selected Windows checks. Linux, packaged execution, real YouTube and browser authentication, live Deno/EJS, network storage, whole-media decode integrity and abrupt shutdown remain unverified. yt-dlp extraction and internal postprocessors are still cooperative cancellation boundaries. Cancellation of app-owned FFmpeg and FFprobe follows the existing child-process ownership rules.

## Phase 03 handoff

Use the current engine policy and native fixtures as the parity contract for a standalone yt-dlp adapter. Carry typed configuration, per-item format intent, redaction, staged progress, selective retry and authoritative finalization across the adapter boundary. Define independent executable updates and Deno/EJS discovery, with component provenance and integrity checks. Add a durable repair record and versioned component generations, then specify adapter process ownership, termination and reaping before migrating live execution. Session download recovery remains separate from future persistent queue recovery. Phase 03 implementation remains pending.

See the [download engine policy](../architecture/DOWNLOAD_ENGINE_POLICY.md), [artifact ownership](../architecture/FILE_ARTIFACT_OWNERSHIP.md) and [operation lifecycle](../architecture/OPERATION_LIFECYCLE.md) for operational details.
