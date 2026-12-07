# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：token-scan 目录分发（onedir），无控制台，内嵌图标。

为什么用 onedir 而不是 onefile：
  onefile 每次启动都要把整个 Python 运行时解压到 %TEMP%\\_MEIxxxxx，
  在临时目录受限 / 磁盘紧张 / 杀软拦截的环境下会报
  "could not create temporary directory"。onedir 直接在 exe 旁的
  _internal/ 目录读取依赖，不做临时解压，启动更快、更稳。

用法（在项目根目录）:
    pyinstaller build.spec --clean --noconfirm
产物: dist/token-scan/token-scan.exe + dist/token-scan/_internal/
"""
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
    [],
    exclude_binaries=True,     # 依赖不塞进 exe，交给 COLLECT 放到 _internal/
    name="token-scan",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,                 # 关掉 UPX，降低杀软误报
    console=False,             # 无黑色控制台窗口
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(icon) if has_icon else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="token-scan",
)
