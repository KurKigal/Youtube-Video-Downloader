# ADR-001: Independently managed download engine

Date: 2026-12-01. Status: **Accepted and implemented in Phase 03 with an opt-in standalone rollout.**

Baseline: `536e764c06f1493ae9fdc5678dc130338261dcca` (V2.0.2).

## Phase 03 implementation

`engine_adapter.py` supplies embedded and standalone execution. The managed Windows executable is opt-in. JSON metadata uses the same playlist and format policy. The standalone transfer path handles a supported direct stream, disables opaque postprocessing, and uses an explicit JSON `after_move` record. The common backend performs capacity checks, optional owned FFmpeg compatibility conversion, FFprobe and authorized publication. Preserve the embedded path for guarded HTTP resume, merges, fragmented sources and engine-side audio extraction. An opted-in direct retry starts from fresh staging if it has no verified embedded checkpoint. The default stays embedded while this parity boundary remains.

`component_manager.py` resolves exact GitHub release assets and checks expected size and SHA-256. yt-dlp also requires a signed checksum manifest verified against a pinned upstream primary fingerprint. Deno verifies publisher checksum metadata for the Windows executable or archive, as applicable. FFmpeg Windows builds follow the upstream download referral and use GitHub release asset digests. This is provider-channel trust for Deno and FFmpeg. `component_store.py` activates complete private generations through an atomic pointer and retains the previous validated manifest for offline recovery. The Windows engine is started suspended, assigned to a Job Object and then resumed. See the [Phase 03 report](../../reports/PHASE_03_IMPLEMENTATION_REPORT.md).

## Context and verified current behavior

`MediaAnalyzer.analyze/analyze_single` (`services/analyzer.py:16-68`) and
`YtDlpBackend.download` (`services/downloader.py:54-138`) import the Python
`yt_dlp` module and create `YoutubeDL` instances in process. Progress and
postprocessor hooks map dictionaries into `DownloadProgress`. Authentication is
only added by `downloader.py:174-175`; analysis currently cannot receive that
choice. FFmpeg/FFprobe are separate processes; Deno is provided through
`js_runtimes`. This is a combination of embedded engine and external media/JS
tools, not a standalone yt-dlp subprocess integration.

`YouTubeDownloaderV2.spec:5-14` collects `yt_dlp` and `yt_dlp_ejs` into the desktop
executable. Runtime engine replacement is absent (DEP-003). Repair only handles
FFmpeg/FFprobe/Deno; it cannot update the embedded engine. The recorded environment
contains yt-dlp `2026.8.19` and its required EJS `0.8.0`. Research below describes
upstream documentation retrieved on the date above, not proof that the installed
engine supports every future CLI argument.

## Decision

Recommend **B: an independently managed official standalone executable** behind a
small engine interface. Retain the embedded adapter during Phase 01/02; implement
and validate the new adapter and component transactions in Phase 03. Do not call
the embedded module's updater against the application executable, mutate its
bundled packages, or install packages into global Python.

The decisive tradeoff is one explicit process boundary and an additional runtime
payload in exchange for updating/reverting extraction logic independently of Qt
and the desktop release. This recommendation is engineering judgment; operational
parity and licensing are acceptance gates, not already demonstrated properties.

## Options compared

The table is a proposed engineering assessment, except the upstream facts cited
below. A = embedded Python module; B = managed standalone executable;
C = application-managed isolated Python runtime and engine environment.

| Dimension | A: embedded module | B: managed standalone (recommended) | C: isolated Python |
| --- | --- | --- | --- |
| Windows | Current approach; Qt/Python build tied together | Choose verified x64/ARM64 asset; test process-tree ownership and locked files | Ship/maintain compatible interpreter and wheels; Windows environment repair required |
| Linux | Source mode supported in design; package not validated | Select architecture and glibc/musl-compatible asset; package-manager override remains explicit | Match interpreter, libc and wheel ABI; more combinations |
| PyInstaller | Already collected into desktop EXE | Desktop owns adapter; engine stored outside extraction directory | Keep runtime external to desktop bundle; many files |
| Independent updates | Source venv can change; frozen copy requires rebuild | Versioned engine asset can change without rebuilding UI | Replace isolated environment without rebuilding UI |
| Metadata | Native dictionaries; sanitize before persistence | Bounded JSON decode with schema checks | Same native API through a private IPC schema |
| Progress | Existing Python hooks | Framed machine-readable records; handle malformed/unknown fields | Worker process emits private structured records |
| Cancellation | Hook exceptions cooperative; FFmpeg subprocess ownership incomplete | Own process tree, graceful interrupt then bounded termination | Own runtime process and descendants; cooperative IPC plus bounded termination |
| Process lifecycle | Threads share desktop process; harder containment | One runner owns one job tree and pipes | Dedicated interpreter process; extra IPC machinery |
| Authentication | Unify options for analysis/download | Same explicit browser choice on both; pass browser name only, never extracted cookies | Same configuration object via private IPC |
| EJS | Match package version to engine; current spec collects it | Official artifact carries matching EJS; track artifact as one unit | Install matching EJS into isolated environment |
| JS discovery | Current explicit Deno option | Pass validated absolute Deno path | Pass validated path into runner |
| Offline behavior | Installed packages usable; extraction still needs network | Keep last good engine/EJS and Deno locally; no mandatory update contact | Keep last good complete environment |
| Rollback | Requires rebuilding/redeploying desktop or venv | Switch manifest to last validated immutable version | Switch environment pointer; larger retained footprint |
| Update security | In-process package replacement unsafe while loaded | Signed manifest/checksum validation before execution, exclusive lock, staged activation | Wheel/interpreter provenance and resolver supply chain add complexity |
| Size | Smallest incremental payload; Qt already ships Python | Duplicate interpreter/dependencies in standalone increases size | Interpreter plus dependencies and metadata; often many files |
| Maintenance | Simplest today; engine coupled to UI release | Moderate adapter/parser and OS runner complexity | Highest runtime/resolver/IPC and platform complexity |
| Licensing | Enumerate all imported/bundled dependencies | Audit exact upstream executable and notices separately | Enumerate interpreter, wheels, native libraries and IPC runner |
| Automated tests | Mock `YoutubeDL`; current tests sparse at boundary | Fake child executable and fixture records; real pinned-asset smoke later | IPC fixture tests plus interpreter/environment rebuild tests |

## Upstream facts used

Upstream recommends machine-oriented output instead of parsing ordinary stdout.
The CLI supports JSON metadata and configurable progress/output templates. Its
PyInstaller standalone assets have different licensing from the Unlicense Python
wheel: the documented combined executable includes GPLv3+ code. Official checksums
and detached GPG signatures are published. These are artifact facts, not a license
determination for this project's complete distribution.
[yt-dlp README](https://github.com/yt-dlp/yt-dlp/blob/master/README.md).

The upstream EJS guide specifies Deno >=2.3.0, enabled by default, and explicit
runtime paths when discovery is insufficient. Official executables include EJS;
pip installations need a compatible companion package. The installed engine's own
metadata requires exactly EJS `0.8.0`; future updates must inspect their own
requirements. No remote script fetching is needed for the proposed shipped pair.
[EJS setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS).

The current upstream options parser exposes `--ignore-config`, `--no-plugin-dirs`
and `--no-remote-components`. A future adapter must probe its pinned engine's
capabilities and disable ambient configuration/plugin/script loading by default.
[upstream options source](https://raw.githubusercontent.com/yt-dlp/yt-dlp/master/yt_dlp/options.py).

Upstream's updater performs executable-variant detection and `.new`/`.old`
replacement; its logic is not a transaction manager for this desktop application's
FFmpeg/Deno/engine compatibility set. The desktop should own its complete update
transaction instead of delegating blind self-update to a running task.
[upstream updater source](https://raw.githubusercontent.com/yt-dlp/yt-dlp/master/yt_dlp/update.py).

## Interface and ownership

The target `EnginePort` accepts immutable `AnalysisRequest`/`DownloadRequest`
objects, emits normalized metadata/progress/result events, and exposes cancellation
and health/capabilities. Qt signals adapt these events at the UI boundary. See
[target architecture](../V3_TARGET_ARCHITECTURE.md) for the complete contract.

Each runner owns its process, standard streams, descendant tools, timeout policy
and cancellation token. Do not parse user-facing error text as successful output.
Metadata records and completed-file records must remain distinct from progress.
Success requires process exit status, an explicit final output record and media
validation; a 100% network progress event is insufficient. Limit record size and
decode failures; drain stdout/stderr concurrently to avoid pipe deadlocks. Keep
technical stderr local, bounded and redacted before display or export.

CLI argument construction must use an argument array with `shell=False`, fixed
options and an end-of-options delimiter before the validated URL. Use JSON
escaping/output conversion for dynamic strings. Pass explicit FFmpeg and Deno
locations. A browser option requires a deliberate user choice, applies equally
to analysis/download, and must never export cookies to a persistent file or log.
The subprocess is not a security sandbox; only validated trusted engine code may
run. Do not grant arbitrary executable selection to untrusted metadata.

## Update and component transaction proposal

1. Resolve an allowlisted repository/channel and exact version to an OS/CPU/libc
   asset. Pin metadata and asset version together; do not race a moving `latest`
   URL against a separately fetched checksum.
2. Acquire a single application-level update lock. Defer activation while jobs use
   the old compatibility set. Store components under the user application-data
   directory; support read-only install directories without elevation.
3. Download to a unique staging directory on the same filesystem as managed
   components. Enforce timeouts, maximum sizes, expected artifact names and safe
   extraction boundaries. Keep previous versions intact.
4. Verify SHA-256 plus a signature whose trusted public key is provisioned
   independently of that download, when upstream provides signatures. A checksum
   fetched beside its asset only protects accidental corruption within the same
   provider trust boundary. If Deno/FFmpeg lack a directly usable independently
   signed channel, define and approve the distribution trust policy explicitly.
5. Before activation, probe the staged executable with a bounded timeout and run
   offline metadata/progress fixture tests plus tiny local media compatibility
   checks. A version string alone does not prove full compatibility. Capture
   engine/EJS/Deno/FFmpeg/FFprobe versions, digests, source URLs and license notices.
6. Commit a small manifest/pointer by atomic same-filesystem replacement. Prefer
   versioned directories to overwriting a live Windows executable. Treat the
   FFmpeg/FFprobe pair as one generation. Atomic rename is not a multi-file or
   cross-filesystem transaction; fsync/durability must be tested where required.
7. Preserve the last validated manifest; on health failure revert the pointer.
   Interrupted staging is never selected at startup. Crash recovery inspects a
   transaction journal/manifest before cleanup; do not remove an in-use version.
   Cleanup of obsolete versions is a separate bounded operation.

Linux defaults may use explicitly approved system packages for FFmpeg/FFprobe and
Deno; the UI reports that those versions are externally managed. Portable mode
must be a deliberate policy, not an assumption that the EXE directory is writable.
Windows ARM64 needs a validated FFmpeg strategy: current repair chooses Deno's
architecture but unconditionally selects the Gyan FFmpeg URL.

## Migration and completion gates

Phase 01 fixes output ownership and lifecycle in the existing backend. Phase 02
consolidates authentication/options, format resolution and normalized events with
fixture tests. Phase 03 introduces the managed runner behind the same contracts;
compare fixture metadata, selected formats, Unicode filenames, playlist children,
authentication choices and completed outputs against the embedded adapter.

Required tests: malformed/truncated JSON; huge records; stdout/stderr saturation;
URL beginning with an option; Unicode paths; timeout/cancel/forced tree termination;
FFmpeg descendant cleanup; executable lock; offline startup; checksum/signature
failure; wrong architecture; incompatible EJS/Deno; interrupted manifest switch;
concurrent update; rollback; absent output; and license inventory. Exercise actual
Windows and Linux runners and pinned artifacts before replacing the adapter.

Choose C only if measured CLI limitations prevent required behavior after a bounded
prototype. Reconsider B if its duplicate runtime size proves unacceptable. Neither
fallback is implemented in Phase 00. Genuine pause/resume remains protocol and
partial-file dependent; terminating and restarting a process is not universal pause.
