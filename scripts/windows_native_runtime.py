"""Update the pinned CPython runtime before freezing the Windows app."""

from argparse import ArgumentParser
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
from urllib.request import urlopen


def stage_archive(record, work, cache, paths):
    archive_path = work / record["name"]
    if cache is None:
        with urlopen(record["url"], timeout=90) as response, archive_path.open("xb") as stream:
            if not response.url.startswith("https://"):
                raise ValueError("Native build inputs require HTTPS")
            while chunk := response.read(256 * 1024):
                if stream.tell() + len(chunk) > 64 * 1024 * 1024:
                    raise ValueError("Native source archive is too large")
                stream.write(chunk)
    else:
        shutil.copyfile(cache / record["name"], archive_path)
    with archive_path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != record["sha256"]:
            raise ValueError(f"Native build input hash mismatch: {record['name']}")
    root = record["root"]
    with tarfile.open(archive_path) as archive:
        members = [item for item in archive if item.isfile()
                   and any(item.name == f"{root}/{path}" or item.name.startswith(f"{root}/{path}/") for path in paths)]
        archive.extractall(work, members=members, filter="data")
    return work / root


def compiler_environment(version):
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    installation = subprocess.check_output([
        vswhere, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
        "-property", "installationPath",
    ], encoding="mbcs").strip()
    vcvars = Path(installation) / "VC/Auxiliary/Build/vcvars64.bat"
    if not installation or not vcvars.is_file():
        raise ValueError(f"Visual Studio C++ x64 build tools {version} are required")
    cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
    if any(character in str(vcvars) for character in ('"', '%', '\r', '\n')):
        raise ValueError("Unsupported Visual Studio installation path")
    output = subprocess.check_output(
        f'"{cmd}" /d /u /c call "{vcvars}" -vcvars_ver={version} >nul && set', encoding="utf-16-le",
    )
    environment = dict(line.split("=", 1) for line in output.splitlines() if "=" in line and not line.startswith("="))
    if not environment.get("VCToolsVersion", "").startswith(version + "."):
        raise ValueError("Unexpected MSVC toolset version")
    return environment


def update_runtime(toolchain, work, cache):
    dll_dir = work / "runtime"
    dll_dir.mkdir(parents=True)
    python = stage_archive(toolchain["cpython_source"], work, cache, (
        "Include", "PC/pyconfig.h", "Modules/pyexpat.c", "Modules/_elementtree.c",
        "Modules/clinic/pyexpat.c.h", "Modules/clinic/_elementtree.c.h", "Modules/_zstd",
    ))
    expat = stage_archive(toolchain["expat"], work, cache, ("Modules/expat",)) / "Modules/expat"
    zstd = stage_archive(toolchain["zstd"], work, cache, ("lib", "LICENSE"))
    openssl = stage_archive(toolchain["openssl"], work, cache, ("amd64",)) / "amd64"
    environment = compiler_environment(toolchain["msvc"])
    compiler = Path(environment["VCToolsInstallDir"]) / "bin/Hostx64/x64/cl.exe"
    shutil.copyfile(expat / "COPYING", dll_dir / "Expat-LICENSE.txt")
    shutil.copyfile(zstd / "LICENSE", dll_dir / "Zstandard-LICENSE.txt")
    for library, digest in toolchain["openssl"]["dlls"].items():
        with (openssl / library).open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"OpenSSL DLL hash mismatch: {library}")
        shutil.copyfile(openssl / library, dll_dir / library)

    includes = (python / "PC", python / "Include", python / "Include/internal", expat, zstd / "lib")
    expat_sources = [expat / name for name in ("xcs.c", "xmlparse.c", "xmlrole.c", "xmltok.c")]
    zstd_sources = sorted((python / "Modules/_zstd").glob("*.c"))
    for part in ("common", "compress", "decompress", "dictBuilder"):
        zstd_sources.extend(sorted((zstd / "lib" / part).glob("*.c")))
    for module, sources, defines in (
        ("pyexpat", [python / "Modules/pyexpat.c", *expat_sources], ["/DPYEXPAT_EXPORTS", "/DXML_STATIC"]),
        ("_elementtree", [python / "Modules/_elementtree.c"], ["/DXML_STATIC"]),
        ("_zstd", zstd_sources, ["/DWIN32", "/DZSTD_MULTITHREAD=1", "/DZSTD_DISABLE_ASM=1"]),
    ):
        subprocess.run([
            compiler, "/nologo", "/LD", "/MD", "/O2", "/utf-8", "/Brepro", "/D_CRT_SECURE_NO_WARNINGS",
            "/DPy_BUILD_CORE_MODULE", *defines, *(f"/I{path}" for path in includes), *sources,
            "/link", "/Brepro", str(Path(sys.base_prefix) / "libs/python314.lib"), f"/OUT:{dll_dir / (module + '.pyd')}",
        ], cwd=work, env=environment, check=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("toolchain", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    update_runtime(json.loads(args.toolchain.read_text(encoding="utf-8"))["native_updates"], args.work.resolve(), args.cache)
