# Download engine policy

Phase 02 uses the embedded yt-dlp engine. The Qt operation registry owns one active operation. Each selected playlist row has a separate logical item and each transfer uses private staging. The Phase 01 [artifact](FILE_ARTIFACT_OWNERSHIP.md) and [operation](OPERATION_LIFECYCLE.md) contracts still govern publication and shutdown.

Phase 03 adds a managed, opt-in standalone Windows adapter. It uses JSON extraction and direct single-stream transfer events. The selected format still passes through this policy, and the application still owns processing headroom, FFprobe and publication. Routing to the embedded adapter occurs before transfer for merges, opaque processing and existing eligible checkpoints. Direct standalone retries start fresh. See [ADR-001](decisions/ADR-001-DOWNLOAD-ENGINE.md) for component provenance and process ownership.

Phase 04 queue jobs feed the same request, progress, cancellation and verified finalization paths. Persistent child IDs supply the existing in-session recovery key during retry. The queue does not persist HTTP checkpoints or resolved media URLs. See the [task state machine](DOWNLOAD_TASK_STATE_MACHINE.md).

Phase 06 freezes bitrate, subtitle source and language, output mode, thumbnail and metadata choices, the filename template and the rate limit alongside the request. Sidecar and advanced FFmpeg options select the embedded adapter before transfer. Both adapters receive the rate limit for supported media transfers. The backend validates requested outputs before publication. Estimates describe selected-stream sizes and processing headroom. See the [Phase 06 report](../reports/PHASE_06_IMPLEMENTATION_REPORT.md).

```mermaid
flowchart LR
    URL[Validate video or playlist intent] --> Analyze[Analyze with frozen options]
    Analyze --> Items[Ordered rows and sampled capabilities]
    Items --> Select[Resolve each item's formats]
    Select --> Transfer[Owned transfer and size check]
    Transfer --> Process[Merge or convert]
    Process --> Probe[Authoritative final path and FFprobe]
    Probe --> Publish[Cancel gate and no-clobber publication]
    Publish --> Result[Committed item outcome]
```

## Configuration and list sampling

`core.urls` normalizes supported YouTube URLs to HTTPS and retains the video versus list decision. Watch URLs with a list parameter keep video intent. `services.engine_config` supplies common runtime, authentication and network options. Capture the browser selection at analysis and use it for the item requests, including retries. Changing the choice requires fresh analysis. The default leaves browser authentication disabled. Technical details use the shared redactor.

`MediaAnalyzer` retains original row order and stable position keys, including duplicate IDs and rows with incomplete metadata. A flat result can mark an entry unavailable, private, deleted, restricted or unknown. Successful metadata inspection updates evidence for that row. At most six distinct eligible IDs are inspected at evenly spaced positions across the eligible rows. An inaccessible or failed sample does not abort the next sample. The dropdown labels the pooled choices as observed samples rather than availability guarantees. Individual downloads resolve against fresh format metadata.

## Format intent and output contract

`core.formats` keeps actual combinations of height, frame rate, dynamic range, codec, container and audio availability. Missing information stays unknown. Display labels show distinct exact choices and explicit resolution ceilings. The default Best choice has no ceiling. An exact choice requires the specified source attributes. Opt-in fallback chooses within the requested height and includes a reason. Maximum resolution removes candidates above the ceiling and reports when a lower source is used.

Best ranks fidelity, including resolution and frame rate. Original favors an existing audio/video mux at the same relevant quality to avoid needless remuxing. Compatible MP4 prioritizes retaining the highest supported resolution, then prefers compatible source streams among equivalent choices. A convertible higher-resolution SDR source can outrank lower-resolution AVC. A known HDR source that would require the 8-bit compatibility transcode is ineligible, and actual incompatible HDR discovered by FFprobe cannot use that conversion path. The selector prefers a viable soundtrack when possible while allowing an explicit silent source. Requested audio formats retain the existing conversion settings.

The selected items' source tuple and processing decision are separate from the actual stream properties read by FFprobe. FFprobe enforces the requested height contract and Phase 01's required streams. Report actual HDR only when output color metadata supports it. Source height, FPS or dynamic range labels do not substitute for output evidence. The successful path still requires `after_move`, a nonempty owned regular file, FFprobe and no-clobber promotion. See the [yt-dlp format selection reference](https://github.com/yt-dlp/yt-dlp/blob/master/README.md#format-selection).

## Measured progress

`ProgressReporter` uses transfer bytes, exact or estimated totals, stream labels, speed and ETA when present. Stage changes are immediately reported and frequent alike events can be coalesced. A transfer fraction measures the active stream, not the complete item or playlist. Unknown size and opaque yt-dlp postprocessing are indeterminate. Owned compatibility FFmpeg processes expose `-progress` timestamps and use available media duration for a stage fraction. Only the finalized item can emit Completed. The Qt operation ID still rejects obsolete events. See [FFmpeg progress options](https://ffmpeg.org/ffmpeg.html#Main-options).

## Retry and transfer recovery

`core.batch.DownloadBatch` retains ordered item records, validated committed results and immutable requests within the current session. A revision identifies the eligible set for each attempt. Failed items and cancelled items use separate actions. Retries keep the original folder, format policy, browser selection and logical item keys. Two rows with the same video ID keep separate keys. A committed file missing at retry time is surfaced in the UI and its historical result is retained.

`services.recovery.TransferRecovery` keeps at most 128 in-memory retry entries. A backend acquires one attempt at a time and claims the previous entry by item key before extracting again. An eligible checkpoint is an observed nonempty `.part` up to 64 MiB from an unauthenticated, non-live, single direct HTTPS transfer. The initial response must establish a strong ETag, full content length, identity encoding and the same resolved resource. A retry binds the new extraction to the saved media, resolved format, request, destination, URL and headers using digests. Verify the previous attempt, regular-file identity, link count, size and SHA-256 before using an exclusive private copy. Give yt-dlp the resumed response only if `If-Range` yields the expected validator and exact 206 suffix on the same resource. Preserve the earlier partial and use a fresh attempt when identity, range or ownership cannot be established. One rejected range can cause one fresh extraction and restart.

The UI reports resumed or restarted transfers. Browser-cookie jobs, fragmented streams, multi-stream merges, active live feeds, changed resources, missing validators and larger prefixes use fresh staging across attempts. Failed extraction and conversion run again from the beginning. Checkpoint metadata is session-only and no user-supplied destination `.part` participates. See the [artifact ownership rules](FILE_ARTIFACT_OWNERSHIP.md).

## Capacity estimates

`services.capacity.CapacityGuard` checks staging and destination identity and volume, and reads current free space on the same volume. Before transfer, budget known selected-stream sizes, including simultaneous inputs and additional merge, audio or conversion output when indicated. Already allocated verified prefix bytes reduce the remaining transfer estimate only. Recheck before embedded merge, extraction, fixup and remux or conversion stages, before owned FFmpeg compatibility conversion and before publication. Use reported input sizes and regular private file sizes where available. Plan lossless audio headroom using estimated PCM bytes and a compatibility conversion using twice the known source size. Processing estimates include the greater of 1 MiB or 5% as working margin. Same-volume publication links or renames the verified artifact and needs no full media copy.

Partial or missing size information limits the budget. An unknown remote size can proceed with free local space. Estimates cannot reserve a volume or predict final encoded size. Rechecks and ENOSPC, disk-quota and Windows disk-full classification cover later failures. An insufficient-space outcome preserves prior user files and publishes no incomplete artifact.
