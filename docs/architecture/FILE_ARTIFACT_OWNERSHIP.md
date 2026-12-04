# File artifact ownership and finalization

Phase 01 implementation, 2026-12-02. Applies to
`services/artifacts.py`, `downloader.py`, `compatibility.py` and `media_probe.py`.
The historical Phase 00 evidence remains unchanged: the old converter deleted an
existing sibling MP4 or `.mp4.old`, and the old resolver could return a stale or
temporary file. This document describes the corrected contract.

## Ownership categories

| Category | Established by | Allowed operations |
|---|---|---|
| Pre-existing user input/output/backup | Exists outside the new attempt namespace | Read explicitly supplied converter input; never delete, replace, adopt as a successful download, or infer ownership from its name. |
| Private attempt directory | `tempfile.mkdtemp` inside selected output directory; recorded device/inode identity | Hold this attempt's transfer, postprocessor and converted files. Same filesystem permits atomic no-clobber publication. |
| Reported intermediate | Explicit yt-dlp finished-transfer or selected-download record; regular file directly inside the identity-checked private directory | Record exact path and device/inode for later cleanup. This is not a completion record. |
| Authoritative completed file | Custom postprocessor registered through public `add_post_processor(..., when="after_move")`; exactly one final record for the one-item backend call | Require containment, nonempty regular file, no link/alias, non-temporary/non-sidecar name, then probe the requested media contract. |
| Converted file | Unique UUID path inside the attempt, FFmpeg `-n`, successful process and validated output | Eligible for final publication; external source remains user owned. |
| Final artifact | Successful no-clobber publication of the validated file, identical inode/size/mtime | Return absolute path with `DownloadResult.output_validated=True`; cleanup only explicitly recorded private files afterward. |

`AttemptArtifacts.file` is a final-file check; `record_created` records an
intermediate without declaring it complete. The initially empty private namespace
and explicit upstream report establish provenance together. Existing hard-link
aliases are rejected when first adopted. No shared-directory inventory or mtime
heuristic is used to find completed media.

The yt-dlp filename template contains only a basename. The attempt directory is
passed separately, so literal text such as `%(title)s` in an output directory
stays literal. The backend declines paths that yt-dlp would expand or normalize
to another location before starting the transfer. The sole `after_move` report
may adopt a new file identity when an engine fixup replaces the transfer file in
place. This adoption requires the same private directory and link checks.
Subsequent validation and cleanup require the newly recorded identity.

## File lifecycle

```mermaid
flowchart TD
    Start[One accepted item + cancellation token] --> Setup[Check output ancestors / create unique private attempt]
    Setup --> Transfer[yt-dlp writes only private home/temp paths]
    Transfer --> Intermediate[Record specifically reported intermediates]
    Transfer --> FinalRecord[after_move reports authoritative final filepath]
    FinalRecord --> Identity[Require exactly one private nonempty regular artifact]
    Identity --> Probe[FFprobe requested-stream validation]
    Probe --> Compatible{Compatible MP4 conversion needed?}
    Compatible -->|yes| Convert[Unique owned MP4 / FFmpeg -n / validate again]
    Compatible -->|no| Ready[Validated prepared artifact]
    Convert --> Ready
    Ready --> Boundary{token.finalize entry authorizes commit}
    Boundary -->|cancel already accepted| Retain[Cancelled / retain private recovery files]
    Boundary -->|authorized| Publish[Atomic no-clobber hard link or Windows no-replace rename]
    Publish -->|collision| Allocate[Try distinct numbered name]
    Allocate --> Publish
    Publish -->|failure| Fail[Structured failure / retain source and private recovery files]
    Publish -->|success| Committed[Validated final output committed]
    Committed --> Cleanup[Remove only recorded same-identity private files]
    Cleanup --> Result[Completed / absolute verified final path]
    Cleanup -->|cleanup issue| Warning[Completed output retained / record cleanup warning and private staging]
```

## Publication and collision policy

Phase 04 queue jobs add a publication callback inside the existing cancellation boundary. A committed SQLite intent names the exact no-clobber destination and verified file identity before its filesystem publication. Failure to record the intent stops publication. Startup compares the exact destination identity and SHA-256 before promoting a stranded child. Uncertain destinations and private staging remain untouched. See the [task state machine](DOWNLOAD_TASK_STATE_MACHINE.md).

Phase 05 uses the same callback for immediate-download history. It retains the verified size and file stamp from publication along with the probed quality. Ordinary history browsing checks metadata and readability. Recovery of pending intents still requires the exact destination and byte digest. Removing history metadata affects neither the media nor pending finalization evidence.

Phase 06 gives a requested subtitle or thumbnail required-artifact status. Validate and fingerprint the entire set in private staging and choose a common collision-safe basename. Journal every destination before publishing companions first and the primary last. Each file has its own filesystem commit. If publication stops halfway, retain written files and evidence. Recovery requires exact paths, identities and digests for the complete set. Queue and history clearing preserve every published file.

Publication uses `os.link(source, destination, follow_symlinks=False)` on the same
filesystem. Atomic EEXIST behavior handles a destination created after allocation
planning. If the desired name already exists, try `name (1).ext`, `name (2).ext`,
and so on with a finite limit. Existing files, directories and symlink names are
never unlinked to make room. Unicode and spaces are retained.

Windows `os.rename` is the fallback when hard-link creation is unavailable; its
Windows behavior refuses an existing target. POSIX rename is never used as a
fallback because it could replace an existing destination. Unsupported POSIX
filesystems fail closed, preserving the staged source. This is filesystem
publication atomicity, not a promise of power-loss durability, directory fsync,
or transactional rollback of an arbitrary set of outputs.

The final stat is checked against the prepared file's device/inode/size/mtime.
Selected output ancestors and attempt root are checked for symlinks/junctions and
changed directory identities. Cleanup never recursively traverses directories,
links or junctions. A substituted recorded file is not removed. Unknown staging
files remain untouched and prevent removal of the nonempty attempt directory.

These checks protect ordinary accidental collisions and supported filesystem
operations. The desktop process is not a security sandbox against a malicious
process running with the same account and racing every filesystem call. Linux
and Windows network/exFAT filesystem behavior require separate platform evidence.

## Converter and source retention

`CompatibilityService.prepare_universal_mp4` works inside the downloader's attempt
and does not publish. The downloader owns the one finalization boundary.
FFmpeg reads the source and writes a unique private path with `-n`, maps the first
genuine video using `0:V:0` (excluding attached artwork), and preserves optional
audio according to the existing H.264/AAC compatibility policy. Probe validation
precedes publication. A non-MP4 suffix or QuickTime/3GP brand forces remux rather
than treating the shared FFprobe MOV/MP4 demuxer name as proof of MP4.

The direct `ensure_universal_mp4` API preserves its caller-owned input, including
on successful conversion. It publishes a distinct collision-safe MP4. It never
creates or deletes a fixed `.old` backup and never claims source ownership from
the suffix. This deliberately changes the unsafe V2 source-deletion behavior.
The source inside a downloader attempt is eligible for identity-checked cleanup
only after its validated output has been committed.

## Output and FFprobe contract

Transfer hooks and generic postprocessor hooks provide progress and intermediate
records. Neither hook is a final completion signal. The final recorder runs at
yt-dlp's `after_move` stage, after merges/audio conversion and movement. Missing,
empty, external, multiple or intermediate final records produce `invalid_output`.
Image, metadata and subtitle sidecars are rejected. The backend handles one media
item; playlist children each receive a separate attempt/result through the worker.

Every profile, including original/best video and audio, is probed before success:

- Video requires a genuine, non-attached-picture stream, a recognized container,
  supported stream identity and positive dimensions. Still-image demuxers cannot
  satisfy a video request, including a JPEG renamed `.mp4`.
- Audio requires a valid audio codec, positive sample rate and channel count.
  Embedded artwork is ignored as video and remains valid in a legitimate audio file.
- Required audio is inferred from the selected final yt-dlp format contract. A
  genuinely selected silent video is allowed; a selected audio track may not vanish.
- Compatible MP4 requires MP4/H.264 and AAC when audio is present. Requested
  audio formats check their container/codec and output extension. No bitrate or
  advanced selector feature is added in Phase 01.
- Malformed JSON/metadata, absent/empty files, failing probes and missing required
  streams cannot yield success. Missing FFprobe remains a missing-component error;
  metadata/output rejection is a typed invalid-output error. Probe and custom
  conversion processes use the bounded application-owned runner and shared token.

A successful FFprobe query establishes metadata/stream recognition. It does **not**
decode every frame or prove complete download/decode integrity. Duration can be
unavailable for a recognized format; an explicitly nonpositive duration is rejected.
Full decode checks and additional format policies are future work, not implied by
`output_validated`.

## Cancellation, errors and recovery

The exact completion decision boundary is entry to `CancellationToken.finalize`
after validation. A cancellation already accepted at entry prevents publication.
Cancellation accepted after that decision does not undo the authorized commit;
it stops subsequent playlist items. Publication errors still produce failure.
No cancellation check after a committed item can retroactively turn it cancelled.
The token gate does not hold a GUI-blocking lock during filesystem I/O.

Setup, runtime discovery, option construction, extraction, hooks, probing,
conversion and publication run inside the backend's terminal-result exception
boundary. Before-commit failures retain the private attempt for explicit recovery
and never return an intermediate as `output_path`. The error includes a local
recovery location, with URL/credential details redacted by the shared diagnostics.

After a validated output is committed, cleanup or final progress-notification
failure is recorded as a warning in `error_detail`; the committed valid item stays
completed. Unknown cleanup data is not removed just to make the directory empty.
Earlier operation errors are not erased by cleanup because failed attempts are
not cleaned automatically.

**Resume/reuse policy.** yt-dlp retries and fragment retries stay within the
current private attempt. Phase 02 creates a new private directory for each retry
and may copy an independently verified prior prefix there. That prefix must be
owned by the logical item and eligible under the strong-validator and byte-range
checks in [DOWNLOAD_ENGINE_POLICY.md](DOWNLOAD_ENGINE_POLICY.md). The previous
partial is preserved. Failed or cancelled private attempts remain available for
local recovery, and unknown leftovers from successful attempts are retained with
a warning. Successful item results refer only to validated, published media.

## Evidence and limits

- `tests/test_artifact_safety.py`: sentinel preservation, partial/failed conversion,
  race-created destination, concurrent same names, promotion errors, Unicode,
  explicit cleanup/substitution and native Windows symlink/no-clobber operations.
- `tests/test_download_artifacts.py`: authoritative records, stale/external files,
  sidecars/fragments, missing/empty/multiple output, renamed audio/intermediates,
  independent items, setup/hooks/probe/finalization faults and cancellation boundary.
- `tests/test_media_validation.py`: malformed metadata, required-stream/audio cases,
  real synthetic AV/silent/audio/cover-art/MOV/incompatible/empty/truncated/image media.
- Relevant original Phase 00 cases are migrated in place; the old reproductions
  remain available in commit `79feeeaf20f00cddb1d63b0c70c559d7bb9745a3`.

Exact commands and actual counts belong to the Phase 01 test report. Native
Windows evidence is distinct from mocked contracts. No Linux, real browser-cookie,
Deno/EJS challenge, live YouTube or packaged-runtime claim follows from these tests.
Embedded yt-dlp internal subprocess cancellation remains cooperative at exposed
hooks; the app-owned runner's guarantees apply to custom FFmpeg/FFprobe only.
