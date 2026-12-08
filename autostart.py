"""开机自启动：多级降级链，尽量做到一键开启、无需手动 bat。

依次尝试（以实际落盘结果为准）：
  1. 注册表 Run 键            —— 常规软件标准做法
  2. UAC 提权（runas）重写注册表 —— 标准软件体验：用户点一次「是」
  3. schtasks 任务计划程序     —— Windows 受信任组件
  4. powershell 创建启动文件夹 .lnk
  5. 启动文件夹 .vbs
  6. 生成一次性 _autostart_setup.bat —— 兜底，需手动双击一次

自动适配运行形态：
  - PyInstaller 打包后：指向 exe 自身
  - 脚本运行：指向 pythonw.exe + main.py（无控制台黑框）
"""
import os
import subprocess
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
TASK_NAME = "TokenScan"
APP_NAME = "TokenScan"

_last_errors = []  # 记录每一级失败原因，便于诊断


def _startup_dir() -> Path:
    return Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _lnk_path() -> Path:
    return _startup_dir() / f"{APP_NAME}.lnk"


def _vbs_path() -> Path:
    return _startup_dir() / f"{APP_NAME}.vbs"


def _startup_exe() -> Path:
    return _startup_dir() / f"{APP_NAME}.exe"


def _bat_path(name: str) -> Path:
    """辅助脚本放在 exe/脚本所在目录（该目录的写入不被拦截）。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent
    return base / name


def _is_frozen() -> bool:
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def _target() -> str:
    if _is_frozen():
        return sys.executable
    # 脚本模式：用 pythonw 避免黑色控制台窗口
    main_py = Path(__file__).resolve().parent / "main.py"
    pythonw = Path(sys.executable).parent / "pythonw.exe"
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" "{main_py}"'


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


# ---------- 各通道 ----------

def enable_registry() -> bool:
    """通道 1：注册表 Run 键（常规软件标准做法）。"""
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _target())
        return True
    except Exception as e:
        _last_errors.append(f"registry: {type(e).__name__}: {e}")
        return False


def _registry_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def enable_lnk() -> bool:
    """通道 2：powershell 创建启动文件夹快捷方式。"""
    try:
        lnk = _lnk_path()
        lnk.parent.mkdir(parents=True, exist_ok=True)
        target = _target()
        workdir = str(Path(target.replace('"', "")).parent)
        script = (
            "$ws = New-Object -ComObject WScript.Shell; "
            f"$s = $ws.CreateShortcut({_ps_quote(str(lnk))}); "
            f"$s.TargetPath = {_ps_quote(target)}; "
            f"$s.WorkingDirectory = {_ps_quote(workdir)}; "
            "$s.Save()"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=30, capture_output=True, text=True,
        )
        return lnk.exists()
    except Exception as e:
        _last_errors.append(f"lnk: {type(e).__name__}: {e}")
        return False


def enable_schtasks() -> bool:
    """通道 3：任务计划程序（ONLOGON 触发，当前用户，通常无需管理员）。"""
    try:
        target = _target().replace('"', "")
        r = subprocess.run(
            ["schtasks", "/Create", "/F", "/SC", "ONLOGON",
             "/TN", TASK_NAME, "/TR", f'"{target}"'],
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=30, capture_output=True, text=True,
        )
        return r.returncode == 0
    except Exception as e:
        _last_errors.append(f"schtasks: {type(e).__name__}: {e}")
        return False


def _schtasks_exists() -> bool:
    try:
        r = subprocess.run(
            ["schtasks", "/Query", "/TN", TASK_NAME],
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=30, capture_output=True, text=True,
        )
        return r.returncode == 0
    except Exception:
        return False


def _enable_vbs() -> bool:
    """通道 4：直接写 .vbs 到启动文件夹（纯文件写入，登录时静默执行）。"""
    try:
        vbs = _vbs_path()
        vbs.parent.mkdir(parents=True, exist_ok=True)
        target = _target().replace('"', "")
        vbs.write_text(
            f'CreateObject("WScript.Shell").Run """{target}""", 1, False\n',
            encoding="utf-8",
        )
        return vbs.exists()
    except Exception as e:
        _last_errors.append(f"vbs: {type(e).__name__}: {e}")
        return False


def enable_runas() -> bool:
    """通道 5：UAC 提权重写注册表（标准软件体验：用户点一次「是」）。

    ShellExecuteW 立即返回，提权后的新实例写完注册表即退出；
    轮询 is_enabled 最多 20 秒等待用户在 UAC 弹窗上点「是」。
    """
    try:
        import ctypes
        ret = ctypes.windll.shell32.ShellExecuteW(
            None, "runas", sys.executable, "--register-autostart", None, 0
        )
        if ret <= 32:  # 用户取消 UAC（5=拒绝访问）或启动失败
            _last_errors.append(f"runas: ShellExecuteW 返回 {ret}（用户取消或失败）")
            return False
        import time
        for _ in range(40):  # 最多等 20 秒
            if is_enabled():
                return True
            time.sleep(0.5)
        _last_errors.append("runas: 等待超时，注册表仍未写入")
        return False
    except Exception as e:
        _last_errors.append(f"runas: {type(e).__name__}: {e}")
        return False


def _write_enable_bat() -> bool:
    """最终兜底：生成一次性 bat，由用户双击运行。"""
    target = _target().replace('"', "")
    startup = "%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup"
    if _is_frozen():
        body = (
            '@echo off\r\n'
            'chcp 65001 >nul\r\n'
            f'copy /Y "{target}" "{startup}\\{APP_NAME}.exe" >nul\r\n'
            'if errorlevel 1 (echo 设置失败，请截图此窗口反馈) else (echo 已开启开机自启)\r\n'
            'pause\r\n'
        )
    else:
        body = (
            '@echo off\r\n'
            'chcp 65001 >nul\r\n'
            f'powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; '
            f'$s = $ws.CreateShortcut({APP_NAME}); $s.TargetPath = \'{target}\'; '
            f"$s.Save(); $s2 = $ws.CreateShortcut(($env:APPDATA + '\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\TokenScan.lnk')); "
            '$s2.TargetPath = \'$target\'; $s2.Save()"\r\n'
            'echo 已开启开机自启\r\n'
            'pause\r\n'
        )
    try:
        _bat_path("_autostart_setup.bat").write_text(body, encoding="utf-8-sig")
        return True
    except Exception:
        return False


# ---------- 对外接口 ----------

def is_enabled() -> bool:
    return (
        _lnk_path().exists()
        or _vbs_path().exists()
        or _startup_exe().exists()
        or _schtasks_exists()
        or _registry_enabled()
    )


def enable_bat_written() -> bool:
    return _bat_path("_autostart_setup.bat").exists()


def enable(include_runas: bool = True) -> bool:
    """按降级链逐通道尝试，返回最终是否成功。每次调用重置错误记录。

    include_runas=False 时跳过 UAC 提权通道（自检用，避免无人值守时卡弹窗）。
    """
    global _last_errors
    _last_errors = []
    # 已开启则直接成功
    if is_enabled():
        return True
    steps = [enable_registry, enable_runas, enable_schtasks, enable_lnk, _enable_vbs]
    if include_runas:
        steps.append(enable_runas)
    for step in steps:
        if step():
            _last_errors = []
            return True
    # 全部失败：生成手动 bat 兜底
    if _write_enable_bat():
        _last_errors.append("已生成 _autostart_setup.bat，可双击手动开启")
    return False


def disable() -> bool:
    ok = True
    for f in (_lnk_path(), _vbs_path(), _startup_exe()):
        try:
            f.unlink(missing_ok=True)
        except Exception:
            ok = False
    try:
        subprocess.run(
            ["schtasks", "/Delete", "/F", "/TN", TASK_NAME],
            creationflags=subprocess.CREATE_NO_WINDOW,
            timeout=30, capture_output=True, text=True,
        )
    except Exception:
        ok = False
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.DeleteValue(k, APP_NAME)
    except OSError:
        pass
    except Exception:
        ok = False
    return ok


def toggle() -> bool:
    """切换开机自启，返回切换后的状态（以实际落盘/任务存在为准）。"""
    if is_enabled():
        disable()
        return is_enabled()
    enable()
    return is_enabled()
