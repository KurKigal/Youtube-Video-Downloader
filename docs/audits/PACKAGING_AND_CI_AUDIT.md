# Packaging and CI audit

Date: 2026-12-01. Baseline: `536e764c06f1493ae9fdc5678dc130338261dcca`.
Status: source and existing artifact inspection; no release/build script executed.

## Existing distribution path

`build_release_windows.ps1:5-55` installs broad build requirements into whichever
`python` is on PATH, runs pytest with a project temporary directory, removes
`build/`/`dist/`, invokes PyInstaller, and creates the Windows x64 ZIP. It stops on
dependency/test/PyInstaller failure. It does not require an isolated environment,
confirm architecture, pin input packages, compute an output checksum, sign the
executable, create provenance/SBOM, or publish anything itself.

`YouTubeDownloaderV2.spec:9-42` uses `Analysis` plus `EXE` with binaries/data passed
directly and no `COLLECT`: a one-file windowed application, `console=False`,
`upx=True`, `target_arch=None`, ICO executable icon. Engine/EJS packages are broadly
collected; other imports and Qt are collected by hooks. UPX use depends on local
availability; the spec does not establish whether this particular binary was
compressed. No code-signing configuration is supplied. Neither one-file mode nor
UPX proves an antivirus detection; actual endpoint scans were not performed.

PyInstaller builds are OS/interpreter/architecture specific. One-folder mode makes
collected files easier to inspect; one-file mode uses temporary extraction and
adds startup/cleanup behavior to validate. For Phase 11, compare measured cold
startup, update footprint, scanning behavior and notice distribution before
choosing the V3 layout; do not change the current layout in this audit.
[PyInstaller operating modes](https://pyinstaller.org/en/stable/operating-mode.html).

## Existing local generated artifacts

Ignored `build/`, `dist/` and `release/` existed before Phase 00. They were preserved.

| Artifact | Evidence |
| --- | --- |
| `dist/YouTube-Downloader-V2.exe` | 64,252,067 bytes; read-only archive inspected, never executed |
| Release folder EXE | Same reported size; complete file hash comparison is in baseline evidence |
| `release/YouTube-Downloader-V2-Windows-x64.zip` | 63,831,948 bytes; five outer members |
| `build/YouTubeDownloaderV2/Analysis-00.toc` | Cached analysis has Qt/native/Python and engine data; old build record only |
| Build warning/xref files | Generated diagnostics, not maintained source; contain historical machine paths and remain ignored |

The inspected EXE digest is
`43213b319893e5f49d9b310bccce65001f2d2a7c6f5eed004dea704c8fef357e`.
The matching published digest supports artifact identity, not a reproducible
source-to-binary proof. No new EXE/ZIP was created or uploaded. See
[dependency/license audit](DEPENDENCY_AND_LICENSE_AUDIT.md) for actual archive
contents and missing comprehensive notices (BUILD-001).

## Runtime resource and writable-path behavior

`DependencyService.release_bin_dirs` (`services/dependencies.py:53-77`) uses the
installed EXE directory in frozen mode and repository root in source mode. It
looks at user-local repaired components first, then portable `bin/` and adjacent
executables, then PATH. This avoids reliance on the one-file extraction directory
for mutable components. User-local Windows repair uses `%LOCALAPPDATA%`; Linux
uses `$XDG_DATA_HOME` or the conventional home data directory. No global PATH or
administrator write is required by component repair.

The app does not implement an explicit portable settings/history mode. Portable
binary override is discovery behavior, not permission to write beside an EXE.
Future queue/settings/history should use user data/config locations, and immutable
resources should be located through package resources/Qt resources. Validate a
read-only application directory, Unicode user/output paths, restricted TEMP,
interrupted extraction and component storage on another filesystem. Current
source-default download directory creation and missing exception boundaries are
tracked separately; no existing user data location was changed.

## CI/CD and release safety

No `.github/` directory or workflow YAML is tracked at this baseline. Local
`git log --all -- .github` has no entries. A live read-only GitHub API check also
returned zero workflows and zero runs. There is no declared CI test, lint,
Windows/Linux matrix, provenance job or workflow permission policy to inspect.
These checks do not enumerate arbitrary third-party webhooks. The Phase 00
implementation report records the remote check and push decision; no workflow was
added or altered here.

Published history includes V2.0.2 (latest, 2026-09-10), V2.0.1, V2.0.0, 1.2 and
1.1, as observed by the Git baseline audit. This audit does not create tags,
releases or trigger builds. Documentation branch pushes must remain conditional
on live branch/workflow state; only checkpoint/development refs are authorized.

## Findings and future gates

### BUILD-002 — Build inputs and release provenance are not reproducible (P2, confirmed)

Evidence: unpinned runtime/engine/build transitive inputs (`requirements*.txt`,
`pyproject.toml:1-17`), PATH-selected Python (`build_release_windows.ps1:6,11,20`),
no architecture assertion despite x64 filename (`:23,49`), no version resource or
script-generated checksum/signature/provenance. Same source can yield different
or incorrectly labelled binaries. GitHub's existing asset digest does not replace
a reviewed reproducible build process. Complexity medium; regression risk medium.

Phase 11 resolution: assert supported OS/architecture/Python, build in a clean
isolated environment using reviewed locked/hashes inputs, record toolchain and
asset manifest, compare repeat builds and explain nondeterministic sections,
include version metadata, verify checksum and optionally sign using owner-managed
credentials. Never put credentials in source. Acceptance: clean build can be
reconstructed from documented artifacts; independently recomputed checksums match;
wrong-architecture build is rejected or accurately labelled. Test clean Windows
build, stale-output protection, failed tests/build, read-only installation,
signature/checksum verification. Depends on DEP-002 and BUILD-001.

### BUILD-003 — No automated cross-platform or packaged verification (P2, confirmed gap)

Evidence: no tracked workflow; Windows-only build script; no Linux packaging script
or manifest. A single shared codebase and source imports do not verify Linux Qt
plugins, glibc, media tools or process cancellation. Owner-visible CI feedback and
Linux packaged confidence are missing. Complexity medium; regression risk low for
test-only CI, medium for packaging. Automated CI itself is future work and was not
silently introduced during Phase 00.

Phase 10 validates runtime behavior on real Windows/Linux; Phase 11 adds reviewed
CI with least-privilege read-only test jobs and an explicitly approved release
job/event. Acceptance: supported matrix passes genuine unit/integration and GUI
smoke; synthetic media probes/conversion/cancellation work; packaged resources,
engine/EJS, Qt plugins and writable directories work on clean machines. Separate
publication from branch test events; pin external actions and scope token
permissions when workflows are designed. Rollback disables only new workflows or
reverts packaging commits; keep the baseline checkpoint and previous artifacts.

### BUILD-001 — Incomplete dependency notice/provenance package

See the [license audit](DEPENDENCY_AND_LICENSE_AUDIT.md#existing-artifact-licensing-build-001-p1-confirmed-gap)
for the confirmed artifact evidence, obligations still to resolve, required tests
and Phase 11 gate. Do not infer legal clearance from the project's MIT license.

## Verification limits

No production build, publication, malware scan, installation, fresh Windows
machine, Linux desktop/package, signing service or application update service was
exercised. Existing cached warning files cannot certify the old build. Runtime
tests and exact command results belong to the baseline test report; this report
does not substitute static inspection for those checks.

## Read-only artifact inspection reproduction

The following inspected existing files using the already-installed PyInstaller
reader. It did not launch the executable or write extracted contents:

```powershell
@'
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile
from PyInstaller.archive.readers import CArchiveReader
p = Path("dist/YouTube-Downloader-V2.exe")
archive = CArchiveReader(str(p))
print(p.stat().st_size, sha256(p.read_bytes()).hexdigest(), len(archive.toc))
for name in archive.toc:
    if name.endswith(".pyz"):
        modules = archive.open_embedded_archive(name).toc
        print("PYZ", len(modules))
        print("mutagen", sum(n == "mutagen" or n.startswith("mutagen.") for n in modules))
    if any(word in name.lower() for word in ("license", "copying", "virtualkeyboard")):
        print(name)
with ZipFile("release/YouTube-Downloader-V2-Windows-x64.zip") as bundle:
    print(bundle.namelist())
'@ | .\.env\Scripts\python.exe -
```

Observed: 64,252,067 bytes, digest above, 1,359 outer entries, 1,776 PYZ modules,
48 mutagen modules, Virtual Keyboard DLL, and the five ZIP members described
above. Environment: existing Windows x64 Python 3.12.10/PyInstaller 6.22.2.
This is an inventory check, not a collected pytest run (test count not applicable).
