# Phase 00 technical debt register

Baseline `536e764c06f1493ae9fdc5678dc130338261dcca`, 2026-12-01. Stable IDs below consolidate duplicate candidate symptoms. Source paths are relative to `youtube_downloader/` unless stated. Findings and line numbers describe Phase 00. The [Phase 01 disposition](#phase-01-disposition) records the current status of each implemented item. [Candidate review](DEFECT_CANDIDATE_REVIEW.md) contains the original reproduction evidence, with further findings in the [security](SECURITY_AND_PRIVACY_AUDIT.md), [license](DEPENDENCY_AND_LICENSE_AUDIT.md) and [packaging](PACKAGING_AND_CI_AUDIT.md) audits.

The [Phase 02 disposition](#phase-02-disposition) records the implementation and verification of ENG-003 through ENG-009.

Severity: P0 critical data safety/security/core loss; P1 major reliability/function/compliance; P2 maintainability/UX/distribution; P3 enhancement/hardening. Complexity and regression risk are relative engineering estimates (low/medium/high), not measured work durations. Category is the ID prefix. Each record states evidence/root cause, impact, proposed solution, acceptance/tests, dependencies and phase.

## DATA-001 — Conversion destroys existing sibling/backup

**P0; Confirmed; Phase 01; complexity medium; regression risk high.** `services/compatibility.py:57-60,95-110`. Conversion unlinks pre-existing destination MP4 or `.mp4.old` without ownership, and uses predictable overwrite-enabled temporary output. Synthetic-file tests reproduce lost bytes. Impact: irreversible unrelated media/backup loss. Reserve unique task-owned paths, validate then publish without clobbering; never clean unknown files. Acceptance/tests: sentinel collisions, same suffix, concurrent jobs, symlink/junction aliases, failed probe/rename/cancel preserve all pre-existing bytes and cleanup only owned artifacts. Dependencies: output ownership contract with DATA-002; native filesystem tests still required. Status: open.

## DATA-002 — Completion path can be stale or temporary

**P1; Confirmed; Phase 01; complexity medium; risk high.** `services/downloader.py:113-115,184-227`. Raw candidate precedes final extension; arbitrary same-ID mtime fallback; rejected `.part` returned as final fallback and caller only checks existence. Impact: wrong file, incomplete media or stale output reported successful. Use explicit final events/task artifact ownership and stream/size checks; explicitly distinguish reuse. Acceptance/tests: source+final coexistence, `.part`, `.ytdl`, fragments, sidecars, zero-byte and stale same-ID files cannot masquerade as completed output, for audio/all profiles. Dependencies: DATA-001, ENG-002. Status: open.

## ENG-001 — Empty batch falsely completed

**P1; Confirmed batch behavior; Phase 01; complexity low; risk medium.** `core/results.py:26-44`, `ui/workers.py:42-56`, `ui/main_window.py:955-982`. No success required for COMPLETED, so pre-cancel emits an empty successful summary. Raw empty extractor result with no output is correctly rejected and is not an additional defect. Carry planned count/cancel intent; require successful verified outcomes. Acceptance/tests: empty/pre-cancel/between-item cancel/mixed outcomes never produce false completion. Dependencies: STAB-002/004 terminal event contract. Status: open.

## ENG-002 — Video validation accepts absent video

**P1; Confirmed predicate; Phase 01; complexity medium; risk medium.** `services/media_probe.py:18-23,62-70`, `compatibility.py:60`. Missing codecs treated as acceptable, optional maps and substring container check do not establish video presence. Impact: audio-only/no-stream result passes video check. Require media-type-aware stream validation, dimensions/duration policy and exact container interpretation. Acceptance/tests: audio-only, missing streams, cover-art-only, invalid dimensions, corruption and valid silent video; tiny native FFprobe fixtures. Dependencies: DATA-002; distinguish metadata validation from full decode. Status: open.

## STAB-001 — UI operation re-entry loses ownership

**P1; Confirmed source/mock; Phase 01; complexity medium; risk high.** `ui/main_window.py:326,756-783,785-829,860-935,1057-1059`. Return signal bypasses disabled button; no centralized operation guard; cleanup unconditionally clears references. Analysis may also run during download, then re-enable Download, admitting shared-backend concurrency; dependency refresh can replace converter ownership. Impact: stale metadata/results, duplicate work, inconsistent cancellation/thread ownership. Gate all operations and token-check completion/cleanup. Acceptance/tests: repeated Enter, out-of-order completion, analysis while downloading/repairing, second Download and stale thread cleanup rejected/ignored; native queued-signal test. Dependencies: STAB-002/004. Status: open.

## STAB-002 — Incomplete cancellation and shutdown contract

**P1; Confirmed implementation gaps; native stress not verified; Phase 01; complexity high; risk high.** `ui/main_window.py` has no closeEvent/aboutToQuit coordination; `services/compatibility.py:38-42,74-79` terminates only known process, waits unbounded; `downloader.py:68-69,118-123` lacks final universal cancel check. Mock late cancellation still returns success. Impact: Qt abort/orphan processing risk and misleading status. Own all workers/descendants; defer close, bounded cooperative cancel/terminate/wait/kill/reap. Acceptance/tests: every active phase, pre-start/late/repeated cancel, blocked fake process and native Windows/Linux process trees settle exactly once and leave no owned work. Dependencies: STAB-001/004, future engine adapter. Status: open.

## STAB-003 — Setup exceptions escape result boundary

**P1; Confirmed; Phase 01; complexity low; risk medium.** `services/downloader.py:59-60,101-103`. Discovery/mkdir/options occur before try. Synthetic invalid parent escapes OSError. Impact: common permission/offline-drive failures can strand operation. Put all task setup within classified error boundary, preserve diagnostic detail safely. Acceptance/tests: mkdir permission/file parent/disconnected path/discovery/options/callback faults produce a terminal failed result and cleanup. Dependencies: STAB-004. Status: open.

## STAB-004 — Download worker lacks terminal failure guarantee

**P1; Confirmed; Phase 01; complexity medium; risk medium.** `ui/workers.py:41-56`. Unlike other workers, no catch/finally or failed signal; an unexpected backend exception prevents finished/quit wiring. Direct mocked run confirms no terminal emission. Impact: stuck UI/QThread event loop. Define exactly-one terminal event and finally cleanup independent of backend guarantees. Acceptance/tests: injected setup/backend/progress exception/cancel invokes terminal once and actual QThread ends; cleanup never touches a newer operation. Dependencies: STAB-002/003. Status: open.

## DEP-001 — Nontransactional repair replaces before validation

**P1; Confirmed; Phase 03, recommended early Phase 01 safety decision; complexity high; risk high.** `services/dependency_repair.py:110-114,144-146,226-230`. Atomic copy applies to one file, then validation runs; FFmpeg/FFprobe are independent copies; no prior generation/rollback. Synthetic invalid replacement and second-copy failure reproduce broken/mixed state. Impact: repair can destroy a working component installation. Stage/probe complete immutable version sets, activate manifest atomically, retain last good and recovery journal. Acceptance/tests: all failure/interruption/locked-file/architecture/activation points retain prior usable pair. Dependencies: SEC-001/005, ADR engine transaction. Status: open; owner recommendation to advance minimal safety work recorded separately, roadmap not silently changed.

## ENG-003 — Analysis ignores selected authentication

**P1; Confirmed options; live restricted media not verified; Phase 02; complexity medium; risk medium.** `services/analyzer.py:83-92`, `downloader.py:140-185`, `ui/main_window.py:900`. Cookie choice exists only on download requests. Impact: authorized content cannot be analyzed consistently. Immutable shared consent/session config for metadata/detail/download with same runtime paths; never persist cookie values. Acceptance/tests: explicit browser choice/None passed consistently, failed auth redacted, playlist detail shares choice; fixtures only. Dependencies: STAB-001, SEC-003. Status: open; candidates10/11 consolidated.

## ENG-004 — First playlist item determines analysis viability

**P1; Confirmed; Phase 02; complexity medium; risk medium.** `services/analyzer.py:32-50,62-65`. First truthy entry fully extracted once; failure aborts, later capabilities absent from menu. Impact: usable playlists fail or higher later quality not selectable. Bounded accessible representative scan with per-item policy/warnings; avoid unbounded network amplification. Acceptance/tests: first None versus truthy unavailable, heterogenous heights/HDR/FPS, all unavailable, large list, scan limit and shared auth. Dependencies: ENG-003/005. Status: open; candidates12/13 consolidated.

## ENG-005 — Quality/profile semantics lose capability fidelity

**P2; Confirmed grouping/profile behavior, partially confirmed exact-resolution claim; Phase 02; complexity medium; risk high.** `core/formats.py:14-67`, `core/models.py:30-45`. Independent maxFPS/anyHDR aggregation invents combinations; BEST/ORIGINAL share selector; compatible profile intentionally prefers lower AVC before higher VP9 under an explicit “up to” ceiling. Impact: misleading capability/duplicate profile expectations. Define selectable tuples and fallback policy with actual selected output explanation; do not silently promise exact height. Acceptance/tests: disjoint HDR30/SDR60 never shown as HDR60; actual fixture selector outcomes across codecs/heights; distinguish profiles or accurately document equivalence. Dependencies: ENG-004, 02 resolver contract. Status: open; candidates14–16 consolidated.

## ENG-006 — Processing progress looks complete

**P2; Confirmed; Phase 02; complexity medium; risk medium.** `services/downloader.py:88-100,121-128`, `ui/main_window.py:937-948`. All processing events use100%; no actual conversion progress. Impact: long processing appears finished/stalled. Separate stage and network fraction; use indeterminate processing until measurable progress exists. Acceptance/tests: hook order and multi-stream progress cannot signal success before validation/terminal result. Dependencies: DATA-002, stage event model. Status: open.

## ENG-007 — Retry rebuilds entire selected batch

**P2; Confirmed scheduling; retransferring every item not established; Phase 02; complexity medium; risk medium.** `ui/main_window.py:886-904,1009-1024,1046-1049`. Retry calls start_download with all checked entries; `continuedl=True`/`overwrites=False` can avoid bytes but not repeated analysis/postprocessing. Impact: duplicate effort or conversion/collision re-entry. Track per-item outcomes and retry failed/interrupted children only, with explicit restart policy. Acceptance/tests: A complete/B failed/C unstarted retry excludes A; preserved partials are protocol-aware. Dependencies: DATA-001, 04 durable child state later. Status: open.

## ENG-008 — URL boundary rejects only empty input

**P2; Confirmed application validation gap; Phase 02; complexity low; risk medium.** `ui/main_window.py:757-760`; analyzer public API receives raw input. Only empty input is rejected; no app-level scheme/host/control/userinfo validation occurs, though upstream may reject later. No shell injection proven (argument arrays used). Define parsing, scheme/host/policy and size validation without needlessly excluding intentional supported extractors. Acceptance/tests: whitespace/control/emptyhost/userinfo/unsupported schemes/option-like input, valid watch/short/playlist and chosen broader-host policy. Dependencies: engine contract, SEC-003 URL redaction. Status: open.

## ENG-009 — No preflight capacity budget

**P2; Confirmed absence; Phase 02; complexity medium; risk low.** `services/downloader.py:54-138`, `compatibility.py:45-112`; no disk_usage check, only English disk-full text classification in errors. Impact: preventable partial downloads/conversion failures; estimates cannot guarantee free space under concurrent activity. Estimate source+merge+conversion staging with safety margin, handle unknown totals and ENOSPC robustly. Acceptance/tests: insufficient/unknown/changing capacity, concurrent reservations, localized OSError and cleanup preserving media. Dependencies: DATA-001/002. Status: open.

## ENG-010 — Audio bitrate is fixed

**P3; Confirmed product constraint; Phase 06; complexity low; risk medium.** `core/formats.py:70-84`, DownloadRequest has no bitrate; MP3 fixed192, others quality0 (not all formats192). Impact: no quality/size choice. Add validated codec-specific audio settings without claiming transcoding improves source fidelity. Acceptance/tests: bitrate/range and lossless formats, persisted option schema, actual tiny output probe. Dependencies: 02 configuration, 06 optional media scope. Status: open.

## DEP-002 — Environment cannot be exactly resolved from declarations

**P2; Confirmed; Phase 03/11; complexity medium; risk medium.** `pyproject.toml:1-17`, requirements files. Unbounded yt-dlp and build/transitive versions, duplicated runtime ranges, no hashes/platform lock; current venv metadata stale and wheel build dependency absent. Impact: fresh installations/builds drift. Establish reviewed supported tuples and platform-resolved hashed runtime/build inventories; do not upgrade blindly. Acceptance/tests: clean isolated Windows/Linux setup and offline artifact provenance, declarations consistency and tuple smoke. Dependencies: ADR/EJS policy, BUILD-002. Status: open; observed Windows snapshot supplied, not a lock.

## DEP-003 — Frozen engine tied to application rebuild

**P2; Confirmed; Phase 03; complexity high; risk high.** `YouTubeDownloaderV2.spec:5-14`, analyzer/downloader import embedded yt_dlp; repair has no engine target. Impact: extraction fixes require desktop distribution. Managed standalone behind EnginePort with secure activation/rollback per ADR. Acceptance/tests: adapter parity, bounded JSON/progress, native cancellation, pinned artifact integrity/offline rollback, independent version change without Qt rebuild. Dependencies: 01/02 contracts, DEP-001, BUILD-001. Status: open.

## SEC-001 — Checksum lacks independently anchored authenticity

**P2; Partially confirmed trust limitation, no compromise reproduced; Phase 03; complexity medium; risk medium.** `services/dependency_repair.py:20-22,158-219`. SHA-256 is enforced but checksum+archive from same HTTPS provider and rolling URLs; no independent signature/version anchor. Impact: provider compromise can replace both; rolling mismatch may safely fail. Use fixed version asset/checksum/signature policy and independently provisioned trusted keys where available. Acceptance/tests: mismatched/tampered/ambiguous/rotating manifests fail closed; signed engine verification and approved FFmpeg/Deno trust policy. Dependencies: DEP-001, no assertion of absent TLS/hash checks. Status: open.

## SEC-002 — Local executable override has no provenance identity

**P2; Confirmed discovery behavior; exploit/ACL unverified; Phase 03; complexity medium; risk medium.** `services/dependencies.py:50-77,107-120`. is_file and returncode0 version probe trust user-local/source/release/PATH candidates; injected local binaries could execute. Local override is intentional, not remote arbitrary-code proof. Restrict managed manifests, verify resolved identity/pair, disclose explicit external overrides and audit reparse/ACL boundaries. Acceptance/tests: spoofed version, mixed path pair, symlink/junction, wrong arch and non-executable; native Windows ACL behavior. Dependencies: DEP-001, trusted-executable contract. Status: open.

## SEC-003 — Raw technical errors lack redaction policy

**P3; Partially confirmed; Phase 09 (shared errors hardened earlier as needed); complexity low; risk low.** `core/errors.py:31-33,67`, `ui/main_window.py:857,1027-1029`. Raw errors retained and displayed locally; no telemetry/log upload or real secret leak found. Impact: future exported diagnostics may contain signed URLs/personal paths. Bounded redaction at presentation/export, retain actionable codes; keep cookies out entirely. Acceptance/tests: synthetic URL query tokens, cookie-like strings, local paths and control characters removed before log/export, no network export default. Dependencies: ENG-003, 09 diagnostics. Status: open; theoretical exposure scope explicit.

## SEC-004 — Thumbnail cap occurs after allocation

**P2; Confirmed; Phase 02/10; complexity low; risk low.** `services/thumbnail.py:10-13`. requests buffers response then checks8MiB, and image decode has no explicit dimensions bound. Impact: extractor-controlled oversized image consumes memory. Stream with byte/time/dimension caps and validated HTTP policy; no intrusive external test. Acceptance/tests: mocked chunked oversize/decompression dimensions/redirect/timeouts do not exceed configured buffers or block UI. Dependencies: ENG-008, worker cleanup. Status: open.

## SEC-005 — Component archives lack resource/member bounds

**P2; Partially confirmed hardening gap; Phase 03; complexity medium; risk medium.** `services/dependency_repair.py:90-114,135-146,154-177,215-223`. Unbounded download/expanded archive and first recursive matching basename, no complete member allowlist/duplicate policy. Standard zipfile sanitization means generic Zip Slip is not confirmed. Impact: trusted-source failure/compromise can exhaust disk or select unexpected duplicate executable. Bound compressed/expanded sizes/member count, deterministic expected members, canonical containment and no-link policy. Acceptance/tests: archive bomb metadata, duplicate names, traversal/drive names/symlink attributes rejected or safely normalized under explicit policy, interruption cleanup. Dependencies: SEC-001, DEP-001. Status: open.

## ARCH-001 — UI orchestration and synchronous dependency checks

**P2; Confirmed source; measured GUI stall not verified; Phase 01 lifecycle then 07 separation; complexity medium; risk high.** `ui/main_window.py:257-1063,568-580,864`, dependencies `107-113`. Window owns business orchestration and serial executable probes (each up to5s). Impact: reentry bugs, slow UI startup/rechecks and difficult tests. Extract only tested use cases/operation state first; run bounded health checks away from GUI; modular pages later. Acceptance/tests: fake delayed health does not stall event loop, stale completion ignored, no core/engine Qt imports and UI parity preserved. Dependencies: STAB-001/004, 02 interfaces. Status: open.

## UI-001 — Current styling/accessibility differs from selected V3 design

**P2; Confirmed static design mismatch; native accessibility unverified; Phase 07/08; complexity medium; risk medium.** `ui/main_window.py:41-214,285-502`; saturated blue/dark surfaces and16px card radii, one Turkish dark interface, no Light/System/localization. Impact: selected V3 design/accessibility goals not met; this is planned migration, not a broken V2 feature. Apply documented neutral tokens/focus/spacing and modular pages only in designated phases. Acceptance/tests: contrast calculations, keyboard/screen reader/native focus, long text and100/150/200% scale, light/dark/system and EN/TR. Dependencies: 07 UI then08 themes/localization. Status: open.

## TEST-001 — Safety and platform coverage gaps

**P2; Confirmed; incremental 01–10; complexity medium; risk low.** Baseline eight test files33 cases lack integrated engine/UI/update/shutdown tests; Windows-only test early-returns elsewhere. Impact: false confidence in unexecuted native paths. Maintain fixture unit tests plus bounded real subprocess/media/Qt tests, mark platform skips explicitly; coverage optional only when justified. Acceptance/tests: future native Windows/Linux matrix, meaningful critical-regression contracts, exact collected/skipped reports; no characterization pass called a safety fix. Dependencies: phase-specific contracts. Status: partially characterized by21 Phase00 tests, native gaps remain open.

## BUILD-001 — Published artifact third-party compliance unresolved

**P1; Confirmed inventory/notice gap, legal disposition unresolved; Phase 11 and before any interim redistribution; complexity medium; risk medium.** Spec collects modules into one-file EXE; existing EXE digest matches v2.0.2 release. Read-only archive shows GPL2+ mutagen and Qt6VirtualKeyboard (GPLv3/commercial module), but release notices omit much of Python/Qt/transitives. Impact: cannot claim redistribution obligations fulfilled; MIT project license does not cover all bundle. Inventory exact binary/license alternatives, determine applicable Qt license, narrow unintended collection only via reviewed later change, supply notices/source/relink requirements as applicable. Acceptance/tests: artifact SBOM/notice completeness and documented legal review; no license change in Phase00. Dependencies: DEP-003 choice affects payload; upstream sources/license details in audit. Status: open, blocks new publication certification.

## BUILD-002 — Release build provenance/integrity not reproducible

**P2; Confirmed; Phase 11; complexity medium; risk medium.** `build_release_windows.ps1:6-50`, spec one-file/upx; ranged pip install, no checked-in lock/SBOM/build provenance/signature generation. GitHub asset has a digest but script creates no checksum manifest. Impact: rebuilt artifacts drift and trust/reproduction difficult. Pin reviewed build inputs, record toolchain/license inventory, generate digests/provenance and review one-dir versus one-file/UPX. Acceptance/tests: two clean builds with differences explained, artifact digest/manifest validation and native packaged smoke. Dependencies: DEP-002, BUILD-001. Status: open; build deliberately not run.

## BUILD-003 — No CI or verified Linux packaging

**P2; Confirmed absence of workflows; Linux packaging not verified; Phase 10/11; complexity medium; risk medium.** No `.github` current/history path, live API0 workflows/runs; Windows-only release script/spec and no Linux recipe/artifact evidence. Impact: no automated quality gate or proven Linux distribution despite shared source. Review minimal non-release matrix separately; later platform-native builds and least-privilege, scoped release triggers. Acceptance/tests: PR-only test job; no branch push releases; native Linux plugin/discovery/build/install smoke and Windows artifact validation. Dependencies: TEST-001, BUILD-002; owner approval before CI behavior changes. Status: open.

## DOC-001 — Feature claims lacked evidence and baseline context

**P2; Confirmed baseline gap; Phase 00/11; complexity low; risk low.** README feature list claims output verification/retry/cancel/Deno support without scope/limitations; third-party doc external tools only. Impact: user/reviewer assumes unsupported guarantees. Add audit navigation, tested environment, reproducible commands, qualified defect/roadmap and distribution notices. Acceptance/tests: links resolve; source references and commands match evidence; release docs regenerated from verified artifacts. Dependencies: relevant open defects/BUILD-001. Status: audit documentation and README navigation addressed in00; runtime claims/release-specific notices remain open until fixes/release review.

## Priority accounting and handoff

31 unique findings: **1 P0, 11 P1, 17 P2, 2 P3**. This includes source-confirmed gaps and explicitly partial/theoretical hardening items; counts are severity assignments, not31 proven exploited defects. No known data-loss behavior is repaired in this phase.

Phase01 order: (1) DATA-001 ownership/collision policy; (2) DATA-002 + ENG-002 authoritative validated output; (3) STAB-003 + STAB-004 guaranteed task termination; (4) STAB-001 operation identity/reentry; (5) STAB-002 bounded cancellation/shutdown and ENG-001 empty outcomes. Add native tiny media/process tests once contracts are clear. Decide separately whether to advance DEP-001 minimal repair safety; do not silently implement03 or change owner roadmap.

## Phase 01 disposition

The original severity and verification below refer to the audited pre-fix source. Status reflects implementation and Windows evidence for Phase 01. Linux remains unverified. Evidence is indexed in the [test report](../reports/PHASE_01_TEST_REPORT.md), [test migration](../reports/PHASE_01_TEST_MIGRATION.md), [file lifecycle](../architecture/FILE_ARTIFACT_OWNERSHIP.md) and [operation lifecycle](../architecture/OPERATION_LIFECYCLE.md).

| ID and original finding | Phase 01 status | Implementation and evidence | Residual risk or further work |
| --- | --- | --- | --- |
| DATA-001 · P0 confirmed. Converter unlinked existing sibling/backup paths. | Resolved on tested Windows | `artifacts.AttemptArtifacts` tracks private file identity. `CompatibilityService` writes unique output and `publish` uses no-clobber promotion. Native MP4, backup, Unicode, same-name race and link tests preserve exact sentinel bytes. | Unsupported filesystems fail closed. Verify Linux filesystems and additional junction/storage combinations. |
| DATA-002 · P1 confirmed. Shared-folder guesses admitted stale and partial data. | Resolved on tested Windows | `YtDlpBackend.download` captures the sole `after_move` path, confines it to its attempt, probes it and publishes it. Native loopback MP4, audio extraction and separate-stream merging verify actual engine integration. | Fresh retry starts a new attempt. Phase 02 can add authoritative partial reuse without inferring ownership. |
| ENG-002 · P1 confirmed predicate. MP4 demuxer check accepted absent video. | Resolved on tested Windows | `MediaProbeService.probe` and `ProbeResult.validate_request` enforce real stream, dimensions, audio properties and profile constraints. Native fixtures cover valid, audio-only, cover art, silent video, malformed, truncated, still-image and incompatible inputs. | FFprobe verifies metadata and sample layout as reported by its demuxer. Full decoding and Linux verification remain separate. |
| STAB-003 · P1 confirmed. Setup escaped the backend exception boundary. | Resolved | `YtDlpBackend.download` guards discovery, path creation, options, hooks, probe, conversion and publication. Workers and UI thread construction route exceptions to failed outcomes. `core.errors` redacts sensitive URL and credential fields. Fault injection and Qt tests cover failures and recovery. | Existing heuristic error categories remain for upstream engine messages. Phase 02 owns richer classification. |
| STAB-004 · P1 confirmed. An unexpected backend error prevented terminal emission. | Resolved on tested Windows | `ui.workers` emits one typed result per run; `MainWindow` retains ownership until native QThread completion and has a fallback for absent terminal delivery. QSignalSpy and real Qt event-loop tests exercise exceptions and finish ordering. | Native Linux and packaged event-loop verification are pending. |
| STAB-001 · P1 confirmed. Conflicting entry points bypassed button state and old cleanup could clear new state. | Resolved on tested Windows | MainWindow gates analysis, download and repair through one active operation identifier. Queued slots verify identity and cleanup verifies the thread sender. Real Qt tests exercise Enter, conflicting actions, stale delivery and thread reuse. | The guard governs a window instance. Cross-process component coordination remains part of Phase 03. |
| STAB-002 · P1 confirmed contract gaps. Active-work shutdown and late hook cancellation were unsafe. | Partially resolved | `CancellationToken`, `run_owned`, engine checkpoints and deferred close protect committed artifacts and reap direct children. Native Windows synthetic Python/FFmpeg process tests and real Qt deferred-close tests verify current ownership. | Embedded yt-dlp calls may stay busy until they reach a checkpoint. Phase 03 owns engine process-tree control. Linux and forced OS termination remain unverified. |
| ENG-001 · P1 confirmed for empty batch. No successful output was required. | Resolved | `summarize_results` requires a committed validated path and returns failure for no tasks. `DownloadWorker` records cancelled unstarted items and the window presents partial counts. Batch matrix and Qt worker tests cover empty, failure, cancel and late cancel. | Phase 02 retains selective retry and durable attempt/reuse policy. |
| DEP-001 · P1 confirmed. Repair published before validation without rollback. | Partially resolved, authorized safety subset | `DependencyRepairService` stages and verifies each requested binary, validates the pair, retains original backups and rolls back ordinary activation failures. Synthetic archives and byte sentinels cover validation, interrupted activation, locked destinations and failed rollback. | Fixed-path multi-file activation has a crash window. Retained staging supports manual recovery. Phase 03 owns durable recovery, authenticated provenance and versioned activation. |

## Phase 02 disposition

The statuses below apply to the embedded engine and the targeted Windows evidence. See the [engine policy](../architecture/DOWNLOAD_ENGINE_POLICY.md), [implementation report](../reports/PHASE_02_IMPLEMENTATION_REPORT.md) and [test report](../reports/PHASE_02_TEST_REPORT.md).

| ID | Phase 02 status | Implementation and evidence | Verification limits |
| --- | --- | --- | --- |
| ENG-003 | Implemented, verified with synthetic inputs | Analysis, playlist detail and download share immutable runtime and authentication configuration. Qt tests check consent changes and preservation of the original retry configuration. Redaction tests use synthetic credentials. | Actual browser authentication, restricted media and Deno/EJS challenges remain unverified. |
| ENG-004 | Implemented, verified with playlist fixtures | Stable rows preserve original positions, duplicates and availability. Bounded sampling covers later accessible entries and labels sampled quality separately from individual format resolution. | Live playlist availability and extractor output remain unverified. |
| ENG-005 | Implemented, verified with format fixtures and local media | Resolution, FPS, HDR, codec and container stay associated with their source combinations. Exact requests and ceilings have explicit fallback rules. FFprobe verifies output, and Qt reports source and result details. | Native local fixtures cover representative media. Live selection and full media decode remain unverified. |
| ENG-006 | Implemented, verified with hook replay, Qt and local FFmpeg | Progress shows the active item and stream. Transfer metrics, processing and validation have separate stages. Owned FFmpeg supplies time-based conversion progress. Completion follows validated publication. | Opaque engine stages remain indeterminate. |
| ENG-007 | Implemented within the session, verified with Qt and native loopback | Failed items and explicitly selected cancelled items retry in original order. Committed results and original configuration survive retry. Stale attempts are rejected and missing outputs are reported. Eligible HTTP checkpoints require verified ownership and a matching range and validator. | Other transfers restart from fresh staging. Cross-process recovery belongs to persistent task work. Live YouTube resume remains unverified. |
| ENG-008 | Implemented, verified at the UI and service boundaries | The URL parser keeps video and playlist intent distinct, canonicalizes supported YouTube URLs and rejects malformed or out-of-policy input before extraction. | Verification uses deterministic fixtures and authorized local integration. |
| ENG-009 | Implemented, verified with controlled capacity and fault cases | Same-volume preflight and processing rechecks use available transfer or file sizes and headroom estimates. Storage failures are classified and owner-file sentinels are preserved. | Unknown size limits estimates. Network storage and actual volume exhaustion remain unverified. |

## Phase 03 disposition

| Record | Phase 03 result |
| --- | --- |
| DEP-001 | Managed installation uses immutable whole-component generations, atomic selection, a previous manifest, writer exclusion and offline rollback. Simulated interruption and failure recovery are covered. Power-loss resilience and recovery of pre-existing fixed-path repair backups remain outside this evidence. |
| DEP-002 | Managed releases record exact upstream asset, version and digests. Platform-resolved application/build locks remain Phase 11 work. |
| DEP-003 | Independently updated standalone Windows yt-dlp is available by opt-in. The embedded engine retains flows requiring guarded resume or internal merge/audio processing. |
| SEC-001 | yt-dlp requires the signed checksum manifest and pinned signer. Deno and FFmpeg use publisher release metadata over HTTPS and matched digests. That provider boundary remains a trust dependency. |
| SEC-002 | Managed selection validates owned paths and executable digests before discovery. External PATH and legacy overrides remain explicit in status and retain the environment trust boundary. |
| SEC-005 | Managed archive setup reuses bounded, containment-checked extraction and rejects duplicate selected executable names. |
| STAB-002 | Windows standalone trees use a job assigned before execution. Embedded calls remain cooperative. |
| ARCH-001 | Update, installation and rollback run in the operation worker. Existing startup and preflight version probes remain synchronous and bounded. |

See the [Phase 03 implementation report](../reports/PHASE_03_IMPLEMENTATION_REPORT.md) for evidence and deployment limits.

## Phase 04 disposition

- ENG-007 now has persistent task and child identity, explicit retry and restart reconciliation for committed outputs. HTTP checkpoint reuse remains session-only and protocol-dependent.
- STAB-001 and STAB-002 extend to the queue through the Qt registry, cross-instance desktop execution lease and existing cancellation boundary. The scheduler runs one task and child at a time.
- DATA-002 queue recovery accepts only the exact no-clobber destination with the recorded ownership and byte identity. An unresolved intent blocks retry. Queue removal preserves all media.
- Phase 03 regression coverage limitations remain tracked for Phase 10. See the [Phase 04 implementation report](../reports/PHASE_04_IMPLEMENTATION_REPORT.md).

## Phase 05 disposition

- DATA-002 now extends to historical success. New completed records require the established publication proof. Availability changes leave historical outcomes intact.
- ENG-007 retains separate item outcomes for playlist repeats, cancellations and retries. Replay keys protect against repeated recovery and restore of deleted history metadata.
- The version 2 migration separates history retention from state, queue recovery and owned files. Engine, platform and packaging limitations from earlier phases remain tracked. See the [Phase 05 report](../reports/PHASE_05_IMPLEMENTATION_REPORT.md).

## Phase 06 disposition

- ENG-010 adds codec-specific target bitrates for MP3, AAC/M4A and Opus. Existing defaults and lossless WAV/FLAC behavior are preserved. FFprobe evidence describes measured audio properties separately from requested settings.
- DATA-002 extends to a primary output and requested sidecars. Recovery requires the recorded identity and bytes for every member. Version 3 preserves earlier history and records companion references for new bundles. See the [Phase 06 report](../reports/PHASE_06_IMPLEMENTATION_REPORT.md).

## Phase 07 disposition

- UI-001 adopts the Modern Utilitarian shell and session-only dark/light previews. Targeted Qt checks and native Windows captures cover navigation, focus, readable colors and compact layouts. Linux, screen-reader and system accessibility settings remain unverified. Phase 08 owns persistent appearance and localization.
- ARCH-001 now has reusable pages and shared activity feedback. Component version probes and file-opening checks run in workers. MainWindow retains orchestration, the operation registry and request snapshots. See the [Phase 07 report](../reports/PHASE_07_IMPLEMENTATION_REPORT.md).

## Phase 08 disposition

- UI-001 now uses persistent theme and language preferences, a Turkish/English desktop catalog and Qt appearance detection. The selected modes apply while work continues. Windows layout and scope limits are recorded in the [Phase 08 report](../reports/PHASE_08_IMPLEMENTATION_REPORT.md).
- Download defaults and geometry use a dedicated versioned INI group. Unsupported settings schemas remain intact and fall back to safe defaults. Queue, history and media retention keep their existing ownership.

## Phase 09 disposition

- SEC-003 is addressed for Phase 09 logs and copied diagnostics. Logs accept operation names, lifecycle events and classified codes. The summary uses allowlisted fields and version tokens. Activity details still use the existing local presentation and redaction policy. Phase 10 retains the wider error-surface review.
- STAB-002 covers hiding with work in flight, restoring after tray loss and explicit exit through the operation registry. Targeted Qt cases cover active work and a Windows session verifies idle hide, restore and exit.
- UI-001 adds an opt-in clipboard and tray policy, validated desktop input, app-local keyboard actions and bilingual aggregate notifications. Native toast display, cross-app drag and drop, and Linux desktop coverage remain open. See the [Phase 09 report](../reports/PHASE_09_IMPLEMENTATION_REPORT.md).

## Phase 10 disposition

- SEC-004 now enforces the thumbnail response limit as bytes arrive. Cancellation and response closure remain covered. The display still uses Qt's image decoder, which belongs in the final platform dependency review.
- STAB-001 and STAB-002 retain thread ownership until native completion. The registry can settle a stored result if queued completion delivery is missing. App style setup avoids resetting the active Fusion style on repeated initialization.
- DEP-001 and DEP-003 use the same manifest authority for managed generations. Native FFmpeg installation now probes in the candidate's permanent directory before manifest activation, avoiding the Windows rename failure after probing. Live Windows component checks, rollback and engine evidence are in the Phase 10 report.
- DEP-002 and BUILD-001 remain release gates. Reviewed minimum versions address the advisories listed in the report. The internal candidate preceded these corrections and includes Qt Virtual Keyboard and Mutagen. An exact artifact and license inventory, source obligations, icon provenance and fresh patched Windows and Linux verification are pending.
- BUILD-003 remains open for native Linux evidence. The bounded Windows smoke and controlled process interruptions leave physical theme/input, network-volume and power-loss checks open. See the [Phase 10 report](../reports/PHASE_10_QA_AND_RELEASE_READINESS_REPORT.md).
