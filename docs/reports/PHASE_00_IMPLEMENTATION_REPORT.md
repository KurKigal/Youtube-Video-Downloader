# Phase 00 implementation and review handoff

Date: 2026-12-01 (Europe/Istanbul). **Completion: PASS WITH LIMITATIONS.** This is completion of the baseline/audit scope, not certification of production safety or approval to begin Phase 01. One confirmed P0 remains deliberately unfixed under the Phase 00 rules. Owner review is the next gate.

## Verified Git baseline and publication policy

- Production/source baseline: **`536e764c06f1493ae9fdc5678dc130338261dcca`**, latest live `main` and peeled `v2.0.2` tag; package/pyproject version **2.0.2**.
- Initial branch: `main`, tracked tree clean. `git rev-list --left-right --count HEAD...origin/main` returned `0 0`; full source diff empty. Live `git ls-remote --heads --tags origin` independently confirmed stored remote refs.
- Created `checkpoint/pre-v3` and `feature/v3-development` from exactly the baseline. Current work branch is `feature/v3-development`. Checkpoint remains unchanged; immutability is the development policy, not a claim that new server-side protection rules were configured. Existing branches were not reset.
- Owner's sole initial untracked file `eski versiyon.zip` is preserved, excluded from staging and its SHA-256 retained in [inventory](../audits/REPOSITORY_INVENTORY.md). Existing ignored environments/build/release outputs retained.
- No workflow files exist in baseline/history. Read-only live GitHub API: zero workflows, zero workflow runs. GitHub repository metadata grants push access. `gh api .../actions/workflows` and `.../actions/runs` were used after the connector's fetch endpoint did not support workflow URLs. No workflow mutation or dispatch occurred. Feature/checkpoint pushes cannot trigger an in-repository production release workflow at this verified state; external organization/webhook automation is outside visible evidence.
- Publication scope: only these two new branches; no merge/main push/tag/release/artifact upload. The commit containing this report uses `docs(v3): establish development baseline and complete phase 00 audit`. Its exact SHA is available from `git log -1 --format=%H feature/v3-development`. Actual post-commit push/ref verification is delivered in the final owner handoff, avoiding a circular self-SHA or a claim before an operation executes.

Read-only Git/network commands: `git status --short --branch`, `git rev-parse HEAD`, `git remote -v`, `git branch -avv`, `git tag --list`, `git log -8 --format='%H %ad %s' --date=iso-strict`, `git ls-files`, `git ls-remote --heads --tags origin`, `git rev-parse 'v2.0.2^{}'`, `git log --all -- .github`, plus GitHub repository/release/workflow metadata. Initial shell network access was restricted; the same read-only remote query succeeded with approved escalation. Git reference creation also needed .git write escalation. These were environmental restrictions, not baseline ambiguity.

| Production release history observed through GitHub | Peeled source commit |
| --- | --- |
| v2.0.2 (latest, published2026-09-10T15:04:19Z) | `536e764c06f1493ae9fdc5678dc130338261dcca` |
| v2.0.1 | `5f57d6012caa7ce78110f03bf79eb5ce347a69ab` |
| v2.0.0 | `d2352e9d41240ac32cd312fa7198aa1d6d26d7a6` |
| 1.2 | `05e2e20a674b95afb78ec1f5c76f9ce7c47c17c7` |
| 1.1 | `8aaf95fbf83e10bf2489ba4e098121e12a26f1de` |

No release assets were downloaded. Existing local EXE inspected read-only matches the latest published SHA-256. Asset identity is not proof of reproducible build provenance or licensing compliance.

## Results and interpretation

38 baseline tracked files; modular active PySide6 package with16 Python modules, script/console entries, two preserved CustomTkinter legacy implementations, eight pytest modules, Windows PyInstaller/release configuration, no CI/database/history/persistent queue. Current stack: tested Python3.12.10, PySide6 6.11.2, embedded yt-dlp2026.8.19, EJS0.8.0, requests2.34.2; selected existing FFmpeg/FFprobe9.0.1 essentials. Deno is unavailable; PATH contains a nonlaunching alias. No global/runtime dependency changes were made.

Existing suite: **33 passed** after a documented temporary-directory invocation correction. Added **21 passing characterization cases**; combined **54 passed,0 failed,0 skipped,0 errors**. These demonstrate existing defects, not safe behavior. Actual synthetic local FFmpeg conversion/probe succeeded; Qt offscreen idle construction/show/close and17 active module imports succeeded. [Test report](BASELINE_TEST_REPORT.md) preserves exact commands, initial32pass/1setup-error/cache warnings, reruns and every validation limit. No coverage number, native active-shutdown result, Linux result or live authenticated download is claimed.

[Debt register](../audits/TECHNICAL_DEBT_REGISTER.md): **31 unique IDs:1P0,11P1,17P2,2P3**. Counts include qualified hardening/proposal gaps rather than31 exploited defects. All22 original candidate hypotheses investigated with source/functions/lines, safe reproduction where appropriate, expected/actual/impact/phase/regression tests.

- P0 **DATA-001**: ordinary conversion can delete an existing sibling MP4 and existing `.mp4.old` backup. Synthetic byte sentinels reproduced both paths.
- Major P1: **DATA-002**, **ENG-001/002/003/004**, **STAB-001/002/003/004**, **DEP-001**, **BUILD-001**: wrong/temp output success; empty-batch false completion; no-video acceptance; auth/playlist analysis gaps; UI reentry, cancellation/shutdown/setup/worker termination defects; replacement before validation/no rollback; incomplete artifact license obligations.
- P2: selector/FPS/HDR/profile fidelity, processing progress, retry scope, URL policy, capacity, dependency reproducibility/engine update coupling, qualified update/archive/local-executable trust, thumbnail allocation, UI architecture/design, CI/build/platform/test/documentation gaps.
- P3: configurable audio bitrate and redaction policy before future diagnostic export.

No candidate is wholly invalid. Qualifications: empty `extract_info(None)` without a stale output is correctly rejected; the false success is the empty batch. Compatible MP4 selecting1080AVC under a2160ceiling is real, but the UI explicitly says “up to” and prefers AVC; an exact-resolution promise is not established (#14 partially confirmed). Retrying all selected entries is confirmed at scheduling level; retransferring every completed byte is not (#18). Native active-close and real browser/service-specific behavior remain unverified. Missing video acceptance is a predicate test, not evidence that arbitrary corrupted media decodes.

New important consequences: fixed `.old` deletion beyond sibling collision, success after last-hook cancellation, worker exceptions losing terminal signals, analysis-during-download enabling another shared-backend download, and GPL-covered mutagen/Qt Virtual Keyboard in the existing EXE without comprehensive distribution notices. No remote shell injection, verified Zip Slip, secret theft or provider compromise was established. Cookie selection remains explicit/default-off and real browser profiles were never accessed. Security findings distinguish directly confirmed behavior from theoretical trust/ACL/resource scenarios.

## Architecture, design and roadmap outcome

Recommend a **managed official standalone yt-dlp executable** behind a small tested EnginePort, with immutable version directories, independently anchored verification where available, staged health tests, atomic manifest activation and rollback. It allows extraction updates without rebuilding Qt. Keep embedded integration in01/02; migrate only after Phase03 adapter parity/security/license gates. See [ADR-001](../architecture/decisions/ADR-001-DOWNLOAD-ENGINE.md) for A/B/C comparison, EJS/Deno requirements and primary upstream links. The proposal is not implemented.

Incrementally extract operation ownership/config/format resolution/output validation from MainWindow. Services remain Qt-free; per-attempt runner owns subprocess trees and terminal events. SQLite queue/history arrive only in04/05, with state/revision/attempt transactions, prepared artifact reconciliation and crash recovery. Pause is capability-dependent; restarting FFmpeg is not resume. Modern Utilitarian tokens, calculated contrast, compact pages, focus/HiDPI and future EN/TR/Light/Dark/System are documented without QSS/UI changes.

Owner roadmap00–11 preserved. Separate recommendations: consider moving minimal DEP-001 binary-preservation safety earlier than03; establish reviewed non-release CI and resolve artifact licensing before any interim redistribution; add regressions in each phase rather than waiting until10. These are recommendations requiring owner review, not silent scope changes.

## Deliverables and source boundary

| Deliverable | Link |
| --- | --- |
| Phase roadmap and per-phase acceptance | [V3_ROADMAP](../roadmap/V3_ROADMAP.md), [PHASE_ACCEPTANCE_CRITERIA](../roadmap/PHASE_ACCEPTANCE_CRITERIA.md) |
| Current lifecycle/component/dependency/thread Mermaid diagrams | [CURRENT_ARCHITECTURE](../architecture/CURRENT_ARCHITECTURE.md) |
| Proposed boundaries/interfaces/migration diagram | [V3_TARGET_ARCHITECTURE](../architecture/V3_TARGET_ARCHITECTURE.md) |
| Persistent states, legal transitions, playlist children, SQLite/crash rules | [DOWNLOAD_TASK_STATE_MACHINE](../architecture/DOWNLOAD_TASK_STATE_MACHINE.md) |
| Engine options/primary research/decision | [ADR-001-DOWNLOAD-ENGINE](../architecture/decisions/ADR-001-DOWNLOAD-ENGINE.md) |
| Design tokens/contrast/pages/accessibility | [V3_DESIGN_SYSTEM](../design/V3_DESIGN_SYSTEM.md) |
| Complete source/local inventory | [REPOSITORY_INVENTORY](../audits/REPOSITORY_INVENTORY.md) |
| Stable actionable finding registry | [TECHNICAL_DEBT_REGISTER](../audits/TECHNICAL_DEBT_REGISTER.md) |
| All22 preliminary hypotheses | [DEFECT_CANDIDATE_REVIEW](../audits/DEFECT_CANDIDATE_REVIEW.md) |
| Threat/privacy/repair review | [SECURITY_AND_PRIVACY_AUDIT](../audits/SECURITY_AND_PRIVACY_AUDIT.md) |
| Actual dependency/component/artifact licenses | [DEPENDENCY_AND_LICENSE_AUDIT](../audits/DEPENDENCY_AND_LICENSE_AUDIT.md) |
| Spec/build/workflows/artifact review | [PACKAGING_AND_CI_AUDIT](../audits/PACKAGING_AND_CI_AUDIT.md) |
| Exact checks/limitations | [BASELINE_TEST_REPORT](BASELINE_TEST_REPORT.md) |
| Windows/Linux isolated setup and observed snapshot | [DEVELOPMENT_ENVIRONMENT](DEVELOPMENT_ENVIRONMENT.md), [Windows snapshot](environment/requirements-windows-py312.txt) |
| Offline syntax/import/dependency/Qt/media/inventory diagnostic | [phase00_diagnostics.py](../../scripts/phase00_diagnostics.py) |
|21 safe observation cases | [engine cases at Phase 00](https://github.com/KurKigal/Youtube-Video-Downloader/blob/79feeeaf20f00cddb1d63b0c70c559d7bb9745a3/tests/phase00/test_engine_characterization.py), [lifecycle/repair cases at Phase 00](https://github.com/KurKigal/Youtube-Video-Downloader/blob/79feeeaf20f00cddb1d63b0c70c559d7bb9745a3/tests/phase00/test_lifecycle_repair_characterization.py) |

README adds audit navigation. **No existing application Python, runtime requirements, UI/QSS, license, build script/spec, existing tests or CI behavior changed.** No legacy deletion, DB/queue, engine migration, dependency upgrades, release build/publication or future phase implementation. New tests and diagnostic scripts are development-only. No binaries/logs/private generated data added to Git.

## Completion gate

| Gate | Result |
| --- | --- |
| Verified production SHA, clean tracked start, preserved owner archive | PASS |
| Both branches created from baseline; checkpoint untouched | PASS |
| Full inventory/environment and existing tests | PASS with test/setup limits recorded |
|22 candidates and stable debt IDs | PASS |
| Security/privacy/dependencies/licensing/packaging review | PASS as audit; license clearance unresolved |
| Current/target/engine decision/state/design/roadmap/phase gates | PASS |
| Runtime diff empty, no future features/no user-data change/no release | PASS |
| Native Windows active lifecycle, Linux, packaged startup, Deno/EJS/live cookies | NOT VERIFIED / Deno prerequisite FAILED |
| New publication readiness | NOT APPROVED: P0 and other release-blocking work remain |
| Ready to begin Phase01 engineering | YES after owner approves this audit; no automatic continuation |

## Concise Phase 01 implementation handoff

1. **DATA-001**, `services/compatibility.py`: task-owned temporary/final paths and collision-safe promotion; sentinel MP4/.old/temp/junction, cancel/probe/rename failure regressions first.
2. **DATA-002 + ENG-002**, downloader/media_probe: authoritative nonempty completed artifact with required video stream; test stale/source/final/sidecar/part/zero-byte/audio-only/cover-art cases and real tiny fixtures.
3. **STAB-003 + STAB-004**, downloader/workers: catch setup failures and exactly-one terminal event; mkdir/discovery/options/callback/worker exception faults, QThread completion.
4. **STAB-001**, main_window/workers: operation identity, conflicting-operation guard and sender-specific cleanup; repeated Enter, out-of-order completion, analysis during download/repair and second-download races.
5. **STAB-002 + ENG-001**, backend/converter/main_window/results: coherent cancellation, bounded process-tree stop/reap and deferred close; pre-start/late cancel/empty batch and native close-in-every-stage tests.

Owner decision pending: whether DEP-001 minimal rollback/file-preservation transaction should be advanced from03. Do not touch real installed binaries while developing its tests. Remaining validation blockers are Deno, absent Linux/native active lifecycle/packaged/live-service evidence and unresolved distribution licensing. They do not block documenting Phase00, but prevent a production-ready claim. Stop here for owner review.
