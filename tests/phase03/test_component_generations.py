from dataclasses import replace
import hashlib
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from youtube_downloader.services.component_manager import Asset, ManagedComponentService
from youtube_downloader.services.component_store import ComponentStore, sha256


@pytest.fixture
def managed(tmp_path, monkeypatch):
    from youtube_downloader.services.dependencies import DependencyService

    dependencies = DependencyService()
    dependencies.managed_store = ComponentStore(tmp_path / "managed")
    service = ManagedComponentService(dependencies)
    monkeypatch.setattr(service, "_supports_repair", lambda: True)
    version = {"tag": "2026.12.01", "invalid": False, "unhealthy": False}
    parts = {"SHA2-256SUMS.sig": b"fixture signature"}

    def release(name, token):
        assert name == "yt-dlp"
        media = version["tag"].encode()
        checksum = hashlib.sha256(media).hexdigest()
        parts.update({"yt-dlp.exe": media, "SHA2-256SUMS": f"{checksum}  yt-dlp.exe\n".encode()})
        assets = {name: Asset(version["tag"], f"https://github.com/{name}", hashlib.sha256(data).hexdigest(), len(data))
                  for name, data in parts.items()}
        if version["invalid"]:
            assets["yt-dlp.exe"] = replace(assets["yt-dlp.exe"], digest="0" * 64)
        return assets["yt-dlp.exe"], assets

    def probe(name, stage, asset, token):
        if version["unhealthy"]:
            raise ValueError("synthetic executable health failure")
        return asset.tag

    monkeypatch.setattr(service, "_release", release)
    monkeypatch.setattr(service, "_chunks", lambda url, limit, token: iter([parts[url.rsplit('/', 1)[1]]]))
    monkeypatch.setattr(service, "_verify_signature", lambda *_: None)
    monkeypatch.setattr(service, "_probe", probe)
    return dependencies, service, version


def test_engine_update_rolls_back_offline_without_overwriting_runnable_bytes(managed, monkeypatch):
    dependencies, service, version = managed
    assert service.repair({"yt-dlp"}).success
    old = Path(dependencies.standalone_path())
    version["tag"] = "2026.12.02"
    assert "2026.12.02" in service.repair({"check-engine"}).details
    assert Path(dependencies.standalone_path()) == old
    assert service.repair({"yt-dlp"}).success
    new = Path(dependencies.standalone_path())
    assert new != old and new.read_bytes() == b"2026.12.02"
    assert old.read_bytes() == b"2026.12.01"
    monkeypatch.setattr(service, "_open", lambda *_: pytest.fail("Offline rollback used the network"))
    assert service.repair({"rollback"}).success
    assert Path(dependencies.standalone_path()) == old
    assert new.read_bytes() == b"2026.12.02"


@pytest.mark.parametrize("fault", ["invalid", "unhealthy", "locked-manifest"])
def test_invalid_update_preserves_active_generation(managed, monkeypatch, fault):
    dependencies, service, version = managed
    assert service.repair({"yt-dlp"}).success
    old = dependencies.standalone_path()
    version["tag"] = "2026.12.02"
    if fault == "locked-manifest":
        from youtube_downloader.services import component_store
        original = component_store.os.replace

        def locked(source, destination):
            if destination.name == "active.json":
                raise PermissionError("synthetic manifest lock")
            original(source, destination)

        monkeypatch.setattr(component_store.os, "replace", locked)
    else:
        version[fault] = True
    result = service.repair({"yt-dlp"})
    assert not result.success
    assert dependencies.standalone_path() == old
    assert Path(old).read_bytes() == b"2026.12.01"


def test_startup_rejects_tampered_generation_and_recovers_prior_set(managed):
    dependencies, service, version = managed
    assert service.repair({"yt-dlp"}).success
    old = dependencies.standalone_path()
    version["tag"] = "2026.12.02"
    assert service.repair({"yt-dlp"}).success
    Path(dependencies.standalone_path()).write_bytes(b"tampered")
    reopened = ComponentStore(dependencies.managed_store.root)
    assert reopened.snapshot()[2]
    assert dependencies.standalone_path() == old
    (reopened.root / "active.json").write_bytes(b'{"schema":')
    assert reopened.snapshot()[2] and dependencies.standalone_path() == old
    assert service.repair({"rollback"}).success
    assert not reopened.snapshot()[2]


def test_probe_runs_in_unreferenced_generation_without_needing_a_rename_afterward(managed, monkeypatch):
    dependencies, service, version = managed
    assert service.repair({"yt-dlp"}).success
    old = Path(dependencies.standalone_path())
    version["tag"] = "2026.12.02"
    probed = []

    def probe(_name, path, asset, _token):
        assert path.parent == dependencies.managed_store.generations
        assert Path(dependencies.standalone_path()) == old
        probed.append(path)
        return asset.tag

    monkeypatch.setattr(service, "_probe", probe)
    assert service.repair({"yt-dlp"}).success
    installed = Path(dependencies.standalone_path())
    assert probed == [installed.parent]
    assert installed.read_bytes() == b"2026.12.02"
    assert old.read_bytes() == b"2026.12.01"


def test_incomplete_generation_and_concurrent_writer_are_excluded(managed):
    dependencies, service, _ = managed
    assert service.repair({"yt-dlp"}).success
    store = dependencies.managed_store
    before = store.snapshot()[0]
    (store.root / ".staging-interrupted").mkdir()
    with store.writer():
        assert not service.repair({"yt-dlp"}).success
        assert store.snapshot()[0] == before
    assert store.snapshot()[0] == before


def test_ffmpeg_pair_must_be_bound_to_one_generation(tmp_path):
    store = ComponentStore(tmp_path / "managed")
    generation = "f" * 32
    folder = store.generations / generation
    folder.mkdir(parents=True)
    (folder / "ffmpeg.exe").write_bytes(b"synthetic ffmpeg")
    record = {"version": "1.0", "generation": generation,
              "files": {"ffmpeg.exe": sha256(folder / "ffmpeg.exe")}}
    with pytest.raises(ValueError, match="integrity"):
        store.activate({"FFmpeg": record}, {})
    assert store.snapshot()[0] == {}


def test_signing_key_pin_rejects_an_otherwise_valid_signature(tmp_path, monkeypatch):
    from youtube_downloader.core.operation import CancellationToken
    from youtube_downloader.services import component_manager

    monkeypatch.setattr(component_manager.shutil, "which", lambda _: "fixture-gpg")

    def run(command, *_args, **_kwargs):
        status = "[GNUPG:] VALIDSIG " + "1" * 40 + "\n" if "--verify" in command else ""
        return CompletedProcess(command, 0, status, "")

    monkeypatch.setattr(component_manager, "run_owned", run)
    with pytest.raises(ValueError, match="pinned primary key"):
        ManagedComponentService()._verify_signature(tmp_path, CancellationToken())
