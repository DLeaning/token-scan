"""Windows 系统托盘图标（零第三方依赖，基于 Shell_NotifyIcon + ctypes）。

架构：独立线程创建 message-only 隐形窗口承载托盘图标，
事件通过线程安全队列投递给 tk 主线程轮询。
** 不劫持 tk 窗口的 WndProc ** —— 劫持 Tk 窗口过程会在 withdraw/deiconify
期间与 Tk 内部消息处理重入，触发 Tcl panic（abort → 0xc0000409 崩溃）。

仅 Windows 可用；main.py 中用 try/except 导入，失败时降级为无托盘。
"""
import ctypes
import queue
import threading
from ctypes import wintypes

WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_QUIT = 0x0012
WM_CLOSE = 0x0010

NIM_ADD = 0
NIM_DELETE = 2
NIM_MODIFY = 1
NIF_MESSAGE = 0x1
NIF_ICON = 0x2
NIF_TIP = 0x4

IDI_APPLICATION = 32512
HWND_MESSAGE = -3          # message-only 窗口
WS_OVERLAPPED = 0x00000000
CS_VREDRAW = 0x0001
CS_HREDRAW = 0x0002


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


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", ctypes.c_uint),
        ("lpfnWndProc", ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, wintypes.HWND, ctypes.c_uint,
            ctypes.c_size_t, ctypes.c_ssize_t,
        )),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
shell32 = ctypes.windll.shell32

user32.LoadIconW.restype = wintypes.HICON
shell32.ExtractIconExW.restype = wintypes.UINT
shell32.ExtractIconExW.argtypes = [
    wintypes.LPCWSTR, ctypes.c_int,
    ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), ctypes.c_uint,
]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.RegisterClassW.restype = wintypes.ATOM
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, ctypes.c_void_p, wintypes.HINSTANCE, ctypes.c_void_p,
]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [
    wintypes.HWND, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t,
]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [
    wintypes.DWORD, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t,
]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


def cursor_pos():
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def _load_app_icon():
    """优先加载 exe 自带图标（打包后），回退到系统默认图标。"""
    try:
        if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
            big = wintypes.HICON()
            n = shell32.ExtractIconExW(sys.executable, 0, ctypes.byref(big), None, 1)
            if n and big:
                return big
    except Exception:
        pass
    return user32.LoadIconW(None, IDI_APPLICATION)


import sys  # noqa: E402


class TrayIcon:
    """系统托盘图标（独立线程 + message-only 窗口）。

    on_activate: 左键单击/双击图标时（在 tk 主线程）调用
    on_menu:     右键图标时调用，用于弹出菜单
    """

    def __init__(self, root, tooltip="余额监控", on_activate=None, on_menu=None):
        self.root = root
        self.on_activate = on_activate
        self.on_menu = on_menu
        self._queue = queue.Queue()
        self._events = []
        self._hwnd = None
        self._thread_id = 0
        self._alive = True
        self._added = False
        self._tooltip = tooltip
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(3)
        # tk 主线程轮询事件队列
        root.after(50, self._poll)

    # ---- 托盘线程 ----
    def _run(self):
        self._thread_id = kernel32.GetCurrentThreadId()
        wndproc_ref = WNDCLASSW._fields_[1][1](self._wnd_proc)  # 保持引用防 GC
        self._wndproc_ref = wndproc_ref

        wc = WNDCLASSW()
        wc.style = CS_VREDRAW | CS_HREDRAW
        wc.lpfnWndProc = wndproc_ref
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = "TokenScanTrayWnd"
        if not user32.RegisterClassW(ctypes.byref(wc)):
            self._ready.set()
            return

        self._hwnd = user32.CreateWindowExW(
            0, "TokenScanTrayWnd", "", WS_OVERLAPPED,
            0, 0, 0, 0, wintypes.HWND(HWND_MESSAGE), None,
            wc.hInstance, None,
        )
        if not self._hwnd:
            self._ready.set()
            return

        icon = _load_app_icon()
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = icon
        nid.szTip = self._tooltip
        self._added = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        self._ready.set()

        msg = MSG()
        while self._alive:
            r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if r <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TRAYICON and self._alive:
            if lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._queue.put("activate")
                return 0
            if lparam == WM_RBUTTONUP:
                self._queue.put("menu")
                return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ---- tk 主线程 ----
    def _poll(self):
        if not self._alive:
            return
        try:
            while True:
                kind = self._queue.get_nowait()
                if kind == "activate" and self.on_activate:
                    self.on_activate()
                elif kind == "menu" and self.on_menu:
                    self.on_menu()
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    def remove(self):
        self._alive = False
        if self._added:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self._hwnd
            nid.uID = 1
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
            self._added = False
        if self._hwnd:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
