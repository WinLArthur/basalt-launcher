"""启动器窗口层：优先 WebView2 原生窗口，回退 Edge 应用窗口 / 默认浏览器。"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
import time
import webbrowser
from ctypes import wintypes
from pathlib import Path

from . import settings as cfg

TITLE = "Basalt 启动器"
EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
WEBVIEW2_KEYS = [
    (r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "pv"),
    (r"Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}", "pv"),
]

# 内置 WebView2 窗口的关闭选择与悬浮窗（只在 native 窗口模式下存在）
FLOAT_OPACITY_DEFAULT = 0.92
FLOAT_OPACITY_MIN = 0.30
FLOAT_OPACITY_STEPS = (100, 90, 80, 70, 60, 50, 40, 30)
_NATIVE: dict = {
    "main": None, "float": None, "exiting": False,
    "opacity": FLOAT_OPACITY_DEFAULT, "menu": None,
    "tray": None, "tray_menu": None, "labels": {},
    "style": "square",
}


def _clamp_opacity(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return FLOAT_OPACITY_DEFAULT
    if value > 1:
        value /= 100.0
    return max(FLOAT_OPACITY_MIN, min(1.0, value))


def _stored_float_opacity() -> float:
    try:
        return _clamp_opacity(cfg.load().get("float_opacity", FLOAT_OPACITY_DEFAULT))
    except Exception:      # noqa: BLE001
        return FLOAT_OPACITY_DEFAULT


def _stored_float_style() -> str:
    try:
        style = str(cfg.load().get("float_style") or "square")
    except Exception:      # noqa: BLE001
        return "square"
    return style if style in ("square", "top") else "square"


FLOAT_CORNER_RADIUS = 24
SNAP_MARGIN = 0
SNAP_THRESHOLD = 48


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


def _primary_work_area() -> tuple[int, int, int, int]:
    rect = wintypes.RECT()
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        return rect.left, rect.top, rect.right, rect.bottom
    except Exception:      # noqa: BLE001
        return 0, 0, 1920, 1032


def _monitor_work_area(hwnd: int) -> tuple[int, int, int, int]:
    """当前窗口所在显示器的工作区（物理像素，已排除任务栏）。"""
    try:
        user32 = ctypes.windll.user32
        hmon = user32.MonitorFromWindow(wintypes.HWND(hwnd), 2)   # MONITOR_DEFAULTTONEAREST
        info = _MonitorInfo()
        info.cbSize = ctypes.sizeof(_MonitorInfo)
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            work = info.rcWork
            return work.left, work.top, work.right, work.bottom
    except Exception:      # noqa: BLE001
        pass
    return _primary_work_area()


def _shape_float_window(hwnd: int, width: int, height: int) -> None:
    """Windows 11 平滑圆角 + Win32 区域兜底（两种形态统一 24px 大圆角）。"""
    try:
        pref = ctypes.c_int(2)      # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), 33, ctypes.byref(pref), ctypes.sizeof(pref))
        # DWMWA_BORDER_COLOR = DWMWA_COLOR_NONE (-2)：不要 Windows 画在圆角外的系统边框
        none = ctypes.c_int(-2)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), 34, ctypes.byref(none), ctypes.sizeof(none))
    except Exception:      # noqa: BLE001
        pass
    try:
        radius = FLOAT_CORNER_RADIUS
        region = ctypes.windll.gdi32.CreateRoundRectRgn(
            0, 0, width + 1, height + 1, radius * 2, radius * 2)
        ctypes.windll.user32.SetWindowRgn(wintypes.HWND(hwnd), region, True)
    except Exception as exc:      # noqa: BLE001
        log(f"设置悬浮窗圆角失败：{exc}")


def _float_geometry(style: str) -> tuple[int, int, int, int]:
    """窗口外框像素 (x, y, w, h)：square 右下角 128×128；top 顶部居中 480×76。"""
    try:
        scale = dpi_scale()
        left, top, right, bottom = _primary_work_area()
        margin = int(SNAP_MARGIN * scale)
        w_top, h_top = int(480 * scale), int(76 * scale)
        w_sq, h_sq = int(128 * scale), int(128 * scale)
        if style == "top":
            return int((left + right - w_top) / 2), top + margin, w_top, h_top
        return right - w_sq - margin, bottom - h_sq - margin, w_sq, h_sq
    except Exception:      # noqa: BLE001
        if style == "top":
            return 720, 12, 480, 76
        return 1780, 892, 128, 128


def _snap_float_window() -> bool:
    """拖动结束后，靠近当前显示器边缘就把悬浮窗吸附过去（贴边、无留边）。"""
    # 鼠标左键仍按着（还在拖）时不要抢位置；松手后的 mouseup / 尾随定时器会再来。
    try:
        if ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000:
            return False
    except Exception:      # noqa: BLE001
        pass
    float_win = _NATIVE.get("float")
    if not float_win:
        return False
    try:
        form = float_win.native
        if form is None:
            return False
        from System import Action
        hwnd = int(form.Handle.ToInt64())
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        left, top, right, bottom = _monitor_work_area(hwnd)
        scale = dpi_scale()
        margin = int(SNAP_MARGIN * scale)
        threshold = int(SNAP_THRESHOLD * scale)
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        x, y = rect.left, rect.top
        if x - left <= threshold:
            x = left + margin
        elif right - (x + w) <= threshold:
            x = right - w - margin
        if y - top <= threshold:
            y = top + margin
        elif bottom - (y + h) <= threshold:
            y = bottom - h - margin
        if x == rect.left and y == rect.top:
            return False

        def move_now() -> None:
            ctypes.windll.user32.SetWindowPos(
                wintypes.HWND(hwnd), 0, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010)

        form.Invoke(Action(move_now))
        return True
    except Exception as exc:      # noqa: BLE001
        log(f"悬浮窗边缘吸附失败：{exc}")
        return False


def _apply_float_style(style: str, persist: bool = True) -> str:
    """切换悬浮窗形态：square（右下角方形）或 top（顶部居中横向条）。"""
    style = style if style in ("square", "top") else "square"
    _NATIVE["style"] = style
    float_win = _NATIVE.get("float")
    if float_win is not None:
        try:
            form = float_win.native
            if form is not None:
                from System import Action
                x, y, w, h = _float_geometry(style)
                hwnd = int(form.Handle.ToInt64())

                def move_resize() -> None:
                    # SWP_NOZORDER | SWP_NOACTIVATE：保持在最前，不抢焦点
                    _shape_float_window(hwnd, w, h)
                    ctypes.windll.user32.SetWindowPos(hwnd, 0, x, y, w, h, 0x0004 | 0x0010)
                    _shape_float_window(hwnd, w, h)

                form.Invoke(Action(move_resize))
                script = (
                    "window.__basaltSetFloatStyle && "
                    f"window.__basaltSetFloatStyle('{style}')"
                )
                threading.Thread(target=lambda: float_win.run_js(script), daemon=True).start()
        except Exception as exc:      # noqa: BLE001
            log(f"切换悬浮窗形态失败：{exc}")
    if persist:
        try:
            current = cfg.load()
            current["float_style"] = style
            cfg.save(current)
        except Exception as exc:      # noqa: BLE001
            log(f"保存悬浮窗形态失败：{exc}")
    return style


def _apply_float_opacity(percent: float | int, persist: bool = True) -> float:
    """设置悬浮窗整体透明度（30%–100%）；percent 可为 0.3 或 30 两种写法。"""
    target = _clamp_opacity(percent)
    _NATIVE["opacity"] = target
    float_win = _NATIVE.get("float")
    if float_win is not None:
        try:
            form = float_win.native
            if form is not None:
                from System import Action
                form.Invoke(Action(lambda: setattr(form, "Opacity", target)))
        except Exception as exc:      # noqa: BLE001
            log(f"设置悬浮窗透明度失败：{exc}")
    if persist:
        try:
            current = cfg.load()
            current["float_opacity"] = round(target, 2)
            cfg.save(current)
        except Exception as exc:      # noqa: BLE001
            log(f"保存悬浮窗透明度失败：{exc}")
    return target


def _set_show_in_taskbar(window, show: bool) -> None:
    """Remove/restore a native window's taskbar button (live, on the UI thread)."""
    if not window:
        return
    try:
        form = window.native
        if form is None:
            return
        from System import Action
        form.Invoke(Action(lambda: setattr(form, "ShowInTaskbar", bool(show))))
    except Exception as exc:      # noqa: BLE001
        log(f"设置任务栏图标失败：{exc}")


def _hide_tray(dispose: bool = False) -> None:
    tray = _NATIVE.get("tray")
    if tray is None:
        return
    main_win = _NATIVE.get("main")
    form = main_win.native if main_win else None

    def act() -> None:
        try:
            tray.Visible = False
            if dispose:
                tray.Dispose()
        except Exception as exc:      # noqa: BLE001
            log(f"隐藏托盘图标失败：{exc}")

    try:
        if form is not None:
            from System import Action
            form.Invoke(Action(act))
        else:
            act()
    except Exception as exc:      # noqa: BLE001
        log(f"隐藏托盘图标失败：{exc}")
    if dispose:
        _NATIVE["tray"] = None
        _NATIVE["tray_menu"] = None


def _ensure_tray_icon() -> None:
    """最小化时在系统托盘（右下角通知区域）显示图标；单击恢复主界面。"""
    main_win = _NATIVE.get("main")
    if not main_win:
        return
    form = main_win.native
    if form is None:
        return
    try:
        from System import Action

        def act() -> None:
            tray = _NATIVE.get("tray")
            if tray is not None:
                tray.Visible = True
                return
            try:
                from System.Windows.Forms import (
                    ContextMenuStrip, MouseButtons, NotifyIcon, ToolStripMenuItem, ToolStripSeparator,
                )

                tray = NotifyIcon()
                tray.Icon = form.Icon
                tray.Text = TITLE
                labels = _NATIVE.get("labels") or {}
                menu = ContextMenuStrip()
                expand = ToolStripMenuItem(labels.get("expand") or "展开主界面")
                expand.Click += lambda sender, args: restore_main_window()
                menu.Items.Add(expand)
                menu.Items.Add(ToolStripSeparator())
                quit_item = ToolStripMenuItem(labels.get("quit") or "彻底退出")
                quit_item.Click += lambda sender, args: _exit_launcher()
                menu.Items.Add(quit_item)
                tray.ContextMenuStrip = menu

                def on_click(sender, args):
                    try:
                        if args.Button == MouseButtons.Left:
                            restore_main_window()
                    except Exception as exc:      # noqa: BLE001
                        log(f"托盘点击处理失败：{exc}")

                tray.MouseClick += on_click
                tray.Visible = True
                _NATIVE["tray"] = tray
                _NATIVE["tray_menu"] = menu
            except Exception as exc:      # noqa: BLE001
                log(f"创建托盘图标失败：{exc}")

        form.Invoke(Action(act))
    except Exception as exc:      # noqa: BLE001
        log(f"创建托盘图标失败：{exc}")


def _show_float_menu(expand_label: str, opacity_label: str, quit_label: str,
                     style_label: str = "", square_label: str = "",
                     top_label: str = "") -> bool:
    """在鼠标位置弹出 WinForms 右键菜单：展开、透明度子菜单、退出。"""
    float_win = _NATIVE.get("float")
    if not float_win:
        return False
    try:
        from System import Action
        from System.Windows.Forms import ContextMenuStrip, Cursor, ToolStripMenuItem, ToolStripSeparator

        form = float_win.native
        if form is None:
            return False
        if expand_label or opacity_label or quit_label or style_label:
            _NATIVE["labels"] = {
                "expand": expand_label or "展开主界面",
                "opacity": opacity_label or "透明度",
                "quit": quit_label or "彻底退出",
                "style": style_label or "悬浮窗形态",
                "square": square_label or "方形 · 右下角",
                "top": top_label or "顶部横条 · 居中",
            }
        menu = ContextMenuStrip()
        expand = ToolStripMenuItem(expand_label or "展开主界面")
        expand.Click += lambda sender, args: restore_main_window()
        menu.Items.Add(expand)
        menu.Items.Add(ToolStripSeparator())

        current_style = _NATIVE.get("style", "square")
        style_menu = ToolStripMenuItem(style_label or "悬浮窗形态")
        for value, text in (("square", square_label or "方形 · 右下角"),
                            ("top", top_label or "顶部横条 · 居中")):
            item = ToolStripMenuItem(text)
            item.Checked = (current_style == value)
            item.Click += (lambda sender, args, s=value: _apply_float_style(s))
            style_menu.DropDownItems.Add(item)
        menu.Items.Add(style_menu)

        current = int(round(float(_NATIVE.get("opacity", FLOAT_OPACITY_DEFAULT)) * 100))
        opacity_menu = ToolStripMenuItem(f"{opacity_label or '透明度'} ({current}%)")
        for pct in FLOAT_OPACITY_STEPS:
            item = ToolStripMenuItem(f"{pct}%")
            item.Checked = (pct == current)
            item.Click += (lambda sender, args, p=pct: _apply_float_opacity(p / 100.0))
            opacity_menu.DropDownItems.Add(item)
        menu.Items.Add(opacity_menu)
        menu.Items.Add(ToolStripSeparator())

        quit_item = ToolStripMenuItem(quit_label or "彻底退出")
        quit_item.Click += lambda sender, args: _exit_launcher()
        menu.Items.Add(quit_item)
        _NATIVE["menu"] = menu

        def show_now() -> None:
            menu.Show(Cursor.Position)

        form.Invoke(Action(show_now))
        return True
    except Exception as exc:      # noqa: BLE001
        log(f"悬浮窗右键菜单失败：{exc}")
        return False


class _NativeBridge:
    """暴露给主界面 / 悬浮窗页面的 window.pywebview.api。"""

    def minimize_to_float(self, expand_label: str = "", opacity_label: str = "",
                          quit_label: str = "", style_label: str = "",
                          square_label: str = "", top_label: str = "") -> bool:
        float_win = _NATIVE.get("float")
        main_win = _NATIVE.get("main")
        if not float_win or not main_win:
            return False
        try:
            if expand_label or quit_label or style_label:
                _NATIVE["labels"] = {
                    "expand": expand_label or "展开主界面",
                    "opacity": opacity_label or "透明度",
                    "quit": quit_label or "彻底退出",
                    "style": style_label or "悬浮窗形态",
                    "square": square_label or "方形 · 右下角",
                    "top": top_label or "顶部横条 · 居中",
                }
            main_win.hide()
            _set_show_in_taskbar(main_win, False)
            _set_show_in_taskbar(float_win, False)
            _apply_float_style(_NATIVE.get("style", _stored_float_style()), persist=False)
            _apply_float_opacity(float(_NATIVE.get("opacity", FLOAT_OPACITY_DEFAULT)), persist=False)
            float_win.show()
            _ensure_tray_icon()
            return True
        except Exception as exc:      # noqa: BLE001
            log(f"最小化到悬浮窗失败：{exc}")
            return False

    def show_main(self) -> bool:
        return restore_main_window()

    def exit_launcher(self) -> bool:
        return _exit_launcher()

    def snap_float_window(self) -> bool:
        return _snap_float_window()

    def show_float_menu(self, expand_label: str = "", opacity_label: str = "",
                        quit_label: str = "", style_label: str = "",
                        square_label: str = "", top_label: str = "") -> bool:
        return _show_float_menu(expand_label, opacity_label, quit_label,
                                style_label, square_label, top_label)


def restore_main_window() -> bool:
    """从悬浮窗回到主界面：隐藏悬浮窗，重新显示并激活主窗口。"""
    main_win = _NATIVE.get("main")
    float_win = _NATIVE.get("float")
    if not main_win:
        return False
    try:
        if float_win:
            float_win.hide()
        _hide_tray()
        _set_show_in_taskbar(float_win, False)
        _set_show_in_taskbar(main_win, True)
        main_win.show()
        main_win.restore()
        return True
    except Exception as exc:      # noqa: BLE001
        log(f"恢复主窗口失败：{exc}")
        return False


def _exit_launcher() -> bool:
    """真正退出：放行 closing 事件并销毁主窗口和悬浮窗。"""
    if _NATIVE.get("exiting"):
        return True
    _NATIVE["exiting"] = True
    _hide_tray(dispose=True)
    for key in ("float", "main"):
        win = _NATIVE.get(key)
        if not win:
            continue
        try:
            win.destroy()
        except Exception as exc:      # noqa: BLE001
            log(f"关闭窗口失败：{exc}")
    return True


def _on_main_closing() -> bool:
    """拦截右上角关闭：页面上先让用户选择最小化到悬浮窗或彻底退出。"""
    if _NATIVE.get("exiting"):
        return True
    main_win = _NATIVE.get("main")
    if not main_win or not main_win.events.loaded.is_set():
        return True
    # 不能在 WinForms 的 FormClosing 事件里同步 evaluate_js（会等同一个 UI 线程）。
    def ask() -> None:
        try:
            main_win.run_js("window.__basaltShowCloseChoice && window.__basaltShowCloseChoice()")
        except Exception as exc:      # noqa: BLE001
            log(f"显示关闭选择失败：{exc}")

    threading.Thread(target=ask, daemon=True).start()
    return False


def _on_float_closing() -> bool:
    """悬浮窗关闭（Alt+F4 等）时回主界面；彻底退出由悬浮窗上的退出按钮负责。"""
    if _NATIVE.get("exiting"):
        return True
    if _NATIVE.get("main"):
        restore_main_window()
    return False


_FLOAT_SNAP_TIMER = None


def _on_float_moved(window, x=None, y=None) -> None:
    """拖动时会持续收到 moved；尾随防抖，松手/暂停后尝试边缘吸附。"""
    global _FLOAT_SNAP_TIMER
    if _NATIVE.get("exiting"):
        return
    try:
        if _FLOAT_SNAP_TIMER is not None:
            _FLOAT_SNAP_TIMER.cancel()
        timer = threading.Timer(0.35, _snap_float_window)
        timer.daemon = True
        timer.start()
        _FLOAT_SNAP_TIMER = timer
    except Exception:      # noqa: BLE001
        pass


def _after_gui_start() -> None:
    """GUI 线程就绪后，把悬浮窗做成不在任务栏出现的置顶小工具窗。"""
    float_win = _NATIVE.get("float")
    if not float_win:
        return
    try:
        form = float_win.native
        if form is None:
            return
        from System import Action      # pythonnet；只在 WebView2 原生窗口路径里可用

        def apply() -> None:
            form.ShowInTaskbar = False
            form.TopMost = True
            form.Opacity = float(_NATIVE.get("opacity", FLOAT_OPACITY_DEFAULT))

        form.Invoke(Action(apply))
    except Exception as exc:      # noqa: BLE001
        log(f"悬浮窗样式初始化失败（可忽略）：{exc}")


def log(message: str) -> None:
    from .main import log as _log      # 延迟导入，避免循环依赖
    _log(message)


# ---------- DPI ----------
def enable_dpi_awareness() -> None:
    """进程级 per-monitor DPI 感知。

    不设置的话，WebView2 会按显示器 DPI（例如 300%）渲染，而窗口按虚拟化的
    96 DPI 尺寸创建，页面会被放大三倍、只露出左上角。
    """
    if sys.platform != "win32":
        return
    try:
        # PER_MONITOR_DPI_AWARE：成功时返回 S_OK(0)
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return
    except Exception:      # noqa: BLE001
        pass
    try:
        # PER_MONITOR_AWARE_V2
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:      # noqa: BLE001
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:      # noqa: BLE001
        pass


def dpi_scale() -> float:
    if sys.platform != "win32":
        return 1.0
    try:
        return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
    except Exception:      # noqa: BLE001
        return 1.0


def window_size() -> tuple[int, int]:
    """窗口尺寸（DIP）：大屏更宽，小屏不超出可用区域。"""
    try:
        user32 = ctypes.windll.user32
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
    except Exception:      # noqa: BLE001
        return 1380, 900
    scale = dpi_scale()
    sw_dip = sw / scale
    sh_dip = sh / scale
    width = max(900, min(1560, int(sw_dip * 0.9)))
    height = max(640, min(1020, int(sh_dip * 0.86)))
    return width, height


def app_windows() -> list:
    """当前屏幕上标题为「Basalt 启动器」的窗口列表。"""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    found: list = []
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            if buf.value.strip() == TITLE:
                # 只认启动器自己的窗口：避免把资源管理器里同名文件夹/网页当成应用窗口
                cls = ctypes.create_unicode_buffer(128)
                user32.GetClassNameW(hwnd, cls, 128)
                if cls.value.startswith(("WindowsForms10", "Chrome_WidgetWin")):
                    found.append(hwnd)
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    return found


def focus_window(hwnd) -> bool:
    """把已有窗口切到前台；SetForegroundWindow 被拒绝时换 SwitchToThisWindow。"""
    try:
        user32 = ctypes.windll.user32
        user32.ShowWindow(hwnd, 9)          # SW_RESTORE
        if not user32.SetForegroundWindow(hwnd):
            try:
                user32.SwitchToThisWindow(hwnd, True)
            except Exception:      # noqa: BLE001
                pass
        try:
            user32.FlashWindow(hwnd, True)
        except Exception:      # noqa: BLE001
            pass
        return True
    except Exception:      # noqa: BLE001
        return False


def find_edge() -> str | None:
    for candidate in EDGE_CANDIDATES:
        if Path(candidate).exists():
            return candidate
    return None


# ---------- WebView2 检测 ----------
def webview2_version() -> str:
    """已安装的 WebView2 Runtime 版本；没装返回空串。"""
    try:
        import winreg
    except Exception:      # noqa: BLE001
        winreg = None
    if winreg:
        for key, value in WEBVIEW2_KEYS:
            for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(hive, key) as handle:
                        version = str(winreg.QueryValueEx(handle, value)[0] or "")
                        if version:
                            return version
                except OSError:
                    continue
    for base in (r"C:\Program Files (x86)\Microsoft\EdgeWebView\Application",
                 r"C:\Program Files\Microsoft\EdgeWebView\Application"):
        try:
            for child in sorted(Path(base).iterdir(), reverse=True):
                if (child / "msedgewebview2.exe").is_file():
                    return child.name
        except OSError:
            continue
    return ""


def native_available() -> tuple[bool, str]:
    """内置窗口是否可用：WebView2 Runtime + pywebview/pythonnet 都能导入。"""
    if sys.platform != "win32":
        return False, "仅支持 Windows"
    version = webview2_version()
    if not version:
        return False, "没有安装 WebView2 Runtime"
    try:
        import clr  # noqa: F401
        import webview  # noqa: F401
    except Exception as exc:      # noqa: BLE001
        return False, f"缺少内置窗口依赖：{exc}"
    return True, version


# ---------- 打开方式 ----------
def open_browser(url: str) -> str:
    webbrowser.open(url)
    return "browser"


def open_edge(url: str, settings: dict) -> str:
    """Edge 应用窗口；Edge 不在或没等到窗口就退回默认浏览器。"""
    edge = find_edge()
    if not edge:
        log("没有找到 Edge，改用默认浏览器")
        return open_browser(url)

    profile = cfg.DATA_DIR / "edge-profile"
    profile.mkdir(parents=True, exist_ok=True)
    # 抑制首次运行：Chromium 看到这个标记就不再走首启向导/导入流程
    try:
        (profile / "First Run").write_text("", encoding="utf-8")
    except OSError:
        pass
    width, height = window_size()
    args = [
        edge,
        f"--app={url}",
        f"--window-size={width},{height}",
        f"--user-data-dir={profile}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-sync",
        "--disable-extensions",
        "--disable-component-update",
        "--disable-background-networking",
        "--disable-features=msEdgeSidebarV2,Translate,msEdgeFirstRunExperience",
        "--disable-background-mode",
    ]
    try:
        subprocess.Popen(args, close_fds=True)
    except OSError as exc:
        log(f"Edge 启动失败，改用默认浏览器：{exc}")
        return open_browser(url)

    deadline = time.time() + 6
    while time.time() < deadline:
        windows = app_windows()
        if windows:
            focus_window(windows[0])
            return "edge"
        time.sleep(0.3)
    log("没有等到 Edge 窗口，改用默认浏览器打开界面")
    return open_browser(url)


def open_native(url: str, settings: dict) -> None:
    """WebView2 原生窗口；阻塞到窗口关闭。"""
    import webview as wv

    wv.settings["SHOW_DEFAULT_MENUS"] = False
    wv.settings["ALLOW_DOWNLOADS"] = False
    wv.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True
    wv.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False

    storage = cfg.DATA_DIR / "webview2"
    storage.mkdir(parents=True, exist_ok=True)
    icon = cfg.WEB_DIR / "icon.ico"
    width, height = window_size()
    # pywebview 按物理像素建窗，WebView2 又按显示器 DPI 设 DPR；
    # 这里把 DIP 尺寸乘上缩放，页面才不会被放大到只露出左上角。
    scale = dpi_scale()
    user32 = ctypes.windll.user32
    screen_w = user32.GetSystemMetrics(0)
    screen_h = user32.GetSystemMetrics(1)
    phys_w = min(int(width * scale), max(800, screen_w - 40))
    phys_h = min(int(height * scale), max(600, screen_h - 80))
    bridge = _NativeBridge()
    main_win = wv.create_window(
        TITLE, url,
        width=phys_w, height=phys_h,
        min_size=(int(900 * scale), int(600 * scale)),
        background_color="#f7f8fa", js_api=bridge,
    )
    float_style = _stored_float_style()
    float_url = url.rstrip("/") + f"/float.html?style={float_style}"
    # pywebview 的 WinForms 外框换算后约少 16×39 像素；请求 144×167 → 客户区约 128×128 的正方形
    float_w, float_h = 144, 167
    screen_w_dip = user32.GetSystemMetrics(0) / scale
    screen_h_dip = user32.GetSystemMetrics(1) / scale
    float_x = max(8, int(screen_w_dip - float_w - 22))
    float_y = max(8, int(screen_h_dip - float_h - 92))
    float_win = wv.create_window(
        "Basalt 悬浮窗", float_url,
        width=float_w, height=float_h, x=float_x, y=float_y,
        min_size=(80, 56), resizable=False, frameless=True,
        easy_drag=False, on_top=True, hidden=True, focus=False,
        background_color="#151922", js_api=bridge,
    )
    _NATIVE.update({"main": main_win, "float": float_win, "exiting": False,
                    "opacity": _stored_float_opacity(), "menu": None,
                    "style": float_style})
    main_win.events.closing += _on_main_closing
    float_win.events.closing += _on_float_closing
    float_win.events.moved += _on_float_moved
    log(f"窗口模式：内置 WebView2（DPI {dpi_scale():.2f}，窗口 {phys_w}x{phys_h}）")
    try:
        if icon.is_file():
            wv.start(private_mode=False, storage_path=str(storage), icon=str(icon),
                     func=_after_gui_start)
        else:
            wv.start(private_mode=False, storage_path=str(storage), func=_after_gui_start)
    finally:
        _NATIVE.update({"main": None, "float": None, "exiting": False, "menu": None})


def open_window(url: str, settings: dict) -> str:
    """按设置打开窗口；返回实际使用的方式。

    webview：阻塞到窗口关闭再返回；edge / browser / none：立即返回。
    """
    mode = str((settings or {}).get("window_mode") or "webview").strip().lower()
    if mode not in ("webview", "edge", "browser", "none"):
        mode = "webview"
    if mode == "none":
        log("窗口设置：不自动打开（仅后台服务）")
        return "none"

    if mode == "browser":
        log("窗口模式：默认浏览器标签")
        return open_browser(url)

    if mode == "webview":
        ok, why = native_available()
        if ok:
            try:
                open_native(url, settings)
                return "webview"
            except Exception as exc:      # noqa: BLE001
                log(f"内置窗口启动失败（{exc}），改用 Edge 应用窗口")
        else:
            log(f"内置窗口不可用（{why}），改用 Edge 应用窗口")

    return open_edge(url, settings)
