# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent


hiddenimports = ["soundcard", "google.genai", "dotenv"] + collect_submodules(
    "google.genai", filter=lambda name: ".tests" not in name
)

a = Analysis(
    ["launch_gui.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[
        (str(ROOT / "ahenk/assets"), "ahenk/assets"),
        (str(ROOT / "docs/CHANGELOG.md"), "ahenk"),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "unittest",
        "test",
        "tkinter.test",
        "numpy.f2py",
        "numpy.distutils",
        "numpy.testing",
    ],

    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="Ahenk",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "ahenk/assets/ahenk.ico"),
    version="version_info.txt",
)

a_cli = Analysis(
    ["launch_cli.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "unittest",
        "test",
        "tkinter",
        "_tkinter",
        "tkinter.test",
        "ahenk.gui",
        "numpy.f2py",
        "numpy.distutils",
        "numpy.testing",
    ],
    noarchive=False,
)
pyz_cli = PYZ(a_cli.pure, a_cli.zipped_data)

exe_cli = EXE(
    pyz_cli,
    a_cli.scripts,
    a_cli.binaries,
    a_cli.zipfiles,
    a_cli.datas,
    [],
    name="Ahenk-cli",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "ahenk/assets/ahenk.ico"),
    version="version_info.txt",
)
