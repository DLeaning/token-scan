"""DeepSeek 余额监控悬浮窗（Windows）

用法:
    python main.py

功能:
  - 始终置顶、半透明、可拖动的无边框悬浮窗
  - 定时查询各供应商：DeepSeek 余额、BigModel 积分、Kimi 余额（默认 5 分钟）
  - 余额低于阈值时余额数字变为橙色；报错时供应商名称标黄
  - 双击 = 立即刷新；右键 = 菜单（可开关各供应商）；— 最小化到托盘 / ✕ 退出

架构: 平台逻辑在 providers/ 下，新增供应商只需加一个 Provider 文件。
"""
import copy
import json
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog

# Windows 高 DPI 感知，避免字体模糊（须在创建窗口前调用）
try:
    import ctypes

    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    pass


def _app_dir() -> Path:
    """配置文件所在目录。

    PyInstaller 单文件模式下 __file__ 指向临时解压目录（退出即消失），
    必须改用 exe 自身所在目录，保证 config.json 持久化。
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = _app_dir()
sys.path.insert(0, str(BASE_DIR))

from providers.base import BalanceResult  # noqa: E402
from providers.bigmodel import BigModelProvider  # noqa: E402
from providers.deepseek import DeepSeekProvider  # noqa: E402
from providers.kimi import KimiProvider  # noqa: E402

try:
    import tray as _tray  # noqa: E402
except Exception:  # 非 Windows 或加载失败时降级为无托盘
    _tray = None

try:
    import autostart  # noqa: E402
except Exception:  # 非 Windows
    autostart = None

CONFIG_PATH = BASE_DIR / "config.json"

DEFAULT_CONFIG = {
    "refresh_interval_seconds": 300,
    "low_balance_threshold": 5.0,
    "providers": [
        {
            "enabled": True,
            "type": "deepseek",
            "name": "DeepSeek",
            "api_key": "",
            "base_url": "https://api.deepseek.com",
        },
        {
            "enabled": True,
            "type": "bigmodel",
            "name": "BigModel",
            "api_key": "",
            "base_url": "https://open.bigmodel.cn",
        },
        {
            "enabled": True,
            "type": "kimi",
            "name": "Kimi",
            "api_key": "",
            "base_url": "https://api.moonshot.cn",
        },
    ],
}

# 配色
BG_NORMAL = "#17181c"
FG = "#e8e8e8"
FG_DIM = "#9aa0a6"
FG_OK = "#7ee787"       # 正常余额：绿色
FG_ALERT = "#ff9800"    # 低余额：余额数字橙色
FG_LOW = "#ff6b6b"      # 报错：错误信息红色
FG_WARN = "#ffd54f"     # 报错：供应商名称黄色

# 字体
FONT_BAL = ("Segoe UI", 16, "bold")   # 正常余额（单行）
FONT_ERR = ("Segoe UI", 9)            # 报错信息（小字）
FONT_MULTI = ("Segoe UI", 12, "bold")  # 多行额度（上下结构）

CURRENCY_SYMBOL = {"CNY": "¥", "USD": "$"}


def load_config() -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not CONFIG_PATH.exists():
        return cfg
    data = None
    # 依次尝试常见编码，避免用户用 GBK/ANSI 编辑器保存中文名导致乱码
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding=enc))
            break
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
    if not isinstance(data, dict):
        return cfg
    # 顶层字段（providers 除外）直接覆盖
    for k, v in data.items():
        if k != "providers":
            cfg[k] = v
    # providers 按 type 合并：文件里有的覆盖默认，缺的保留默认，避免供应商/密钥意外丢失
    file_map = {p.get("type"): p for p in data.get("providers", []) if isinstance(p, dict)}
    known_types = {p.get("type") for p in cfg.get("providers", [])}
    for i, p in enumerate(cfg.get("providers", [])):
        if p.get("type") in file_map:
            cfg["providers"][i] = file_map[p["type"]]
    for p in data.get("providers", []):
        if isinstance(p, dict) and p.get("type") not in known_types:
            cfg["providers"].append(p)
    return cfg


def save_config(cfg: dict) -> None:
    # 先写临时文件再原子替换，避免写入中途崩溃导致配置损坏/丢失
    tmp = CONFIG_PATH.with_name(CONFIG_PATH.name + ".tmp")
    tmp.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tmp.replace(CONFIG_PATH)


def build_providers(cfg: dict) -> list:
    """构建全部供应商（含已关闭的），是否显示由 enabled 决定。"""
    providers = []
    for p in cfg.get("providers", []):
        ptype = p.get("type", "deepseek")
        if ptype == "deepseek":
            providers.append(DeepSeekProvider(p))
        elif ptype == "bigmodel":
            providers.append(BigModelProvider(p))
        elif ptype == "kimi":
            providers.append(KimiProvider(p))
    return providers


def _provider_cfg(cfg: dict, name: str) -> dict:
    for c in cfg.get("providers", []):
        if c.get("name") == name:
            return c
    return {}


class BalanceApp:
    def __init__(self, root: tk.Tk, cfg: dict):
        self.root = root
        self.cfg = cfg
        self.providers = build_providers(cfg)
        self.results = {}
        self.last_update = "—"
        self._fetching = False
        self._alive = True
        self._restore_pending = False  # 最小化后待恢复无边框的标志
        self._min_mode = "tray"        # 最小化方式：tray / taskbar
        self._autostart_busy = False  # 开机自启设置进行中（防重入）
        self._rows = []        # (provider_name, row_frame, name_label, balance_label)
        # 菜单勾选状态用持久 BooleanVar（临时变量会被 GC 导致勾选标记不显示）
        self._menu_vars = {}

        def _var(key, value):
            v = tk.BooleanVar(value=value)
            self._menu_vars[key] = v
            return v

        for p in self.providers:
            _var(p.name, _provider_cfg(self.cfg, p.name).get("enabled", True))
        if autostart is not None:
            _var("__autostart__", autostart.is_enabled())

        self._ensure_keys()
        self._build_ui()
        self._apply_visibility()
        self._bind()
        self._position()
        # 创建系统托盘图标（失败时降级为无托盘）
        self.tray = None
        if _tray is not None:
            try:
                self.tray = _tray.TrayIcon(
                    self.root, tooltip="余额监控",
                    on_activate=self._restore, on_menu=self._show_tray_menu,
                )
            except Exception:
                self.tray = None
        self.root.after(300, lambda: self.refresh(True))

    # ---------- 配置 / 密钥 ----------
    def _ensure_keys(self):
        for p in self.providers:
            if not getattr(p, "api_key", ""):
                key = simpledialog.askstring(
                    "API Key", f"请输入 {p.name} 的 API Key:",
                    show="*", parent=self.root,
                )
                if key and key.strip():
                    p.api_key = key.strip()
                    for c in self.cfg.get("providers", []):
                        if c.get("name") == p.name:
                            c["api_key"] = key.strip()
                    save_config(self.cfg)

    # ---------- UI ----------
    def _build_ui(self):
        r = self.root
        r.overrideredirect(True)
        r.attributes("-topmost", True)
        r.attributes("-alpha", 0.93)
        r.configure(bg=BG_NORMAL)

        self.title_frame = tk.Frame(r, bg=BG_NORMAL)
        self.title_frame.pack(fill="x", padx=12, pady=(8, 2))
        self.title_label = tk.Label(
            self.title_frame, text="余额监控", bg=BG_NORMAL,
            fg=FG_DIM, font=("Segoe UI", 10),
        )
        self.title_label.pack(side="left")
        self.close_btn = tk.Label(
            self.title_frame, text="✕", bg=BG_NORMAL, fg=FG_DIM,
            font=("Segoe UI", 10), cursor="hand2",
        )
        self.close_btn.pack(side="right")
        self.min_btn = tk.Label(
            self.title_frame, text="—", bg=BG_NORMAL, fg=FG_DIM,
            font=("Segoe UI", 10, "bold"), cursor="hand2",
        )
        self.min_btn.pack(side="right", padx=(0, 10))

        self.body = tk.Frame(r, bg=BG_NORMAL)
        self.body.pack(fill="both", expand=True, padx=14, pady=(0, 4))

        for p in self.providers:
            row = tk.Frame(self.body, bg=BG_NORMAL)
            row.pack(fill="x", pady=6)
            name_lbl = tk.Label(
                row, text=p.name, bg=BG_NORMAL, fg=FG_DIM,
                font=("Segoe UI", 10), width=12, anchor="w",
            )
            name_lbl.pack(side="left")
            bal_lbl = tk.Label(
                row, text="—", bg=BG_NORMAL, fg=FG,
                font=FONT_BAL, justify="left",
            )
            bal_lbl.pack(side="left", padx=(10, 0))
            self._rows.append((p.name, row, name_lbl, bal_lbl))

        self.footer = tk.Frame(r, bg=BG_NORMAL)
        self.footer.pack(fill="x", padx=14, pady=(0, 8))
        self.status_lbl = tk.Label(
            self.footer, text="", bg=BG_NORMAL, fg=FG_DIM,
            font=("Segoe UI", 8),
        )
        self.status_lbl.pack(anchor="w")

    # ---------- 供应商显隐 ----------
    def _enabled_providers(self) -> list:
        return [p for p in self.providers
                if _provider_cfg(self.cfg, p.name).get("enabled", True)]

    def _apply_visibility(self):
        """按 enabled 显隐各行；窗口无边框，需按内容重新计算尺寸。"""
        for name, row, _, _ in self._rows:
            on = _provider_cfg(self.cfg, name).get("enabled", True)
            if on:
                row.pack(fill="x", pady=6)
            else:
                row.pack_forget()
        # 让窗口按当前内容自适应高度（update_idletasks 确保立即生效）
        self.root.update_idletasks()
        self.root.geometry("")

    def _position(self):
        self.root.update_idletasks()
        w = self.root.winfo_reqwidth()
        h = self.root.winfo_reqheight()
        sw = self.root.winfo_screenwidth()
        x = sw - w - 20
        y = 40
        self.root.geometry(f"+{x}+{y}")

    def _bind(self):
        r = self.root
        r.bind("<Button-1>", self._start_move)
        r.bind("<B1-Motion>", self._on_move)
        r.bind("<Button-3>", self._show_menu)
        r.bind("<Double-Button-1>", lambda e: self.refresh(True))
        r.bind("<Map>", self._on_map)
        r.bind("<Unmap>", self._on_unmap)
        # 最小化 / 关闭按钮：return "break" 阻断拖拽绑定的继续传播
        self.min_btn.bind("<Button-1>", self._minimize)
        self.close_btn.bind("<Button-1>", self._close)

    # ---------- 拖动 ----------
    def _start_move(self, e):
        self._gx = e.x_root
        self._gy = e.y_root

    def _on_move(self, e):
        dx = e.x_root - self._gx
        dy = e.y_root - self._gy
        x = self.root.winfo_x() + dx
        y = self.root.winfo_y() + dy
        self.root.geometry(f"+{x}+{y}")
        self._gx = e.x_root
        self._gy = e.y_root

    # ---------- 刷新 ----------
    def refresh(self, from_user: bool = False):
        if self._fetching or not self._alive:
            return
        self._fetching = True
        if from_user:
            self.status_lbl.configure(text="正在刷新…", fg=FG_DIM)
        threading.Thread(target=self._fetch_all, daemon=True).start()

    def _fetch_all(self):
        results = {}
        for p in self._enabled_providers():
            try:
                results[p.name] = p.fetch_balance()
            except Exception as e:
                results[p.name] = BalanceResult(ok=False, name=p.name, error=str(e))
        for name, res in results.items():
            if not res.ok:
                self._log_error(name, res.error)
        if self._alive:
            self.root.after(0, lambda: self._apply(results))

    @staticmethod
    def _log_error(name, error):
        try:
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            with open(BASE_DIR / "error.log", "a", encoding="utf-8") as f:
                f.write(f"[{ts}] {name}: {error}\n")
        except Exception:
            pass

    def _apply(self, results: dict):
        self._fetching = False
        self.results = results
        self.last_update = time.strftime("%H:%M:%S")
        any_low = False

        for name, _, name_lbl, bal_lbl in self._rows:
            res = results.get(name)
            if res is None:
                continue
            if res.ok:
                entry = self._primary(res)
                if entry:
                    is_low = self._is_low(entry)
                    if is_low:
                        any_low = True
                    sym = CURRENCY_SYMBOL.get(entry.currency, entry.currency)
                    text = entry.display or f"{sym} {entry.total}"
                    name_lbl.configure(fg=FG_DIM)
                    bal_lbl.configure(
                        text=text,
                        fg=FG_ALERT if is_low else FG_OK,
                        font=FONT_MULTI if "\n" in text else FONT_BAL,
                    )
                else:
                    self._mark_error(name_lbl, bal_lbl, "返回数据为空")
            else:
                self._mark_error(name_lbl, bal_lbl, res.error or "请求失败")

        suffix = "  ·  ⚠ 低余额" if any_low else ""
        self.status_lbl.configure(
            text=f"上次更新 {self.last_update}{suffix}", fg=FG_DIM,
        )
        # 长文本（如智谱双池显示）可能变宽，让窗口自适应内容
        self.root.update_idletasks()
        self.root.geometry("")

        interval = max(10, int(self.cfg.get("refresh_interval_seconds", 300)))
        if self._alive:
            self.root.after(interval * 1000, self.refresh)

    @staticmethod
    def _primary(res: BalanceResult):
        if not res.entries:
            return None
        for e in res.entries:
            if e.currency == "CNY":
                return e
        return res.entries[0]

    def _is_low(self, entry) -> bool:
        try:
            val = float(entry.total)
        except (TypeError, ValueError):
            return False
        return val < float(self.cfg.get("low_balance_threshold", 5.0))

    def _mark_error(self, name_lbl, bal_lbl, msg):
        # 报错：供应商名称变黄，错误信息用红色小字并截断，背景不变
        if len(msg) > 20:
            msg = msg[:20] + "…"
        name_lbl.configure(fg=FG_WARN)
        bal_lbl.configure(text=f"⚠ {msg}", fg=FG_LOW, font=FONT_ERR)

    # ---------- 右键菜单 ----------
    def _build_menu(self, x, y) -> tk.Menu:
        """构建右键菜单。

        供应商开关平铺在顶部，开机自启在下方配置区；均用原生 checkbutton
        （持久 BooleanVar，勾选列由 tk 统一缩进，所有项自然对齐）。
        Windows 下菜单项被点击后整个菜单必然销毁，因此每次切换后在
        原位置重新弹出菜单，视觉上等价于不关闭，可连续点选多个。
        切换不触发刷新，等下一轮定时刷新生效（手动「立即刷新」可提前）。
        """
        # 弹出前把勾选状态同步为当前真实值
        for p in self.providers:
            self._menu_vars[p.name].set(
                _provider_cfg(self.cfg, p.name).get("enabled", True)
            )
        if autostart is not None:
            self._menu_vars["__autostart__"].set(autostart.is_enabled())

        m = tk.Menu(self.root, tearoff=0)

        def toggle(n):
            c = _provider_cfg(self.cfg, n)
            c["enabled"] = not c.get("enabled", True)
            save_config(self.cfg)
            self._apply_visibility()
            self._popup(self._build_menu(x, y), x, y)  # 原位重开

        for name, _, _, _ in self._rows:
            m.add_checkbutton(
                label=name,
                variable=self._menu_vars[name],
                onvalue=True, offvalue=False,
                command=lambda n=name: toggle(n),
            )

        m.add_separator()
        m.add_command(label="立即刷新", command=lambda: self.refresh(True))

        key_menu = tk.Menu(m, tearoff=0)
        for p in self.providers:
            key_menu.add_command(
                label=f"{p.name} API Key",
                command=lambda p=p: self._edit_key(p),
            )
        m.add_cascade(label="修改 API Key", menu=key_menu)
        m.add_command(label="设置告警阈值", command=self._edit_threshold)

        # 开机自启开关：后台线程执行（整条降级链含 UAC 等待，不能阻塞 UI 主线程）
        if autostart is not None:
            def toggle_autostart():
                if self._autostart_busy:
                    return
                self._autostart_busy = True
                turning_off = autostart.is_enabled()
                self.status_lbl.configure(
                    text=("正在关闭开机自启…" if turning_off
                          else "正在设置开机自启…如弹出 UAC 请点「是」"),
                    fg=FG_DIM,
                )

                def worker():
                    try:
                        _autostart_debug(
                            f"toggle start: turning_off={turning_off}, "
                            f"enabled_before={autostart.is_enabled()}"
                        )
                        if turning_off:
                            autostart.disable()
                        else:
                            autostart.enable()
                        _autostart_debug(
                            f"toggle end: enabled_after={autostart.is_enabled()}, "
                            f"bat={autostart.enable_bat_written()}, "
                            f"errors={autostart._last_errors}"
                        )
                    except Exception as e:
                        _autostart_debug(f"worker EXCEPTION: {type(e).__name__}: {e}")
                    finally:
                        self.root.after(0, self._autostart_done)

                threading.Thread(target=worker, daemon=True).start()

            m.add_checkbutton(
                label="开机自启",
                variable=self._menu_vars["__autostart__"],
                onvalue=True, offvalue=False,
                command=toggle_autostart,
            )

        m.add_separator()
        m.add_command(label="退出", command=self._quit)
        return m

    def _autostart_done(self):
        """开机自启设置完成（后台线程回调，主线程执行）。"""
        self._autostart_busy = False
        enabled = autostart.is_enabled()
        self._menu_vars["__autostart__"].set(enabled)
        if enabled:
            self.status_lbl.configure(text="已开启开机自启", fg=FG_OK)
            return
        if autostart.enable_bat_written():
            self.status_lbl.configure(text="开机自启需手动完成，见弹窗", fg=FG_WARN)
            messagebox.showinfo(
                "开机自启",
                "自动通道均被安全软件拦截（含 UAC 提权）。\n"
                "已生成 _autostart_setup.bat：请双击运行一次完成设置，\n"
                "然后点击菜单中的「立即刷新」或重启本程序即可看到勾选。",
            )
        else:
            self.status_lbl.configure(text="开机自启设置失败", fg=FG_LOW)
            messagebox.showerror(
                "开机自启",
                f"设置失败：{'; '.join(autostart._last_errors[-3:]) or '未知原因'}\n"
                f"详细信息已记录到程序目录 autostart_debug.log",
            )

    def _popup(self, menu, x, y):
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _show_menu(self, e):
        self._popup(self._build_menu(e.x_root, e.y_root), e.x_root, e.y_root)

    def _toggle_provider(self, name):
        """外部调用（非菜单）的切换：改配置并立即刷新。"""
        c = _provider_cfg(self.cfg, name)
        c["enabled"] = not c.get("enabled", True)
        save_config(self.cfg)
        self._apply_visibility()
        self.refresh(True)

    def _edit_key(self, p):
        key = simpledialog.askstring(
            "API Key", f"{p.name} API Key:",
            initialvalue=p.api_key, show="*", parent=self.root,
        )
        if key is None:
            return
        key = key.strip()
        p.api_key = key
        for c in self.cfg.get("providers", []):
            if c.get("name") == p.name:
                c["api_key"] = key
        save_config(self.cfg)
        self.refresh(True)

    def _edit_threshold(self):
        cur = self.cfg.get("low_balance_threshold", 5.0)
        v = simpledialog.askfloat(
            "告警阈值", "余额低于该值（元）时余额数字变橙色:",
            initialvalue=cur, parent=self.root,
        )
        if v is None:
            return
        self.cfg["low_balance_threshold"] = v
        save_config(self.cfg)
        self.refresh(True)

    # ---------- 最小化 / 托盘 ----------
    def _minimize(self, e=None):
        # 有托盘时隐藏到托盘后台（全程不动 overrideredirect，
        # 避免恢复时的样式切换在 Map 过程中触发 Tk 崩溃）；
        # 无托盘时退回任务栏最小化
        if self.tray is not None:
            self._min_mode = "tray"
            self.root.withdraw()
        else:
            self._min_mode = "taskbar"
            self.root.overrideredirect(False)
            self.root.attributes("-topmost", False)
            self.root.iconify()
        return "break"

    def _restore(self):
        """从托盘/任务栏恢复窗口。

        托盘路径：窗口全程保持无边框，只需 deiconify；
        任务栏路径：overrideredirect 已被临时关闭，需等映射完成后再恢复
        （after_idle 推迟，避免在 <Map> 处理中改样式导致 Tk 原生崩溃）。
        已在前台时直接跳过，防止双击图标两次激活产生竞态。
        """
        try:
            if self.root.state() == "normal":
                self.root.attributes("-topmost", True)
                self.root.lift()
                return
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            if self._min_mode == "taskbar":
                self.root.after_idle(
                    lambda: self.root.overrideredirect(True)
                )
        except Exception:
            pass

    def _show_tray_menu(self):
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="显示窗口", command=self._restore)
        m.add_command(label="立即刷新", command=lambda: self.refresh(True))
        m.add_separator()
        m.add_command(label="退出", command=self._quit)
        x, y = _tray.cursor_pos() if _tray else (0, 0)
        try:
            m.tk_popup(x, y)
        finally:
            m.grab_release()

    def _on_unmap(self, e=None):
        # iconify 后窗口 Unmap，标记为“待恢复无边框”
        if self._alive:
            self._restore_pending = True

    def _on_map(self, e=None):
        # 从最小化恢复后 Map：只补置顶属性，绝不在 Map 过程中切换 overrideredirect
        if self._restore_pending:
            self._restore_pending = False
            try:
                self.root.attributes("-topmost", True)
            except Exception:
                pass

    # ---------- 退出 ----------
    def _close(self, e=None):
        self._quit()
        return "break"

    def _quit(self):
        self._alive = False
        if self.tray is not None:
            try:
                self.tray.remove()
            except Exception:
                pass
        save_config(self.cfg)
        self.root.destroy()


def _single_instance_lock():
    """返回 None 表示已有实例在运行；否则返回需保活的互斥体句柄。"""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = [
            ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR,
        ]
        kernel32.GetLastError.restype = wintypes.DWORD
        handle = kernel32.CreateMutexW(None, False, "Local\\TokenScanMutex")
        if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            return None
        return handle
    except Exception:
        return True  # 非 Windows 或失败时不限制多实例


def _register_autostart_elevated():
    """提权实例：以 High token 跑完整注册链（不含 runas，避免递归弹 UAC）。"""
    ok = autostart.enable(include_runas=False)
    detail = "; ".join(autostart._last_errors) or "无错误"
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    (BASE_DIR / "autostart_debug.log").write_text(
        f"[{ts}] elevated -> {ok} | errors: {detail}", encoding="utf-8"
    )


def _autostart_debug(msg):
    """把开机自启链路的关键结果追加到 autostart_debug.log，便于远程排查。"""
    try:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(BASE_DIR / "autostart_debug.log", "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def _autostart_selftest():
    import traceback

    lines = []
    lines.append(f"frozen={getattr(sys, 'frozen', False)}")
    lines.append(f"target={autostart._target()}")
    lines.append(f"lnk={autostart._lnk_path()}")

    lines.append("--- 快捷方式机制（不含 runas，避免卡 UAC）---")
    lines.append(f"enable(no-runas) -> {autostart.enable(include_runas=False)}")
    lines.append("attempts:")
    for err in autostart._last_errors:
        lines.append(f"  - {err}")
    lines.append(f"lnk exists -> {autostart._lnk_path().exists()}")
    lines.append(f"vbs exists -> {autostart._vbs_path().exists()}")
    lines.append(f"is_enabled -> {autostart.is_enabled()}")
    lines.append(f"disable -> {autostart.disable()}")
    lines.append(f"is_enabled -> {autostart.is_enabled()}")

    lines.append("--- powershell 拉起测试 ---")
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", "echo ok"],
            creationflags=subprocess.CREATE_NO_WINDOW,
            capture_output=True, text=True, timeout=20,
        )
        lines.append(f"rc={r.returncode} stdout={r.stdout.strip()!r} stderr={r.stderr.strip()[:150]!r}")
    except Exception as e:
        lines.append(f"EXCEPTION: {type(e).__name__}: {e}")

    lines.append("--- cmd 拉起测试（写标记文件到启动文件夹）---")
    try:
        startup = str(autostart._startup_dir())
        r2 = subprocess.run(
            ["cmd", "/c", f"type nul > \"{startup}\\_cmd_test.txt\""],
            creationflags=subprocess.CREATE_NO_WINDOW,
            capture_output=True, text=True, timeout=20,
        )
        marker = (autostart._startup_dir() / "_cmd_test.txt").exists()
        lines.append(f"rc={r2.returncode} marker_exists={marker} stderr={r2.stderr.strip()[:150]!r}")
        if marker:
            (autostart._startup_dir() / "_cmd_test.txt").unlink()
    except Exception as e:
        lines.append(f"EXCEPTION: {type(e).__name__}: {e}")

    lines.append("--- exe 进程完整性级别 ---")
    try:
        import ctypes
        GetTokenInformation = ctypes.windll.advapi32.GetTokenInformation
        OpenProcessToken = ctypes.windll.advapi32.OpenProcessToken
        token = ctypes.c_void_p()
        OpenProcessToken(ctypes.windll.kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token))  # TOKEN_QUERY
        level = ctypes.c_ulong()
        ret_len = ctypes.c_ulong()
        GetTokenInformation(token, 25, ctypes.byref(level), 4, ctypes.byref(ret_len))  # TokenIntegrityLevel
        names = {0x0000: "Untrusted", 0x1000: "Low", 0x2000: "Medium", 0x3000: "High", 0x4000: "System"}
        lines.append(f"integrity level: {names.get(level.value, hex(level.value))}")
    except Exception as e:
        lines.append(f"integrity check failed: {type(e).__name__}: {e}")

    lines.append("--- exe 直接写 .txt 到启动文件夹 ---")
    try:
        tf = autostart._startup_dir() / "_exe_write_test.txt"
        tf.write_text("x", encoding="utf-8")
        lines.append("txt write: OK")
        tf.unlink()
    except Exception as e:
        lines.append(f"txt write FAILED: {type(e).__name__}: {e}")

    lines.append("--- 旧注册表机制（预期被拦截，仅记录） ---")
    try:
        import winreg
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, autostart.RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as k:
            winreg.SetValueEx(k, autostart.APP_NAME, 0, winreg.REG_SZ, "test")
        lines.append("registry write: OK")
    except Exception:
        lines.append("registry write FAILED:")
        lines.append(traceback.format_exc(limit=1))

    (BASE_DIR / "autostart_check.log").write_text(
        "\n".join(lines), encoding="utf-8"
    )


def main():
    # 提权模式：由 UAC 启动，仅写注册表后退出
    if "--register-autostart" in sys.argv:
        _register_autostart_elevated()
        return
    # 自检模式：token-scan.exe --autostart-check（写入 autostart_check.log 后退出）
    if "--autostart-check" in sys.argv:
        _autostart_selftest()
        return
    _mutex = _single_instance_lock()
    if _mutex is None:
        try:
            from tkinter import messagebox
            messagebox.showwarning(
                "余额监控", "程序已在运行（可能在系统托盘），请勿重复启动。"
            )
        except Exception:
            pass
        return
    cfg = load_config()
    root = tk.Tk()
    root.title("余额监控")
    BalanceApp(root, cfg)
    root.mainloop()


if __name__ == "__main__":
    main()
