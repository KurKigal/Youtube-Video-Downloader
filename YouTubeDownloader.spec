# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from runpy import run_path
import sys

from PyInstaller.utils.hooks import collect_all
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)


root = Path(SPECPATH)
version = run_path(str(root / "youtube_downloader" / "__init__.py"))["__version__"]
version_parts = (*map(int, version.split(".")), 0)
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=version_parts, prodvers=version_parts, mask=0x3F, flags=0,
                      OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[StringFileInfo([StringTable("040904B0", [StringStruct(key, value) for key, value in {
        "FileDescription": "YouTube Downloader", "FileVersion": version,
        "OriginalFilename": "YouTubeDownloader.exe", "ProductName": "YouTube Downloader",
        "ProductVersion": version,
    }.items()])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])],
)

yt_datas, yt_binaries, yt_hidden = collect_all(
    "yt_dlp", include_py_files=False,
    filter_submodules=lambda name: not name.startswith("yt_dlp.__pyinstaller"),
)
ejs_datas, ejs_binaries, ejs_hidden = collect_all("yt_dlp_ejs", include_py_files=False)

a = Analysis(
    [str(root / "main.py")],
    pathex=[str(root)],
    binaries=yt_binaries + ejs_binaries,
    datas=yt_datas + ejs_datas,
    hiddenimports=yt_hidden + ejs_hidden,
    excludes=["mutagen", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtVirtualKeyboard",
              "PyInstaller", "setuptools", "packaging", "win32ctypes", "pytest", "yt_dlp.__pyinstaller"],
    module_collection_mode={"PySide6": "py", "shiboken6": "py"},
)

# Windows Widgets needs the desktop platform plugin and common thumbnail decoders.
qt_plugins = {"platforms/qwindows.dll", "imageformats/qjpeg.dll", "imageformats/qico.dll",
              "imageformats/qgif.dll", "imageformats/qwebp.dll", "imageformats/qsvg.dll",
              "iconengines/qsvgicon.dll", "styles/qmodernwindowsstyle.dll"}
system_runtime = ("vcruntime140", "msvcp140", "concrt140", "vcomp140", "api-ms-win-", "ext-ms-win-")
unneeded_binaries = {"ucrtbase.dll", "libssl-3-x64.dll", "libcrypto-3-x64.dll", "d3dcompiler_47.dll",
                     "opengl32sw.dll", "dxil.dll", "dxcompiler.dll"}
verified_roots = (Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve())


def keep_binary(entry):
    path = entry[0].replace("\\", "/").lower()
    filename = path.rsplit("/", 1)[-1]
    if filename.startswith(system_runtime) or filename in unneeded_binaries:
        return False
    if path.startswith("pyside6/plugins/") and path.removeprefix("pyside6/plugins/") not in qt_plugins:
        return False
    source = Path(entry[1]).resolve()
    if not any(source.is_relative_to(base) for base in verified_roots):
        raise ValueError(f"Native library is outside the locked build environment: {source}")
    return True


a.binaries = [entry for entry in a.binaries if keep_binary(entry)]
a.datas = [entry for entry in a.datas if "/translations/" not in entry[0].replace("\\", "/")
           or entry[0].endswith("qtbase_tr.qm")]
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True, name="YouTubeDownloader",
    console=False, upx=False, icon="NONE", version=version_info,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="YouTubeDownloader")
