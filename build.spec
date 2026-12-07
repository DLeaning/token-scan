# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：token-scan 单文件 exe，无控制台，内嵌图标。

用法（在项目根目录）:
    pyinstaller build.spec --clean --noconfirm
产物: dist/token-scan.exe
"""
import os
from pathlib import Path

ROOT = Path(SPECPATH).resolve()
icon = ROOT / "icon.ico"
has_icon = icon.exists()

a = Analysis(
    [str(ROOT / "main.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=[
        "tray",
        "autostart",
        "providers",
        "providers.base",
        "providers.deepseek",
        "providers.bigmodel",
        "providers.kimi",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="token-scan",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,            # 无黑色控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon) if has_icon else None,
)
