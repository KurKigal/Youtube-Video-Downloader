"""DEP-001 safety regressions: all files and executables are synthetic.

The first two tests migrate the Phase 00 invalid-validation/partial-pair
reproductions to the intended preservation contract. No installed binary or
network endpoint is touched.
"""

from pathlib import Path
from types import SimpleNamespace
import hashlib
import os
import subprocess
import zipfile

import pytest

from youtube_downloader.services.dependency_repair import DependencyRepairService
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
import youtube_downloader.services.dependency_repair as repair_module


COMPONENT_NAMES = ("ffmpeg.exe", "ffprobe.exe", "deno.exe")


@pytest.fixture
def repair_case(monkeypatch, tmp_path):
    target = tmp_path / "components with spaces ü"
    target.mkdir()
    for name in COMPONENT_NAMES:
        (target / name).write_bytes(b"previous-working-" + name.encode())
    for name in ("ffmpeg.exe.old", "ffprobe.exe.new", "owner-notes.txt"):
        (target / name).write_bytes(b"unrelated-owner-sentinel")
    dependencies = SimpleNamespace(
        user_bin_dir=lambda: target,
        check_all=lambda: [SimpleNamespace(name=name, available=True) for name in ("FFmpeg", "FFprobe", "Deno")],
    )
    service = DependencyRepairService(dependencies)
    monkeypatch.setattr(service, "_supports_repair", lambda: True, raising=False)
    monkeypatch.setattr(service, "_deno_architecture", lambda: "x86_64")
    probes = []

    def download(url, checksum_url, destination, **kwargs):
        names = COMPONENT_NAMES[:2] if "ffmpeg" in url else COMPONENT_NAMES[2:]
        with zipfile.ZipFile(destination, "w") as archive:
            for name in names:
                archive.writestr(f"package/bin/{name}", b"verified-new-" + name.encode())

    def verify(path, args, **kwargs):
        probes.append(Path(path))
        assert Path(path).read_bytes().startswith(b"verified-new-")
        if Path(path).name == "deno.exe":
            return "deno 2.3.0 (release, x86_64-pc-windows-msvc)"
        return f"{Path(path).stem} version 9.0.1-essentials_build"

    monkeypatch.setattr(service, "_download_verified", download)
    monkeypatch.setattr(service, "_verify_executable", verify)
    initial = {p.name: p.read_bytes() for p in target.iterdir()}
    return SimpleNamespace(service=service, target=target, initial=initial, probes=probes)


def assert_originals(case):
    for name, data in case.initial.items():
        assert (case.target / name).read_bytes() == data, name


@pytest.mark.parametrize("component", ["FFmpeg", "Deno"])
def test_dep001_invalid_staged_replacement_preserves_existing_binaries(monkeypatch, repair_case, component):
    case = repair_case
    checked = []

    def invalid(path, args, **kwargs):
        checked.append(Path(path))
        raise RuntimeError("synthetic executable health failure")

    monkeypatch.setattr(case.service, "_verify_executable", invalid)
    result = case.service.repair({component})
    assert not result.success
    assert "synthetic executable health failure" in result.details
    assert_originals(case)
    assert all(path.parent != case.target for path in checked)


@pytest.mark.parametrize("failed_name", ["ffmpeg.exe", "ffprobe.exe"])
def test_dep001_failed_pair_activation_rolls_back_complete_previous_set(monkeypatch, repair_case, failed_name):
    case = repair_case
    replace = os.replace

    def fail_once(source, destination):
        if Path(destination) == case.target / failed_name and "candidates" in Path(source).parts:
            raise PermissionError("synthetic locked destination")
        return replace(source, destination)

    monkeypatch.setattr(repair_module.os, "replace", fail_once)
    result = case.service.repair({"FFmpeg"})
    assert not result.success
    assert "synthetic locked destination" in result.details
    assert_originals(case)


def test_dep001_all_requested_components_are_validated_before_any_activation(monkeypatch, repair_case):
    case = repair_case
    verify = case.service._verify_executable

    def invalid_deno(path, args, **kwargs):
        assert_originals(case)
        if Path(path).name == "deno.exe":
            raise RuntimeError("synthetic Deno rejection")
        return verify(path, args, **kwargs)

    monkeypatch.setattr(case.service, "_verify_executable", invalid_deno)
    result = case.service.repair({"FFmpeg", "Deno"})
    assert not result.success
    assert result.installed == ()
    assert_originals(case)


def test_dep001_mismatched_ffmpeg_ffprobe_versions_do_not_activate(monkeypatch, repair_case):
    case = repair_case
    verify = case.service._verify_executable

    def wrong_pair(path, args, **kwargs):
        if Path(path).name == "ffprobe.exe":
            return "ffprobe version incompatible-other-generation"
        return verify(path, args, **kwargs)

    monkeypatch.setattr(case.service, "_verify_executable", wrong_pair)
    result = case.service.repair({"FFprobe"})
    assert not result.success
    assert_originals(case)


def test_dep001_missing_required_binary_preserves_existing_pair(monkeypatch, repair_case):
    case = repair_case

    def missing(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("bin/ffmpeg.exe", b"verified-new-ffmpeg.exe")

    monkeypatch.setattr(case.service, "_download_verified", missing)
    assert not case.service.repair({"FFmpeg"}).success
    assert_originals(case)


@pytest.mark.parametrize("member", ["../outside.exe", "/absolute.exe", "C:/outside.exe", "pkg/../../outside.exe"])
def test_dep001_unsafe_archive_member_fails_before_activation(monkeypatch, repair_case, member):
    case = repair_case

    def unsafe(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("bin/deno.exe", b"verified-new-deno.exe")
            archive.writestr(member, b"must-not-escape")

    monkeypatch.setattr(case.service, "_download_verified", unsafe)
    assert not case.service.repair({"Deno"}).success
    assert_originals(case)
    assert not (case.target.parent / "outside.exe").exists()


def test_dep001_duplicate_required_basename_is_rejected(monkeypatch, repair_case):
    case = repair_case

    def duplicate(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("one/deno.exe", b"verified-new-deno.exe")
            archive.writestr("two/deno.exe", b"verified-new-deno.exe")

    monkeypatch.setattr(case.service, "_download_verified", duplicate)
    assert not case.service.repair({"Deno"}).success
    assert_originals(case)


def test_dep001_success_activates_verified_set_and_preserves_unrelated_files(repair_case):
    case = repair_case
    result = case.service.repair({"FFmpeg", "Deno"})
    assert result.success
    assert set(result.installed) == {"FFmpeg", "FFprobe", "Deno"}
    assert result.failed == ()
    for name in COMPONENT_NAMES:
        assert (case.target / name).read_bytes() == b"verified-new-" + name.encode()
    for name in ("ffmpeg.exe.old", "ffprobe.exe.new", "owner-notes.txt"):
        assert (case.target / name).read_bytes() == case.initial[name]
    assert set(p.name for p in case.target.iterdir()) == set(case.initial)


def test_dep001_postactivation_health_failure_rolls_back_all_components(monkeypatch, repair_case):
    case = repair_case
    verify = case.service._verify_executable

    def fail_active(path, args, **kwargs):
        if Path(path).parent == case.target:
            raise RuntimeError("synthetic activated health failure")
        return verify(path, args, **kwargs)

    monkeypatch.setattr(case.service, "_verify_executable", fail_active)
    result = case.service.repair({"FFmpeg", "Deno"})
    assert not result.success
    assert result.installed == ()
    assert_originals(case)


def test_dep001_failed_rollback_retains_backups_and_reports_manual_recovery(monkeypatch, repair_case):
    case = repair_case
    replace = os.replace

    def fail_activation_and_rollback(source, destination):
        if Path(destination) == case.target / "ffprobe.exe" and "candidates" in Path(source).parts:
            raise PermissionError("synthetic second activation failure")
        if "backups" in Path(source).parts:
            raise PermissionError("synthetic rollback failure")
        return replace(source, destination)

    monkeypatch.setattr(repair_module.os, "replace", fail_activation_and_rollback)
    result = case.service.repair({"FFmpeg"})
    assert not result.success
    assert "rollback" in result.details.lower()
    assert "synthetic rollback failure" in result.details
    backup_candidates = list(case.target.glob(".repair-*/backups/ffmpeg.exe"))
    assert len(backup_candidates) == 1
    assert backup_candidates[0].read_bytes() == case.initial["ffmpeg.exe"]
    again = case.service.repair({"Deno"})
    assert not again.success, "unresolved recovery must not be silently overwritten"


def test_dep001_checksum_mismatch_rejects_archive_and_preserves_destination(monkeypatch, tmp_path):
    destination = tmp_path / "untrusted.zip"

    class Response:
        headers = {"content-length": "10"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def raise_for_status(self):
            pass

        def iter_content(self, chunk_size):
            yield b"wrong-data"

    service = DependencyRepairService()
    monkeypatch.setattr(service, "_fetch_checksum", lambda *args, **kwargs: hashlib.sha256(b"expected").hexdigest())
    monkeypatch.setattr(repair_module.requests, "get", lambda *args, **kwargs: Response())
    with pytest.raises(RuntimeError, match="SHA-256"):
        service._download_verified("https://example.test/archive", "https://example.test/digest", destination,
                                   component="Deno", on_progress=None, start_percent=0, end_percent=100)
    assert not destination.exists()


def test_dep001_existing_destination_symlink_is_rejected_without_following(monkeypatch, repair_case, tmp_path):
    case = repair_case
    protected = tmp_path / "user-owned.exe"
    protected.write_bytes(b"user-owned-executable")
    path = case.target / "deno.exe"
    path.unlink()
    try:
        path.symlink_to(protected)
    except OSError as exc:
        pytest.skip(f"native symlink creation unavailable: {exc}")
    result = case.service.repair({"Deno"})
    assert not result.success
    assert path.is_symlink()
    assert protected.read_bytes() == b"user-owned-executable"


def test_dep001_cancel_before_start_preserves_every_file(repair_case):
    token = CancellationToken()
    token.cancel()
    with pytest.raises(OperationCancelled):
        repair_case.service.repair({"FFmpeg"}, token=token)
    assert_originals(repair_case)
    assert repair_case.probes == []


def test_dep001_cancel_before_activation_never_changes_active_set(monkeypatch, repair_case):
    case = repair_case
    token = CancellationToken()
    verify = case.service._verify_executable

    def cancel_after_staged_probe(path, args, **kwargs):
        result = verify(path, args, **kwargs)
        if Path(path).name == "ffprobe.exe":
            token.cancel()
        return result

    monkeypatch.setattr(case.service, "_verify_executable", cancel_after_staged_probe)
    with pytest.raises(OperationCancelled):
        case.service.repair({"FFmpeg"}, token=token)
    assert_originals(case)


def test_dep001_late_cancel_after_activation_boundary_keeps_committed_result(monkeypatch, repair_case):
    case = repair_case
    token = CancellationToken()
    replace = os.replace

    def cancel_after_first_activation(source, destination):
        result = replace(source, destination)
        if Path(destination) == case.target / "ffmpeg.exe" and "candidates" in Path(source).parts:
            token.cancel()
        return result

    monkeypatch.setattr(repair_module.os, "replace", cancel_after_first_activation)
    result = case.service.repair({"FFmpeg"}, token=token)
    assert result.success
    assert token.cancelled
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        assert (case.target / name).read_bytes() == b"verified-new-" + name.encode()


def test_dep001_staging_copy_failure_keeps_active_set(monkeypatch, repair_case):
    case = repair_case

    def copy_failure(*args, **kwargs):
        raise PermissionError("synthetic staging copy denied")

    monkeypatch.setattr(repair_module.shutil, "copy2", copy_failure)
    result = case.service.repair({"FFmpeg"})
    assert not result.success
    assert "synthetic staging copy denied" in result.details
    assert_originals(case)


def test_dep001_interrupted_activation_rolls_back_before_propagating(monkeypatch, repair_case):
    case = repair_case
    replace = os.replace

    def interrupt_second(source, destination):
        if Path(destination) == case.target / "ffprobe.exe" and "candidates" in Path(source).parts:
            raise KeyboardInterrupt("synthetic in-process interruption")
        return replace(source, destination)

    monkeypatch.setattr(repair_module.os, "replace", interrupt_second)
    with pytest.raises(KeyboardInterrupt, match="synthetic in-process interruption"):
        case.service.repair({"FFmpeg"})
    assert_originals(case)


def test_dep001_new_install_rollback_removes_only_owned_new_binaries(monkeypatch, repair_case):
    case = repair_case
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        (case.target / name).unlink()
    link = os.link

    def fail_second(source, destination, **kwargs):
        if Path(destination) == case.target / "ffprobe.exe" and "candidates" in Path(source).parts:
            raise PermissionError("synthetic second activation denied")
        return link(source, destination, **kwargs)

    monkeypatch.setattr(repair_module.os, "link", fail_second)
    assert not case.service.repair({"FFmpeg"}).success
    assert not (case.target / "ffmpeg.exe").exists()
    assert not (case.target / "ffprobe.exe").exists()
    assert (case.target / "ffprobe.exe.new").read_bytes() == case.initial["ffprobe.exe.new"]


def test_dep001_existing_repair_lock_is_never_deleted(monkeypatch, repair_case):
    case = repair_case
    lock = case.target / ".repair.lock"
    lock.write_bytes(b"another-operation-or-recovery-owner")
    assert not case.service.repair({"Deno"}).success
    assert lock.read_bytes() == b"another-operation-or-recovery-owner"
    assert_originals(case)


def test_dep001_racing_new_destination_is_not_overwritten(monkeypatch, repair_case):
    case = repair_case
    (case.target / "deno.exe").unlink()
    link = os.link

    def collide(source, destination, **kwargs):
        if Path(destination) == case.target / "deno.exe":
            Path(destination).write_bytes(b"racing-owner-file")
        return link(source, destination, **kwargs)

    monkeypatch.setattr(repair_module.os, "link", collide)
    result = case.service.repair({"Deno"})
    assert not result.success
    assert (case.target / "deno.exe").read_bytes() == b"racing-owner-file"


def test_dep001_external_change_during_activation_is_preserved_with_recovery(monkeypatch, repair_case):
    case = repair_case
    replace = os.replace

    def change_then_fail(source, destination):
        if Path(destination) == case.target / "ffprobe.exe" and "candidates" in Path(source).parts:
            (case.target / "ffmpeg.exe").write_bytes(b"external-new-owner-bytes")
            raise PermissionError("synthetic second activation failure")
        return replace(source, destination)

    monkeypatch.setattr(repair_module.os, "replace", change_then_fail)
    result = case.service.repair({"FFmpeg"})
    assert not result.success
    assert (case.target / "ffmpeg.exe").read_bytes() == b"external-new-owner-bytes"
    assert "recovery" in result.details.lower()
    assert list(case.target.glob(".repair-*/backups/ffmpeg.exe"))


def test_dep001_cleanup_error_preserves_original_failure_context(monkeypatch, repair_case):
    case = repair_case

    def invalid(*args, **kwargs):
        raise RuntimeError("original staged health failure")

    def cleanup_failure(*args, **kwargs):
        raise PermissionError("owned staging cleanup denied")

    monkeypatch.setattr(case.service, "_verify_executable", invalid)
    monkeypatch.setattr(case.service, "_cleanup_transaction", cleanup_failure, raising=False)
    result = case.service.repair({"Deno"})
    assert not result.success
    assert "original staged health failure" in result.details
    assert "owned staging cleanup denied" in result.details
    assert_originals(case)


def test_dep001_committed_but_retained_recovery_staging_is_not_reported_ready(monkeypatch, repair_case):
    case = repair_case

    def cleanup_failure(*args, **kwargs):
        raise PermissionError("synthetic retained transaction backups")

    monkeypatch.setattr(case.service, "_cleanup_transaction", cleanup_failure)
    progress = []
    result = case.service.repair({"Deno"}, progress.append)
    assert not result.success
    assert result.installed == ("Deno",)
    assert result.failed == ("Deno",)
    assert "pending recovery" in result.details.lower()
    assert (case.target / "deno.exe").read_bytes() == b"verified-new-deno.exe"
    assert list(case.target.glob(".repair-*/backups/deno.exe"))
    assert not any(event.percent == 100 for event in progress)


def test_dep001_corrupted_backup_is_not_activated_during_rollback(monkeypatch, repair_case):
    case = repair_case
    replace = os.replace

    def corrupt_then_fail(source, destination):
        if Path(destination) == case.target / "ffprobe.exe" and "candidates" in Path(source).parts:
            backup = next(case.target.glob(".repair-*/backups/ffmpeg.exe"))
            backup.write_bytes(b"corrupted-recovery-backup")
            raise PermissionError("synthetic second replacement failure")
        return replace(source, destination)

    monkeypatch.setattr(repair_module.os, "replace", corrupt_then_fail)
    result = case.service.repair({"FFmpeg"})
    assert not result.success
    assert "backup changed" in result.details.lower()
    assert "recovery" in result.details.lower()
    assert (case.target / "ffmpeg.exe").read_bytes() == b"verified-new-ffmpeg.exe"
    assert (case.target / "ffprobe.exe").read_bytes() == case.initial["ffprobe.exe"]


def test_dep001_late_progress_callback_failure_does_not_reclassify_verified_commit(monkeypatch, repair_case):
    case = repair_case

    def progress(value):
        if value.percent == 100:
            raise RuntimeError("synthetic final progress callback failed")

    result = case.service.repair({"Deno"}, progress)
    assert result.success
    assert result.installed == ("Deno",)
    assert "callback" in result.details.lower()
    assert (case.target / "deno.exe").read_bytes() == b"verified-new-deno.exe"


def test_dep001_precommit_progress_callback_failure_preserves_active_files(repair_case):
    case = repair_case

    def progress(value):
        raise RuntimeError("synthetic setup progress callback failed")

    result = case.service.repair({"Deno"}, progress)
    assert not result.success
    assert "synthetic setup progress callback failed" in result.details
    assert_originals(case)


def test_dep001_archive_symlink_member_is_rejected(monkeypatch, repair_case):
    case = repair_case

    def linked(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            item = zipfile.ZipInfo("bin/deno.exe")
            item.create_system = 3
            item.external_attr = 0o120777 << 16
            archive.writestr(item, "../../user-owned.exe")

    monkeypatch.setattr(case.service, "_download_verified", linked)
    assert not case.service.repair({"Deno"}).success
    assert_originals(case)


@pytest.mark.parametrize("member", ["NUL.txt", "bin/CON", "bin/LPT1.exe", "bin/COM¹.txt", "bin/bad\x01name", "bin/illegal?.txt"])
def test_dep001_windows_reserved_or_control_archive_names_are_rejected(monkeypatch, repair_case, member):
    case = repair_case

    def unsafe(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("bin/deno.exe", b"verified-new-deno.exe")
            archive.writestr(member, b"must-not-extract")

    monkeypatch.setattr(case.service, "_download_verified", unsafe)
    assert not case.service.repair({"Deno"}).success
    assert_originals(case)


def test_dep001_original_zip_filename_nul_is_rejected_before_truncated_name_is_used(monkeypatch, repair_case):
    case = repair_case

    def unsafe(url, checksum_url, destination, **kwargs):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("bin/deno.exeZignored", b"verified-new-deno.exe")
        payload = destination.read_bytes().replace(b"deno.exeZignored", b"deno.exe\x00ignored")
        destination.write_bytes(payload)

    monkeypatch.setattr(case.service, "_download_verified", unsafe)
    assert not case.service.repair({"Deno"}).success
    assert_originals(case)


@pytest.mark.parametrize("outcome", ["nonzero", "empty", "timeout"])
def test_dep001_executable_probe_failure_is_bounded_and_not_accepted(monkeypatch, tmp_path, outcome):
    path = tmp_path / "ffmpeg.exe"
    path.write_bytes(b"synthetic-executable-never-run")
    token = CancellationToken()
    seen = []

    def run(args, passed_token, *, timeout):
        seen.append((args, passed_token, timeout))
        if outcome == "timeout":
            raise subprocess.TimeoutExpired(args, timeout)
        return subprocess.CompletedProcess(args, 1 if outcome == "nonzero" else 0, "", "")

    monkeypatch.setattr(repair_module, "run_owned", run, raising=False)
    with pytest.raises((RuntimeError, subprocess.TimeoutExpired)):
        DependencyRepairService._verify_executable(path, ("-version",), token=token)
    assert seen == [([str(path), "-version"], token, 10)]


@pytest.mark.skipif(os.name != "nt", reason="Native Windows CreateFileW delete-sharing denial")
def test_dep001_native_windows_locked_second_destination_preserves_and_restores_pair(repair_case):
    """Real OS lock on synthetic bytes; executable checks/download remain mocked."""
    import ctypes
    from ctypes import wintypes

    case = repair_case
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    create_file = api.CreateFileW
    create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                            wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create_file.restype = wintypes.HANDLE
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.CloseHandle.restype = wintypes.BOOL
    # Read/write sharing deliberately excludes FILE_SHARE_DELETE. The old file
    # remains readable for backup, but Windows rejects replacing its directory entry.
    handle = create_file(str(case.target / "ffprobe.exe"), 0x80000000, 0x1 | 0x2,
                         None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = case.service.repair({"FFmpeg"})
        assert not result.success
        assert result.installed == ()
        assert "ffprobe.exe" in result.details
        assert_originals(case)
    finally:
        assert api.CloseHandle(handle)
