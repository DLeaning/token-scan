"""开机自启动：读写当前用户的注册表 Run 项（无需管理员权限）。

自动适配运行形态：
  - PyInstaller 打包后：注册 exe 自身路径
  - 脚本运行：注册 pythonw.exe + main.py（无控制台黑框）
"""
import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_NAME = "TokenScan"


def _is_frozen() -> bool:
    return getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS")


def _command() -> str:
    if _is_frozen():
        return f'"{sys.executable}"'
    # 脚本模式：用 pythonw 避免黑色控制台窗口
    main_py = Path(__file__).resolve().parent / "main.py"
    python_dir = Path(sys.executable).parent
    pythonw = python_dir / "pythonw.exe"
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" "{main_py}"'


def is_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP_NAME)
            return True
    except OSError:
        return False


def enable() -> bool:
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.SetValueEx(k, APP_NAME, 0, winreg.REG_SZ, _command())
        return True
    except Exception:
        return False


def disable() -> bool:
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.DeleteValue(k, APP_NAME)
        return True
    except FileNotFoundError:
        return True
    except Exception:
        return False


def toggle() -> bool:
    """切换开机自启，返回切换后的状态（True=已开启）。"""
    if is_enabled():
        disable()
        return False
    enable()
    return True
