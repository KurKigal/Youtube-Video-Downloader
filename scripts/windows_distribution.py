"""Assemble and verify the portable Windows candidate and its source materials."""

from argparse import ArgumentParser
from compression import zstd
from hashlib import file_digest
from importlib import metadata
import json
from pathlib import Path, PurePosixPath
import platform
import pyexpat
import re
from runpy import run_path
import shutil
import ssl
import sqlite3
import subprocess
import sys
import tarfile
import _elementtree
import _zstd
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pefile
from PyInstaller.archive.readers import CArchiveReader
from PySide6.QtCore import qVersion


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "packaging" / "windows"
VERSION = run_path(str(ROOT / "youtube_downloader" / "__init__.py"))["__version__"]
ZIP_NAME = f"YouTubeDownloader-v{VERSION}-windows-x64.zip"
EXE = "YouTubeDownloader.exe"
RUNTIME = {"brotli", "certifi", "charset-normalizer", "idna", "pycryptodomex", "pyside6-essentials", "requests",
           "shiboken6", "urllib3", "websockets", "yt-dlp", "yt-dlp-ejs"}
DOCS = ("LICENSE", "README.md", "CHANGELOG.md", "THIRD_PARTY_COMPONENTS.md")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def file_records(root):
    return [{"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size, "sha256": digest(path)}
            for path in sorted(root.rglob("*")) if path.is_file()]


def normalized(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def source_materials(output, cache):
    folder = output / "source"
    folder.mkdir()
    records = json.loads((CONFIG / "sources.json").read_text(encoding="utf-8"))
    for record in records:
        name = record.get("name", record["url"].rsplit("/", 1)[-1])
        target = folder / name
        if cache is not None:
            shutil.copyfile(cache / name, target)
        else:
            with urlopen(record.get("mirror", record["url"]), timeout=30) as response, target.open("xb") as stream:
                if not response.url.startswith("https://"):
                    raise ValueError("Corresponding source requires HTTPS")
                while chunk := response.read(256 * 1024):
                    if stream.tell() + len(chunk) > 150 * 1024 * 1024:
                        raise ValueError(f"Oversized corresponding-source asset {name}")
                    stream.write(chunk)
        if digest(target) != record["sha256"]:
            raise ValueError(f"Corresponding-source hash mismatch for {name}")
        record.update(path=f"source/{name}", bytes=target.stat().st_size)
    return records


def copy_notices(stage, source):
    licenses = stage / "licenses"
    licenses.mkdir()
    shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", licenses / "CPython.txt")
    openssl_notice = f"OpenSSL-{ssl.OPENSSL_VERSION.split()[1]}-LICENSE.txt"
    shutil.copyfile(source / openssl_notice, licenses / openssl_notice)
    shutil.copyfile(Path(sys.base_prefix) / "DLLs/Expat-LICENSE.txt", licenses / "Expat.txt")
    shutil.copyfile(Path(sys.base_prefix) / "DLLs/Zstandard-LICENSE.txt", licenses / "Zstandard.txt")
    for name in sorted(RUNTIME | {"pyinstaller"}):
        distribution = metadata.distribution(name)
        found = False
        for path in distribution.files or ():
            relative = PurePosixPath(path.as_posix())
            if ".." in relative.parts or not relative.parts[0].endswith(".dist-info"):
                continue
            if "licenses" in relative.parts or relative.name.lower().startswith(("license", "copying", "notice")):
                target = licenses / name / Path(*relative.parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(distribution.locate_file(path), target)
                found = True
        if not found:
            raise ValueError(f"Missing license text for {name}")
    for path in sorted(source.glob("*.tar.xz")):
        target = licenses / path.name.removesuffix(".tar.xz")
        with tarfile.open(path) as archive:
            for item in archive:
                parts = PurePosixPath(item.name).parts
                if item.isfile() and len(parts) == 3 and parts[1] == "LICENSES" and parts[2] != "..":
                    target.mkdir(exist_ok=True)
                    with archive.extractfile(item) as data, (target / parts[2]).open("xb") as stream:
                        shutil.copyfileobj(data, stream)


def inspect_payload(stage):
    paths = [path.relative_to(stage).as_posix().lower() for path in stage.rglob("*") if path.is_file()]
    banned = re.compile(r"(?i)mutagen|virtualkeyboard|qt6quick|qt6qml|ffmpeg\.exe|ffprobe\.exe|yt-dlp\.exe|deno\.exe|"
                        r"(?:^|/)(?:api-ms-win-|ext-ms-win-|ucrtbase\.dll|lib(?:ssl|crypto)-3-x64\.dll)|"
                        r"(?:^|/)(?:tests?|__pycache__|eski versiyon\.zip)(?:/|$)|\.(?:sqlite3?|db|log|pfx|ini|ico)$")
    matches = [path for path in paths if banned.search(path)]
    if matches:
        raise ValueError(f"Unexpected distribution contents: {matches}")
    if not any(path.endswith("/platforms/qwindows.dll") for path in paths):
        raise ValueError("Windows Qt desktop platform plugin missing")
    native_updates = json.loads((CONFIG / "toolchain.json").read_text(encoding="utf-8"))["native_updates"]
    if pyexpat.EXPAT_VERSION != f"expat_{native_updates['expat']['version']}" or (
        ssl.OPENSSL_VERSION.split()[1] != native_updates["openssl"]["version"]
        or zstd.zstd_version != native_updates["zstd"]["version"]
    ):
        raise ValueError("Unexpected native runtime versions")
    native_digests = {**native_updates["openssl"]["dlls"],
                      "pyexpat.pyd": digest(Path(pyexpat.__file__)),
                      "_elementtree.pyd": digest(Path(_elementtree.__file__)),
                      "_zstd.pyd": digest(Path(_zstd.__file__))}
    for name, expected in native_digests.items():
        if digest(stage / "_internal" / name) != expected:
            raise ValueError(f"Unexpected native DLL or extension: {name}")
    exe = stage / EXE
    with pefile.PE(str(exe)) as pe:
        info = pe.VS_FIXEDFILEINFO[0]
        parts = (info.FileVersionMS >> 16, info.FileVersionMS & 0xffff, info.FileVersionLS >> 16)
        if pe.FILE_HEADER.Machine != 0x8664 or ".".join(map(str, parts)) != VERSION:
            raise ValueError("Unexpected executable version or architecture")
    archive = CArchiveReader(str(exe))
    modules = archive.open_embedded_archive("PYZ.pyz").toc
    module_roots = {module.split(".", 1)[0].lower() for module in modules}
    banned_modules = {"mutagen", "pytest", "tests", "test", "pyinstaller", "setuptools", "packaging", "win32ctypes"}
    found = sorted(module_roots & banned_modules)
    if "yt_dlp" not in modules or found:
        raise ValueError(f"Unexpected frozen Python module inventory: {found}")


def verify(output):
    records = [item for item in file_records(output) if item["path"] != "SHA256SUMS.txt"]
    checksums = "".join(f"{item['sha256']}  {item['path']}\n" for item in records)
    if (output / "SHA256SUMS.txt").read_text(encoding="ascii") != checksums:
        raise ValueError("Artifact set or SHA-256 verification failed")
    with ZipFile(output / ZIP_NAME) as archive:
        bundled_manifest = archive.read("build-manifest.json")
        if bundled_manifest != (output / "build-manifest.json").read_bytes():
            raise ValueError("External and archived build manifests differ")
        manifest = json.loads(bundled_manifest)
        names = archive.namelist()
        expected = {item["path"] for item in manifest["files"]} | {"build-manifest.json"}
        if len(names) != len(expected) or set(names) != expected:
            raise ValueError("Unexpected or duplicate ZIP entries")
        for item in manifest["files"]:
            with archive.open(item["path"]) as stream:
                if archive.getinfo(item["path"]).file_size != item["bytes"] or file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                    raise ValueError(f"Archive entry hash mismatch for {item['path']}")
    print(f"Verified {ZIP_NAME} and {len(expected)} ZIP entries with recorded SHA-256 digests.")


def assemble(stage, output, sources):
    inspect_payload(stage)
    output.mkdir()
    source_records = source_materials(output, sources)
    copy_notices(stage, output / "source")
    for name in DOCS:
        shutil.copyfile(ROOT / name, stage / name)
    shutil.copyfile(CONFIG / "requirements.lock", stage / "requirements-windows.lock")

    wheels = json.loads((CONFIG / "wheels.json").read_text(encoding="utf-8"))
    for wheel in wheels:
        dist = metadata.distribution(wheel["name"])
        if dist.version != wheel["version"]:
            raise ValueError(f"Unlocked installed dependency {wheel['name']}")
        name = normalized(wheel["name"])
        wheel["role"] = "runtime" if name in RUNTIME else "bootloader" if name == "pyinstaller" else "build/test"
        wheel["license"] = dist.metadata.get("License-Expression") or dist.metadata.get("License") or "See package notices"
    runtime = {"python": platform.python_version(), "qt": qVersion(), "openssl": ssl.OPENSSL_VERSION,
               "expat": pyexpat.EXPAT_VERSION, "zstd": zstd.zstd_version,
               "sqlite": sqlite3.sqlite_version, "windows": platform.version(), "architecture": "x86_64"}
    write_json(stage / "component-inventory.json", {"runtime": runtime, "python_wheels": wheels,
               "upstream_downloads": ["FFmpeg", "FFprobe", "Deno", "yt-dlp standalone"],
               "system_prerequisites": ["Microsoft Visual C++ v14 Redistributable x64"],
               "native_files": [item for item in file_records(stage) if Path(item["path"]).suffix.lower() in {".dll", ".pyd", ".exe"}]})
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    source_inputs = [ROOT / "main.py", ROOT / "pyproject.toml", ROOT / "YouTubeDownloader.spec", ROOT / "build_release_windows.ps1",
                     Path(__file__), ROOT / "scripts/windows_native_runtime.py", *(ROOT / name for name in DOCS), *CONFIG.glob("*"),
                     *(ROOT / "youtube_downloader").rglob("*.py")]
    manifest = {"version": VERSION, "platform": "windows-x64", "format": "PyInstaller one-directory", "runtime": runtime,
                "toolchain": json.loads((CONFIG / "toolchain.json").read_text(encoding="utf-8")),
                "checkout_head_at_build": revision, "source_inputs": {path.relative_to(ROOT).as_posix(): digest(path) for path in sorted(source_inputs)},
                "corresponding_source": source_records, "files": file_records(stage)}
    write_json(stage / "build-manifest.json", manifest)
    for name in ("build-manifest.json", "component-inventory.json"):
        shutil.copyfile(stage / name, output / name)
    with ZipFile(output / ZIP_NAME, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for item in file_records(stage):
            info = ZipInfo(item["path"], (1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            with archive.open(info, "w") as stream, (stage / item["path"]).open("rb") as content:
                shutil.copyfileobj(content, stream)
    checksums = "".join(f"{item['sha256']}  {item['path']}\n" for item in file_records(output))
    (output / "SHA256SUMS.txt").write_text(checksums, encoding="ascii", newline="\n")
    verify(output)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--stage", type=Path, help="Assemble from a fresh PyInstaller output before verifying")
    parser.add_argument("--sources", type=Path, help="Optional cache of individually hash-checked source archives")
    args = parser.parse_args()
    if args.stage is None:
        verify(args.output)
    else:
        assemble(args.stage, args.output, args.sources)
