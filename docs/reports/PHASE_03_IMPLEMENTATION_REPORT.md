# Phase 03 implementation report

Phase 03 starts at `ed3b2b9f9742b240750670bf7d3122fcf7c1eaee` on `feature/v3-development`. Production and checkpoint both started at `536e764c06f1493ae9fdc5678dc130338261dcca`. The owner archive SHA-256 is `acf30fa617a9c9210b65315dec99af91a58ba56ce1aa6ccb2b90e47bd196fe52`.

**Result — PASS WITH LIMITATIONS.** Windows component activation, standalone direct-transfer parity, embedded safety fallback and process-tree cancellation were verified. Linux, packaged execution, protected media, browser profiles, arbitrary YouTube formats, actual power loss and restart of a standalone partial transfer remain outside the verified scope. The Phase 01 repair journal remains available for manual inspection of older fixed-path installations.

## Engine and operations

`services.engine_adapter` separates subprocess metadata and transfer from the embedded runner. Both paths keep the Phase 02 playlist, selector, result and batch policies. The standalone CLI disables configuration files, plugin directories, the cache and remote components. It passes explicit runtime and optional browser settings as arguments. It parses bounded JSON metadata, selected transfer counters and an authoritative `after_move` path. The common backend owns staging, capacity checks, FFprobe, conversion when needed and no-clobber publication.

Standalone mode is opt-in. It can transfer an eligible single HTTP(S) stream without yt-dlp's opaque processing. It checks selected size before transfer, constrains the fresh extraction to the selected format and known dimensions, and uses the normal capacity gates for application-owned FFmpeg and finalization. The embedded adapter remains the default. It also handles formats requiring fragment handling, merging, yt-dlp audio extraction or verified HTTP resume. A standalone retry with no verified checkpoint starts in fresh staging. No fallback occurs after standalone transfer begins. Metadata and transfer require separate CLI calls, so reported size remains an estimate when the provider supplies no exact value.

The standalone runner starts a Windows process suspended, assigns it to a Job Object and then resumes it. Cancellation or exit stops that process tree and waits for cleanup. The Qt registry owns the operation until worker cleanup. Embedded work still observes cooperative cancellation. Linux process-group code has no native Phase 03 evidence.

## Component installation and trust

`services.component_manager` checks available stable yt-dlp updates independently of app releases. Managed Windows actions install or repair yt-dlp, Deno and the FFmpeg/FFprobe pair and roll back offline. Release lookups select an exact platform asset with the expected size and SHA-256. yt-dlp verifies the signed manifest with GnuPG and the pinned primary fingerprint `AC0CBBE6848D6A873464AF4E57CF65933B5A7581`. Deno checks upstream SHA-256 metadata, including the Windows executable checksum where published. FFmpeg uses release asset digests from the upstream-referred provider. The Deno and FFmpeg channels rely on publisher and GitHub HTTPS trust. See the [yt-dlp release instructions](https://github.com/yt-dlp/yt-dlp#release-files), [Deno manual install](https://github.com/denoland/docs/blob/main/runtime/getting_started/installation.md) and [FFmpeg download page](https://ffmpeg.org/download.html).

`services.component_store` verifies generation paths, executable digests and complete pairs. It serializes writers and publishes a single manifest with `os.replace` after validation. A valid prior generation remains available if activation is interrupted or the selected set fails verification. Unreferenced directories are ignored. Windows tests simulate corruption, interruption and a locked manifest. Existing fixed-path repair material is left available for manual inspection. The application reports managed, embedded and external sources separately. Offline checks cover executable version, Deno JavaScript execution and FFmpeg encode/FFprobe output. Bundled EJS presence is a distribution property. Live challenge readiness requires a separate smoke test. See the [upstream EJS setup guide](https://github.com/yt-dlp/yt-dlp/wiki/EJS).

This phase creates no distributions. Redistribution review must cover the actual standalone yt-dlp combined executable (GPLv3+ per upstream), the selected GPL FFmpeg distribution and corresponding-source obligations, Deno (MIT) and associated third-party notices. See [yt-dlp licensing](https://github.com/yt-dlp/yt-dlp#licensing), [FFmpeg legal](https://ffmpeg.org/legal.html) and [Deno license](https://github.com/denoland/deno/blob/main/LICENSE.md).

## Targeted Windows evidence

Selected deterministic suites used the existing Python 3.12 environment. The first connected regression run returned 153 passed and 21 failed. Those failures came from test fixtures reaching into the old embedded callback or module locations. The adapter-focused run corrected the fixtures and passed all 47 selected cases. The later component and lifecycle run passed all 20 selected cases. The managed official executable passed all three local adapter cases (six unrelated tests deselected). Phase 02's 264 passed cases are historical evidence, and Phase 03 ran no full suite.

### Connected Phase 01 and 02 regressions

```powershell
New-Item -ItemType Directory -Force .pytest-tmp | Out-Null
.\.env\Scripts\python.exe -m pytest tests/phase01/test_embedded_engine_integration.py tests/phase01/test_owned_processes.py tests/phase01/test_dependency_recovery_discovery.py tests/test_dependencies.py tests/phase02/test_ui_engine.py tests/phase02/test_engine_config_and_urls.py tests/phase02/test_analyzer_policy.py tests/phase02/test_safe_resume.py tests/phase02/test_capacity.py tests/test_download_artifacts.py tests/phase00/test_engine_characterization.py tests/phase01/test_analysis_cancellation.py tests/phase01/test_operation_lifecycle.py::test_stab002_qt_close_during_native_ffmpeg_reaps_only_owned_child -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase03-regressions -ra --tb=short
```

### Adapter, generation, ownership and corrected fixture cases

```powershell
.\.env\Scripts\python.exe -m pytest tests/phase03 tests/phase01/test_embedded_engine_integration.py::test_phase03_standalone_metadata_and_direct_transfer_match_embedded tests/phase01/test_embedded_engine_integration.py::test_phase03_pretransfer_fallback_preserves_audio_processing tests/phase01/test_embedded_engine_integration.py::test_phase03_no_fallback_after_standalone_transfer_begins tests/test_download_artifacts.py tests/phase00/test_engine_characterization.py::test_eng_006_processing_and_validation_are_indeterminate_before_confirmed_publication tests/phase00/test_engine_characterization.py::test_stab_002_cancel_after_last_hook_prevents_success tests/phase01/test_analysis_cancellation.py::test_cancel_during_uninterruptible_extraction_rejects_metadata -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase03-adapters-and-repairs -ra --tb=short
```

### Component status, update failure, writer, rollback and process tree cases

```powershell
.\.env\Scripts\python.exe -m pytest tests/phase03 tests/test_dependencies.py tests/phase01/test_operation_lifecycle.py::test_stab001_conflicting_entry_points_reject_while_thread_owned tests/phase01/test_operation_lifecycle.py::test_repair_success_notification_details_are_bounded_and_redacted -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase03-final-components -ra --tb=short
```

### Official standalone local adapter verification

```powershell
$engineRoot = Resolve-Path -LiteralPath '.pytest-tmp/phase03-verified-engine/components'
$engineRecord = (Get-Content -LiteralPath (Join-Path $engineRoot 'active.json') -Raw | ConvertFrom-Json).active.'yt-dlp'
$env:PHASE03_TEST_STANDALONE = (Join-Path $engineRoot ("generations/" + $engineRecord.generation + "/yt-dlp.exe"))
.\.env\Scripts\python.exe -m pytest tests/phase01/test_embedded_engine_integration.py -k phase03 -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase03-official-adapter -ra --tb=short
exit $LASTEXITCODE
```

### Final activation and component menu cases

```powershell
.\.env\Scripts\python.exe -m pytest tests/phase03/test_component_generations.py tests/phase01/test_operation_lifecycle.py::test_phase03_component_menu_routes_only_selected_component -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase03-final-activation -ra --tb=short
```

The eight generation cases completed. The initial Qt fixture blocked in the real modal menu and that process was interrupted. The corrected fixture passed one case in 0.60 s.

```powershell
.\.env\Scripts\python.exe -m pytest tests/phase01/test_operation_lifecycle.py::test_phase03_component_menu_routes_only_selected_component -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase03-menu -ra --tb=short
```

### Controlled public sample

The upstream `--test --format worst` smoke with the same managed standalone arguments returned exit 0 against Blender's public Big Buck Bunny fixture. It used verified yt-dlp 2026.11.23, Deno 2.9.8 and the included EJS 0.8.0. Diagnostic output showed the EJS library and core scripts executing through Deno. Offline Deno JavaScript evaluation returned 42. The partial M4A sample was 10,241 bytes. The extractor reported an unknown IAMF codec on an offered format. This is a limited extraction and transfer probe. Browser profiles, full media integrity and general YouTube readiness are outside that evidence. Attribution © Blender Foundation 2008. See the [upstream extractor fixture](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/extractor/youtube/_video.py) and [Blender Foundation license](https://peach.blender.org/about/).

The smoke command used the managed FFmpeg-independent engine and Deno paths in task-local variables.

```powershell
& $ytDlp --ignore-config --no-plugin-dirs --no-remote-components --no-js-runtimes --no-cache-dir --no-colors --encoding utf-8 --no-playlist --socket-timeout 8 --retries 0 --extractor-retries 0 --js-runtimes "deno:$deno" --verbose --test --format worst --paths .pytest-tmp/phase03-public-smoke -- 'https://www.youtube.com/watch?v=YE7VzlLtp-4'
```

The managed component smoke used isolated stores under `.pytest-tmp`, invoked `ManagedComponentService.repair({name})` in the existing Python environment and recorded each active manifest entry and executable health. All three groups activated successfully. The first FFmpeg attempt hit a Windows file permission error while reopening a staged executable after its probe. The corrected transaction flushes prepared bytes before execution. The installed FFmpeg and FFprobe versions matched and the staged pair encoded and verified a small local clip before activation. No isolated test generation was copied into the actual user application-data folder.

| Component | Verified asset | SHA-256 |
| --- | --- | --- |
| yt-dlp 2026.11.23 | `yt-dlp.exe` | `622ed48023cac1daa52a3bf3a6ac38f03514de214b5f0fa069389fd0f6d17e5c` |
| Deno 2.9.8 | `deno-x86_64-pc-windows-msvc.zip` | `cba84b26e0df5ae7f74fc66b86a95b866872a86292ebd84fa1e959927edd93bf` |
| FFmpeg and FFprobe n9.1-7-gb19b76de55-20261203 | `ffmpeg-n9.1-7-gb19b76de55-win64-gpl-9.1.zip` | `62b766aa1d069b67932fa17e44cbb3b14cbc888cc4a54adb347297c2a7ca1458` |

The real Deno and FFmpeg store also passed rollback and re-selection with networking disabled in the service. The prior selection retained Deno and the second switch restored the same verified Deno and FFmpeg pair. Active, prior and owner files remained intact.

## Phase 04 handoff

The queue can build on immutable requests, terminal artifact results and pre-operation engine routing. Persist request configuration and stable item identities, with no cookie or resolved media URL persistence. Preserve the cancellation and publication boundaries. Keep queue interrupted-state recovery separate from the component store's generation recovery and from session-only HTTP resume.
