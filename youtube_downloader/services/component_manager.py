from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from time import monotonic
from urllib.parse import urljoin, urlsplit
from uuid import uuid4

import requests

from youtube_downloader.core.errors import redact_technical_detail
from youtube_downloader.core.operation import CancellationToken, OperationCancelled
from .component_store import COMPONENT_FILES, safe_path, sha256
from .dependency_repair import DependencyRepairService, RepairResult
from .processes import run_owned
from .yt_dlp_signing_key import YTDLP_SIGNING_KEY


_REPOS = {"yt-dlp": "yt-dlp/yt-dlp", "FFmpeg": "FFmpeg-Builds/FFmpeg-Builds", "Deno": "denoland/deno"}
_HOSTS = {"api.github.com", "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}
_YTDLP_KEY = "AC0CBBE6848D6A873464AF4E57CF65933B5A7581"
_MAX_BYTES = 512 * 1024 * 1024
_CLI_FLAGS = ("--ignore-config", "--no-plugin-dirs", "--no-remote-components", "--version")


@dataclass(frozen=True, slots=True)
class Asset:
    tag: str
    url: str
    digest: str
    size: int

    @property
    def name(self) -> str:
        return self.url.rsplit("/", 1)[1]


def _version(value: str) -> tuple[int, ...]:
    return tuple(map(int, re.match(r"v?(\d+(?:\.\d+){1,3})", value).group(1).split(".")))


class ManagedComponentService(DependencyRepairService):
    """Downloads and verifies upstream releases before selecting an immutable set."""

    def repair(self, components, on_progress=None, *, token=None):
        token = token or CancellationToken()
        names = {"FFmpeg" if name == "FFprobe" else name for name in components}
        action = next(iter(names)) if len(names) == 1 else None
        try:
            token.check()
            if action == "check-engine":
                return self._check_engine(token)
            if action != "rollback" and (not names or names - COMPONENT_FILES.keys() or not self._supports_repair()):
                raise ValueError("Bu platform veya bileşen için yönetilen kurulum desteklenmiyor.")
            store = self.dependencies.managed_store
            with store.writer():
                current, previous, recovered = store.snapshot()
                if action == "rollback":
                    if not current and not previous and not recovered:
                        raise ValueError("Önceki doğrulanmış bileşen nesli yok.")
                    with token.finalize():
                        store.activate(current if recovered else previous, {} if recovered else current)
                    return RepairResult(True, (), (), "Bileşen seçimi geri yüklendi.")
                safe_path(store.generations)
                store.generations.mkdir(exist_ok=True)
                updated = dict(current)
                for name in sorted(names):
                    updated[name] = self._install(name, store, on_progress, token)
                    installed = current.get(name)
                    if name == "yt-dlp" and installed and _version(updated[name]["version"]) < _version(installed["version"]):
                        raise ValueError("Older yt-dlp releases require explicit rollback")
                with token.finalize():
                    store.activate(updated, current)
                return RepairResult(True, tuple(sorted(names)), (), "Doğrulanmış bileşen nesli etkinleştirildi.")
        except OperationCancelled:
            raise
        except Exception as exc:
            return RepairResult(False, (), tuple(sorted(names)), redact_technical_detail(exc))

    def _check_engine(self, token) -> RepairResult:
        latest, _ = self._release("yt-dlp", token)
        active, _, _ = self.dependencies.managed_store.snapshot()
        current = active.get("yt-dlp", {}).get("version")
        if current and _version(current) >= _version(latest.tag):
            message = f"Yönetilen yt-dlp güncel ({current})."
        else:
            message = f"yt-dlp {latest.tag} kurulabilir. Etkin yönetilen sürüm: {current or 'yok'}."
        return RepairResult(True, (), (), message)

    @staticmethod
    @contextmanager
    def _open(url: str, token):
        for _ in range(6):
            token.check()
            parsed = urlsplit(url)
            if (parsed.scheme != "https" or parsed.netloc not in _HOSTS
                    or parsed.username or parsed.password):
                raise ValueError("Unapproved component download host")
            response = requests.get(url, stream=True, allow_redirects=False, timeout=(5, 5))
            if response.is_redirect:
                with response:
                    url = urljoin(url, response.headers["Location"])
                continue
            with response:
                response.raise_for_status()
                yield response
            return
        raise ValueError("Too many upstream redirects")

    def _chunks(self, url: str, limit: int, token):
        deadline = monotonic() + 600
        size = 0
        with self._open(url, token) as response:
            for chunk in response.iter_content(64 * 1024):
                token.check()
                size += len(chunk)
                if size > limit or monotonic() > deadline:
                    raise ValueError("Component response exceeded its size or time budget")
                yield chunk

    def _small(self, url: str, token, limit=256 * 1024) -> bytes:
        return b"".join(self._chunks(url, limit, token))

    def _release(self, name: str, token) -> tuple[Asset, dict[str, Asset]]:
        arch = self._deno_architecture()
        repository = _REPOS[name]
        endpoint = f"https://api.github.com/repos/{repository}/releases"
        if name == "FFmpeg":
            suffix = "win64" if arch == "x86_64" else "winarm64"
            pattern = re.compile(rf"ffmpeg-n\d+\.\d+(?:[.\w-]*)-{suffix}-gpl-\d+\.\d+\.zip")
            releases = json.loads(self._small(f"{endpoint}?per_page=5", token, 2 * 1024 * 1024))
            release = next(value for value in releases if re.fullmatch(r"autobuild-[\w-]+", value["tag_name"])
                           and any(pattern.fullmatch(item["name"]) for item in value["assets"]))
            matches = [item["name"] for item in release["assets"] if pattern.fullmatch(item["name"])]
            filename = max(matches, key=lambda value: _version(value.removeprefix("ffmpeg-n")))
        else:
            release = json.loads(self._small(f"{endpoint}/latest", token, 2 * 1024 * 1024))
            if name == "yt-dlp":
                filename = "yt-dlp.exe" if arch == "x86_64" else "yt-dlp_arm64.exe"
            else:
                filename = f"deno-{arch}-pc-windows-msvc.zip"
        tag = release["tag_name"]
        stable = r"\d{4}\.\d{1,2}\.\d{1,2}(?:\.\d+)?" if name == "yt-dlp" else r"v\d+\.\d+\.\d+"
        if release.get("draft") or (name != "FFmpeg" and (release.get("prerelease") or not re.fullmatch(stable, tag))):
            raise ValueError("Invalid upstream release tag")
        requested = {filename}
        if name == "yt-dlp":
            requested.update({"SHA2-256SUMS", "SHA2-256SUMS.sig"})
        if name == "Deno":
            requested.add(filename.removesuffix(".zip") + ".sha256sum")
        assets = {}
        for item in release["assets"]:
            asset = item["name"]
            if asset not in requested:
                continue
            url = f"https://github.com/{repository}/releases/download/{tag}/{asset}"
            digest, size = item.get("digest"), item.get("size")
            if (asset in assets or item.get("browser_download_url") != url
                    or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest or "")
                    or type(size) is not int or not 0 < size <= _MAX_BYTES):
                raise ValueError("Invalid or ambiguous upstream asset metadata")
            assets[asset] = Asset(tag, url, digest[7:], size)
        if set(assets) != requested:
            raise ValueError("Required upstream asset absent")
        return assets[filename], assets

    def _fetch(self, asset: Asset, path: Path, token) -> None:
        digest = hashlib.sha256()
        with path.open("xb") as target:
            for chunk in self._chunks(asset.url, asset.size, token):
                target.write(chunk)
                digest.update(chunk)
            if target.tell() != asset.size or digest.hexdigest() != asset.digest:
                raise ValueError("Upstream asset size or SHA-256 did not match")

    @staticmethod
    def _checksum(path: Path, asset: Asset) -> None:
        pattern = rf"([0-9a-fA-F]{{64}})[ \t]+\*?{re.escape(asset.name)}"
        matches = re.findall(rf"^{pattern}[ \t]*\r?$", path.read_text(encoding="ascii"), re.MULTILINE)
        if len(matches) != 1 or matches[0].lower() != asset.digest:
            raise ValueError("Upstream checksum file does not match the pinned name and SHA-256")

    @classmethod
    def _deno_checksum(cls, path: Path, binary: Path, asset: Asset) -> None:
        content = path.read_text(encoding="ascii")
        if re.search(r"^Algorithm\s*:\s*SHA256\s*$", content, re.MULTILINE):
            hashes = re.findall(r"^Hash\s*:\s*([0-9a-fA-F]{64})\s*$", content, re.MULTILINE)
            paths = re.findall(r"^Path\s*:\s*(.+)$", content, re.MULTILINE)
            if (len(hashes) != 1 or len(paths) != 1 or paths[0].strip().split("\\")[-1] != "deno.exe"
                    or sha256(binary) != hashes[0].lower()):
                raise ValueError("Deno executable checksum does not match")
        else:
            cls._checksum(path, asset)

    def _verify_signature(self, stage: Path, token) -> None:
        gpg = shutil.which("gpg")
        if gpg is None and os.name == "nt":
            bundled = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/usr/bin/gpg.exe"
            if bundled.is_file():
                gpg = str(bundled)
        if gpg is None:
            raise ValueError("yt-dlp imzasını doğrulamak için GnuPG gerekli.")
        (stage / "keys").mkdir()
        (stage / "upstream.key").write_bytes(YTDLP_SIGNING_KEY)
        command = [gpg, "--no-options", "--homedir", "keys", "--batch", "--no-autostart", "--no-auto-key-retrieve"]
        decoded = run_owned([*command, "--dearmor", "--output", "keys/upstream.gpg", "upstream.key"],
                            token, timeout=20, tree=True, cwd=stage)
        if decoded.returncode != 0:
            raise ValueError("Could not decode the upstream signing key")
        result = run_owned([*command, "--no-default-keyring", "--keyring", "upstream.gpg",
                            "--status-fd", "1", "--verify", "SHA2-256SUMS.sig", "SHA2-256SUMS"],
                           token, timeout=20, tree=True, cwd=stage)
        valid = [line.split() for line in result.stdout.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
        if result.returncode or len(valid) != 1 or valid[0][-1] != _YTDLP_KEY:
            raise ValueError("yt-dlp checksum signature did not match the pinned primary key")

    def _install(self, name, store, on_progress, token) -> dict:
        self._emit(on_progress, name, "Sürüm ve bütünlük verileri alınıyor…", 5)
        asset, assets = self._release(name, token)
        with tempfile.TemporaryDirectory(dir=store.root, prefix=".staging-") as temporary:
            stage = Path(temporary)
            for item in assets.values():
                if item != asset:
                    self._fetch(item, stage / item.name, token)
            if name == "yt-dlp":
                self._verify_signature(stage, token)
                self._checksum(stage / "SHA2-256SUMS", asset)
            self._fetch(asset, stage / asset.name, token)
            prepared = stage / "prepared"
            prepared.mkdir()
            if name == "yt-dlp":
                (stage / asset.name).rename(prepared / "yt-dlp.exe")
            else:
                extracted = stage / "extracted"
                self._extract_safe(stage / asset.name, extracted, token)
                for filename in COMPONENT_FILES[name]:
                    source = self._find_file(extracted, filename)
                    if source is None or (name == "FFmpeg" and source.parent.name != "bin"):
                        raise ValueError("Expected executable missing from archive")
                    source.rename(prepared / filename)
            if name == "Deno":
                self._deno_checksum(stage / (asset.name.removesuffix(".zip") + ".sha256sum"),
                                    prepared / "deno.exe", asset)
            files = {filename: sha256(prepared / filename) for filename in COMPONENT_FILES[name]}
            for filename in files:
                with (prepared / filename).open("r+b") as handle:
                    os.fsync(handle.fileno())
            generation = uuid4().hex
            candidate = store.generations / generation
            # Windows can hold a directory after running its executables. Place the
            # verified bytes first, then probe while the generation is still unreferenced.
            token.check()
            prepared.rename(candidate)
            try:
                self._emit(on_progress, name, "Bileşen çalıştırılarak doğrulanıyor…", 85)
                version = self._probe(name, candidate, asset, token)
                token.check()
            except Exception:
                shutil.rmtree(candidate, ignore_errors=True)
                raise
            return {"version": version, "generation": generation, "source": asset.url,
                    "asset_sha256": asset.digest, "release": asset.tag, "files": files}

    def _probe(self, name, prepared, asset, token) -> str:
        if name == "yt-dlp":
            path = prepared / "yt-dlp.exe"
            version = self._verify_executable(path, _CLI_FLAGS, token=token)
            if version != asset.tag:
                raise ValueError("Standalone yt-dlp version differs from its release")
            return version
        self._verify_set(prepared, COMPONENT_FILES[name], token)
        path = prepared / COMPONENT_FILES[name][0]
        line = self._verify_executable(path, self.dependencies.version_args(path.name), token=token)
        version = line.split()[1 if name == "Deno" else 2]
        if name == "Deno" and (_version(version) < (2, 3, 0) or f"v{version}" != asset.tag):
            raise ValueError("Deno version does not match its release or EJS minimum")
        if name == "Deno":
            result = run_owned([str(path), "eval", "--no-config", "console.log(6 * 7)"],
                               token, timeout=15, tree=True)
            if result.returncode or result.stdout.strip() != "42":
                raise ValueError("Deno failed the offline JavaScript smoke test")
        else:
            with tempfile.TemporaryDirectory() as directory:
                clip = Path(directory) / "probe.mp4"
                encoded = run_owned([str(path), "-nostdin", "-loglevel", "error", "-f", "lavfi",
                                     "-i", "color=s=16x16:d=0.1", "-c:v", "libx264", str(clip)],
                                    token, timeout=20, tree=True)
                probed = run_owned([str(prepared / "ffprobe.exe"), "-v", "error", "-show_streams",
                                    "-of", "json", str(clip)], token, timeout=15, tree=True)
                if encoded.returncode or probed.returncode:
                    raise ValueError("FFmpeg and FFprobe failed the offline encode and probe test")
                streams = json.loads(probed.stdout).get("streams", [])
                if not any(stream.get("codec_name") == "h264" for stream in streams):
                    raise ValueError("FFprobe could not verify the staged FFmpeg output")
        return version
