# Security and privacy audit

Audit date: 2026-12-01; baseline `536e764c06f1493ae9fdc5678dc130338261dcca`.
The original findings below remain historical evidence. **Phase 01 addendum,
2026-12-02:** output ownership/no-clobber publication and required-stream
validation are now implemented; worker ownership/cancellation and safe
ordinary-failure component rollback are exercised with synthetic Windows tests.
See [artifact ownership](../architecture/FILE_ARTIFACT_OWNERSHIP.md),
[operation lifecycle](../architecture/OPERATION_LIFECYCLE.md) and the current
[Phase 01 report](../reports/PHASE_01_IMPLEMENTATION_REPORT.md) for exact status
and residual risks. Technical errors/yt-dlp diagnostics now use bounded URL and
credential redaction. Component ZIP member/resource validation is stronger, but
independent provider authenticity, full crash-atomic updates, hostile concurrent
filesystem mutation, embedded-engine immediate interruption, thumbnail buffering
and unverified Linux/packaged scenarios remain qualified limitations. No real
cookies were accessed and no installed components were replaced by tests.

Scope: all tracked active and legacy Python source, dependency installation,
packaging inputs and local behavior. No real browser-cookie database, credentials
or user-owned media were read. No external intrusion testing or authenticated
download was performed. Production code is unchanged.

The application is a local desktop tool, with no mandatory backend, accounts,
telemetry or analytics in the inspected active source. Its intended use remains
media the user is authorized to access and download. No DRM, payment or access
control bypass is proposed. Findings below separate verified unsafe behavior
from trust assumptions and unexercised attack scenarios.

## Threat boundaries

Inputs include user-supplied URLs, upstream metadata/filenames/thumbnail URLs,
provider ZIP/checksum responses, discovered executables and selected output
directories. The process runs with the user's permissions. An engine or selected
binary therefore inherits access to the user's files. The application does not
create an elevation boundary. Writable portable folders, network shares and
user-local binaries need explicit provenance policy rather than an assumption
that a path is trusted because it exists.

| Area | Evidence and result | Status / action |
| --- | --- | --- |
| Active subprocess command construction | List argv, no `shell=True`: `compatibility.py:59-74`, `media_probe.py:46-58`, `dependencies.py:107-113`, `dependency_repair.py:234-240`. | Verified source: no active shell-command injection sink found. Filenames are passed as separate arguments. Executable trust remains SEC-002. |
| URL policy | `main_window.py:756-760` rejects only empty input; analyzer passes URL to yt-dlp `analyzer.py:26-27`. | ENG-008 confirmed missing app validation. No malformed URL exploit demonstrated. Define supported HTTP(S) schemes/hosts without inventing access bypass. |
| Output filenames and containment | yt-dlp ID suffix/160-byte title template and `windowsfilenames` exist (`downloader.py:141-161`); final path trusts upstream candidates and ID scans (`187-227`). | DATA-002 confirmed ownership/freshness weakness. No confirmed traversal exploit. Need manifest, resolved-root policy, reserved-name and symlink/junction tests. |
| User-file overwrites | `compatibility.py:95-110` unlinks sibling MP4 and fixed `.old` backup paths. | DATA-001 confirmed P0; synthetic-only characterization. Phase 01 collision-safe staging/commit. |
| Binary source/TLS | Fixed HTTPS Gyan URLs and official Deno GitHub assets (`dependency_repair.py:20-22`); requests has normal TLS verification (no `verify=False`). | Verified source; no certificate validation bypass found. Redirects and provider trust remain SEC-001. |
| SHA-256 | Checksum fetched first; streaming archive digest must match (`158-219`); rejects missing/ambiguous hash. | Existing protection verified; do not remove. Same-provider digest does not independently authenticate a compromised provider. |
| Repair replacement | `_atomic_copy:226-230` replaces live target; execution validation is later (`113-114`, `146`). Pair installs have separate commits (`110-111`). | DEP-001 confirmed P1. Failed validation loses old binaries and a second copy failure leaves mixed generations. |
| Archive extraction | `ZipFile.extractall` into `TemporaryDirectory` (`89-106`, `126-143`), then first recursive basename match (`222-223`). | SEC-005 hardening gap. No arbitrary outside-write or Zip Slip demonstrated. Limits/member policy absent. |
| Temporary updates | Context-managed random temp directory; archive mismatch unlinks download (`192`); fixed destination `.new` name (`228`). | Temp cleanup generally present. Copy/interruption can leave `.new`; concurrent installers have no interprocess lock. Consolidated in DEP-001. |
| Cookie consent | UI defaults to no session (`main_window.py:391-397`); browser name captured only from explicit selection (`900`); yt-dlp option only if nonempty (`downloader.py:174-175`). | Verified source and idle smoke default. No real cookie access tested. Analysis/download mismatch is ENG-003. |
| Cookie persistence/export | No active cookie-file writer, application logger, telemetry client or automatic upload found. | Verified source absence; upstream may print local warnings/errors. Future diagnostics must redact. |
| Sensitive technical details | `classify_error` retains raw string (`errors.py:31-33`, `67`); dialogs show it (`main_window.py:628`, `857`, `1027-1029`). | SEC-003 potential local disclosure; real secret exposure not reproduced. Truncating to 5000 chars is not redaction. |
| Thumbnail request | `thumbnail.py:10-14` downloads complete response then checks 8MiB length. | SEC-004 confirmed ineffective allocation bound. Metadata URL can cause unexpected destinations; no private-network request tested. |
| Permissions / links | No explicit ACL hardening or symlink/junction containment in discovery/install/output paths. | Platform-specific risk, not confirmed privilege escalation. Use private user-data staging and test native links/ACLs. |
| Hardcoded secrets | Inspected active/legacy source and configuration contain no observed credentials/token literals. | Source review only; no claim of full Git-history secret scanning or external service credential validation. |

## Actionable security findings

Stable identifiers are coordinated with
[TECHNICAL_DEBT_REGISTER.md](TECHNICAL_DEBT_REGISTER.md). DATA-001/002, ENG-003/008,
STAB-002 and DEP-001 are tracked there rather than duplicated as new security IDs.

### SEC-001 — Update provenance and rolling-version trust

- **Severity / verification:** P2, Partially confirmed. The trust limitation is
  visible in source; provider compromise/redirect abuse is not reproduced.
- **Source/root cause:** `dependency_repair.py:20-22`, `169-172`, `196-219` use
  rolling archive URLs and a digest retrieved from the same trust domain. The
  checksum parser does not bind a filename/version; it accepts exactly one
  distinct digest. A normal upstream update between requests should fail closed
  with mismatch, not silently install corrupt bytes.
- **Impact:** TLS and SHA-256 protect transport/integrity but do not supply an
  independent trust root or reproducible component version. A compromised trusted
  publisher could change both archive and checksum.
- **Resolution / phase:** Phase 03 explicit immutable release/asset manifest,
  trusted upstream signature/attestation validation where available, approved
  source/redirect policy, version capture, preactivation health and rollback.
  Do not invent unavailable signatures or present checksum as authenticity proof.
- **Reproduction / tests:** inspect URLs and mock a checksum+archive pair with
  matching digest from a changed version; test redirects, mismatch/missing and
  ambiguous digest, metadata binding and interrupted downloads. No real provider
  compromise test is appropriate.

### SEC-002 — Discovered executable identity is not established

- **Severity / verification:** P2, Confirmed discovery behavior; practical native
  substitution/ACL exploit requires platform-specific verification.
- **Source/root cause:** `dependencies.py:64-77` accepts the first `is_file`
  candidate in repaired-user bin, portable/source directories, then PATH. Health
  checks use a version exit code (`102-120`), not provenance/signature or a paired
  FFmpeg/FFprobe manifest. The backend may later rediscover it independently.
- **Impact:** a planted or replaced local executable runs with user permissions;
  an invalid earlier candidate can shadow a valid PATH installation. This is a
  local trust problem, not demonstrated remote code execution or elevation.
- **Resolution / phase:** Phase 03 show origin and version, distinguish managed
  from explicit external overrides, validate managed files against stored
  manifests and pin paths per attempt. Retain user-authorized system components.
- **Tests:** synthetic candidate precedence/invalid shadowing; managed hash
  mismatch; same-directory FFmpeg/FFprobe pair; native symlink/junction/ACL and
  source/frozen PATH differences. Never execute an untrusted test binary.

### SEC-003 — Technical-detail privacy before future export

- **Severity / verification:** P3, Partially confirmed. Unredacted raw strings
  reach local dialogs; no real cookie/secret leak, telemetry or export is found.
- **Source/root cause:** `errors.py:31-33`, `67`; `main_window.py:857`, `1027-1029`.
- **Impact:** a user copying a diagnostic might disclose private paths, URL query
  tokens or upstream error content. Current local visibility alone is not an
  exfiltration channel.
- **Resolution / phase:** Phase 09 privacy-conscious diagnostics, with a redactor
  reusable earlier if an actual exposed secret is identified. No mandatory logs
  or telemetry. Explicit preview/consent before user-requested export.
- **Tests:** synthetic cookie/header/token/path strings, URL query redaction,
  safe error-code classification and bounded local retention.

### SEC-004 — Thumbnail response is fully allocated before its limit

- **Severity / verification:** P2, Confirmed source; no large response downloaded.
- **Source/root cause:** `thumbnail.py:10-13` accesses `response.content` before
  comparing its length with 8MiB. Timeout bounds waiting, not response size.
- **Impact:** oversized metadata thumbnails consume memory before rejection;
  large decode dimensions can also impose additional allocation.
- **Resolution / phase:** Phase 02 bounded streaming and image dimensions, HTTP(S)
  URL policy, redirect limits and cancellation; preserve optional-thumbnail
  failure behavior without failing the media task.
- **Tests:** mocked streamed oversized/chunked bodies, dishonest content-length,
  decompression/pixel limits, redirect policy and cancellation. No real private
  network/large-media requests.

### SEC-005 — Unbounded archive/member processing

- **Severity / verification:** P2, Partially confirmed hardening gap. No Zip Slip
  or archive-bomb execution is claimed.
- **Source/root cause:** ZIP/download code has no total byte/member/expanded-size
  or ratio limits and `_find_file` selects the first basename recursively.
- **Impact:** a malformed trusted-source package can exhaust disk or yield an
  unintended executable match. Exploitation presupposes a malicious/substituted
  package or unexpected provider layout; digest verification is already present.
- **Resolution / phase:** Phase 03 inspect ZIP entries before extraction, allow
  expected members only, enforce sizes, unique matches and resolved staging
  containment; reject links and unexpected archive types.
- **Tests:** tiny synthetic archives with duplicate executable basenames,
  traversal names, disallowed links and declared-size/expanded-size limit cases;
  no disk-exhaustion payloads.

## ZIP and filesystem conclusions

Do not equate an `extractall` call with a confirmed traversal exploit. Python's
ZIP extractor strips absolute prefixes and `..` components, with additional
Windows filename normalization. Upstream still warns about untrusted archives,
so application member/containment limits remain appropriate. This assessment
uses [Python 3.12 zipfile documentation](https://docs.python.org/3.12/library/zipfile.html#zipfile.ZipFile.extract)
(consulted 2026-12-01). It does not establish safe behavior for every future
Python version or native junction scenario.

Output conversion is the confirmed data-safety issue independent of malicious
input: an ordinary sibling MP4 can be deleted. Do not weaken its P0 priority by
grouping it solely under theoretical path attacks. Repair nontransactionality
is also directly characterized with temporary fake binaries; no actual installed
component was overwritten during the audit.

## Legacy and exclusions

`legacy/downloader-windows.py` and `legacy/downloader-linux.py` remain retained
CustomTkinter implementations. They are outside current entry/spec packaging.
The Windows legacy downloader's FFmpeg request (`:107`) and thumbnail requests
(`:417`; Linux `:405`) predate current integrity/timeouts. They should not be
marketed as supported launch paths; no legacy code was deleted or restored.
Dependency/update hardening must cover legacy only if support is explicitly
reintroduced. Third-party upstream libraries were not penetration-tested or
certified secure.

Unverified: real authenticated downloads, browser encryption/keyring behavior,
native Windows process descendants/locked binaries/ACLs/junctions, Linux sandbox
and filesystem permissions, provider-asset signature availability for a chosen
version, frozen executable trust and antivirus behavior. Linux and active-work
shutdown are not represented as successful validation.
