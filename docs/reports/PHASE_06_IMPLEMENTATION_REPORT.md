# Phase 06 implementation report

**Result — PASS WITH LIMITATIONS.** The starting commit was `c52d9efe06d7df0d601101201e7b32048dba8f8a` on `feature/v3-development`. Production and checkpoint remain at `536e764c06f1493ae9fdc5678dc130338261dcca`. The owner archive SHA-256 remains `acf30fa617a9c9210b65315dec99af91a58ba56ce1aa6ccb2b90e47bd196fe52`.

## Media policy

The collapsible panel offers codec-specific target bitrates for MP3, AAC/M4A and Opus. The default selection keeps the previous engine behavior, including MP3 192 kb/s and the existing FLAC and WAV lossless conversions. A requested bitrate triggers one owned conversion. History separates the requested rate from the stream properties measured by FFprobe. Higher targets cannot recover information lost in the source.

Manual and automatically provided captions are listed separately. The selected language and source must provide SRT or VTT. Separate output can convert between those formats. Embedding uses MP4 or Matroska with a verified subtitle stream. JPG, PNG and WebP thumbnails are supported as separate files. Optional title and artist tags use sanitized text and a compatible container. The FFprobe acceptance check requires the requested tags. The native tag fixtures cover MP4 and AAC/M4A. See the [yt-dlp subtitle and rate options](https://github.com/yt-dlp/yt-dlp#subtitle-options) and [FFmpeg stream mapping documentation](https://ffmpeg.org/ffmpeg.html#Stream-selection).

Presets cover title, title and ID, channel and title, and position and title. External names are sanitized and used as literal basenames. Single-video position naming uses position 1. Search, availability and position filters retain original rows, duplicates and prior committed results. The estimate uses the same format selector and capacity calculations as the backend. It reports exact selected-stream totals, estimates or unknown. Processing headroom is separate from the source size. Remote sidecar sizes and encoded output size can be unknown.

Both adapters accept an explicit media transfer limit. Unlimited remains the default. Bitrate conversion, subtitles, tags and thumbnails select the embedded adapter before transfer. Supported direct standalone transfers can still use rate and naming options. Repeated attempts and queue restoration retain the request's frozen choices.

## Artifact safety and storage

Requested companions are required before publishing success. The backend validates their private paths and formats. A durable receipt records the whole fingerprinted set under one collision-safe basename. Companions publish before the primary, so a failure between filesystem operations can leave a partial set. Existing files and the unresolved receipt are retained. Recovery needs every exact identity and digest, and an unresolved receipt blocks retry of that logical item.

Request options extend the existing JSON policy with backwards-compatible defaults. SQLite schema 3 adds nullable companion path and size references to history. Version 2 history and queued records remain usable. Earlier records retain their original evidence. Clearing history or queue entries preserves primary and companion files. See the [artifact ownership policy](../architecture/FILE_ARTIFACT_OWNERSHIP.md) and [task state machine](../architecture/DOWNLOAD_TASK_STATE_MACHINE.md).

## Targeted Windows verification

The native and policy gate passed **66** tests in 4.52 s. The integrated storage, artifact, request and Qt gate passed **44** in 7.99 s. The focused publication follow-up passed **13** in 3.70 s. The audio outcome label check passed **1** in 0.92 s. The option error gate passed **11** in 0.95 s. These selections overlap where changes affected an existing contract. The full suite, packaging and previous component installation or Deno/EJS checks were outside this phase.

```powershell
.\.env\Scripts\python.exe -m pytest tests/phase01/test_embedded_engine_integration.py::test_phase06_native_advanced_outputs tests/test_media_validation.py tests/test_formats.py tests/phase02/test_capacity.py -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase06-native-policy -ra --tb=short
```

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase06 tests/phase05 tests/phase04/test_queue_store.py tests/phase02/test_ui_engine.py tests/test_artifact_safety.py::test_data001_collision_created_during_publication_is_preserved tests/test_artifact_safety.py::test_data001_windows_rename_fallback_does_not_clobber_existing_destination 'tests/phase01/test_embedded_engine_integration.py::test_phase06_native_advanced_outputs[separate]' 'tests/phase01/test_embedded_engine_integration.py::test_phase06_native_advanced_outputs[embedded]' -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase06-integration -ra --tb=short
```

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest tests/phase01/test_embedded_engine_integration.py::test_phase06_native_advanced_outputs tests/phase06/test_artifact_sets.py tests/phase06/test_media_options.py::test_unsupported_metadata_and_audio_embedding_are_explicit tests/phase06/test_media_options.py::test_filename_templates_sanitize_windows_paths_without_losing_unicode tests/phase05/test_history_ui.py tests/phase05/test_history_storage.py::test_immediate_reconciliation_and_terminal_replay_respect_deleted_records -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase06-publication-final -ra --tb=short
```

```powershell
.\.env\Scripts\python.exe -m pytest 'tests/phase01/test_embedded_engine_integration.py::test_phase06_native_advanced_outputs[audio]' -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase06-audio-report -ra --tb=short
```

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
.\.env\Scripts\python.exe -m pytest 'tests/phase01/test_embedded_engine_integration.py::test_phase06_native_advanced_outputs[missing]' tests/phase06/test_media_options.py::test_caption_inventory_and_exact_source_options tests/test_errors.py tests/phase04/test_queue_ui.py::test_queue_window_add_order_start_cancel_and_clear -o addopts='' -p no:cacheprovider --basetemp .pytest-tmp/phase06-option-errors -ra --tb=short
```

## Limits and Phase 07 handoff

Windows loopback and small generated files verify these paths. Live YouTube caption and thumbnail availability, effective network throughput, Linux, packaged execution and actual power loss remain unverified. Companion publication spans separate filesystem commits. An unresolved partial set requires recovery review. Existing UI and request models are ready for the Phase 07 presentation redesign.
