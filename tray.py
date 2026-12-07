"""Windows 系统托盘图标（零第三方依赖，基于 Shell_NotifyIcon + ctypes）。

仅 Windows 可用；main.py 中用 try/except 导入，失败时降级为无托盘。
"""
import ctypes
from ctypes import wintypes

ULONG_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t
LRESULT = LONG_PTR

WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205

NIM_ADD = 0
NIM_DELETE = 2
NIF_MESSAGE = 0x1
NIF_ICON = 0x2
NIF_TIP = 0x4

GWL_WNDPROC = -4
IDI_APPLICATION = 32512


def _load_app_icon():
    """优先加载 exe 自带图标（打包后），回退到系统默认图标。"""
    try:
        import sys
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            big = wintypes.HICON()
            # ExtractIconExW(path, index, &large, &small, count)
            n = shell32.ExtractIconExW(sys.executable, 0, ctypes.byref(big), None, 1)
            if n and big:
                return big
    except Exception:
        pass
    return user32.LoadIconW(None, IDI_APPLICATION)


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", ctypes.c_uint),
        ("uFlags", ctypes.c_uint),
        ("uCallbackMessage", ctypes.c_uint),
        ("hIcon", wintypes.HICON),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uVersion", ctypes.c_uint),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
    ]


WNDPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, ctypes.c_uint, ULONG_PTR, LONG_PTR
)

user32 = ctypes.windll.user32
shell32 = ctypes.windll.shell32

user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.CallWindowProcW.restype = LRESULT
user32.CallWindowProcW.argtypes = [
    ctypes.c_void_p, wintypes.HWND, ctypes.c_uint, ULONG_PTR, LONG_PTR,
]
user32.LoadIconW.restype = wintypes.HICON
shell32.ExtractIconExW.restype = wintypes.UINT
shell32.ExtractIconExW.argtypes = [
    wintypes.LPCWSTR, ctypes.c_int,
    ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), ctypes.c_uint,
]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]


def cursor_pos():
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


class TrayIcon:
    """给指定 tkinter 根窗口挂一个系统托盘图标。

    on_activate: 左键单击/双击图标时（在 tk 主线程）调用
    on_menu:     右键图标时调用，用于弹出菜单
    """

    def __init__(self, root, tooltip="余额监控", on_activate=None, on_menu=None):
        self.root = root
        self.on_activate = on_activate
        self.on_menu = on_menu
        self._hwnd = int(root.winfo_id())
        self._added = False
        self._orig_wndproc = None
        self._wndproc_ref = WNDPROC(self._wnd_proc)

        self._orig_wndproc = user32.SetWindowLongPtrW(
            wintypes.HWND(self._hwnd), GWL_WNDPROC,
            ctypes.cast(self._wndproc_ref, ctypes.c_void_p),
        )
        self._add(tooltip)

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAYICON:
            if lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                if self.on_activate:
                    self.root.after(0, self.on_activate)
                return 0
            if lparam == WM_RBUTTONUP:
                if self.on_menu:
                    self.root.after(0, self.on_menu)
                return 0
        return user32.CallWindowProcW(
            self._orig_wndproc, wintypes.HWND(hwnd), msg, wparam, lparam,
        )

    def _add(self, tooltip):
        icon = _load_app_icon()
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = wintypes.HWND(self._hwnd)
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = icon
        nid.szTip = tooltip
        self._added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def remove(self):
        if self._added:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = wintypes.HWND(self._hwnd)
            nid.uID = 1
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._added = False
        if self._orig_wndproc is not None:
            try:
                user32.SetWindowLongPtrW(
                    wintypes.HWND(self._hwnd), GWL_WNDPROC, self._orig_wndproc,
                )
            except Exception:
                pass
            self._orig_wndproc = None
