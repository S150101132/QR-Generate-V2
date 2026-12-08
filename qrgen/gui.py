"""Modern (CustomTkinter) GUI for the QR compression/generation tool.

Design principles:
- Complexity stays in the system, never pushed to the user.
- Non-blocking feedback (inline states + undoable floating toast) instead of modal alerts.
- Unified, interruptible, reduced-motion-aware motion language across state transitions.
"""

import ctypes
import io
import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk
from customtkinter.windows.widgets.scaling import ScalingTracker
from PIL import Image, ImageDraw, ImageTk
from tkinterdnd2 import DND_FILES, TkinterDnD

from . import beep, core

ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")

APP_ICON = Path(__file__).resolve().parent / "assets" / "app.ico"
DS4608_ASSETS_DIR = Path(__file__).resolve().parent / "assets" / "ds4608"
# Own taskbar identity: without it every pythonw.exe GUI groups under one Python button/icon.
APP_USER_MODEL_ID = "QRGenerator.App"

UI_FONT_FAMILY = "Microsoft YaHei UI"
MONO_FONT_FAMILY = "Consolas"

# Menu choices. The default/recommended value is marked 推荐.
VERSION_CHOICES = (20, 22, 25, 28, 30)
VERSION_MIN, VERSION_MAX = core.VERSION_MIN, core.VERSION_MAX
DEFAULT_VERSION = core.DEFAULT_VERSION
VERSION_LABELS = {20: "轻快", 22: "标准", 25: "均衡", 28: "高密", 30: "超高密"}
EC_CHOICES = (("L", "L（7% 容错）"), ("M", "M（15% 容错）"), ("Q", "Q（25% 容错）"), ("H", "H（30% 容错）"))
DEFAULT_EC = core.DEFAULT_EC
COMPRESS_CHOICES = (("auto", "自动（仅在变小时压缩）"), ("on", "始终压缩"), ("off", "不压缩"))
COMPRESS_LABELS = {"auto": "自动", "on": "开启", "off": "关闭"}
DEFAULT_COMPRESS = "auto"
PREVIEW_AUTO = 0  # fit the preview area
PREVIEW_CHOICES = ((PREVIEW_AUTO, "适应窗口"), (300, "300 px"), (450, "450 px"), (600, "600 px"))
APPEARANCE_CHOICES = (("system", "跟随系统"), ("light", "浅色模式"), ("dark", "深色模式"))
DEFAULT_APPEARANCE = "system"
PREVIEW_PAD = 16

# Thresholds for smooth responsiveness
AUTO_GEN_TEXT_LIMIT = 15 * 1024  # <= 15 KB text auto-generates after a brief typing pause
ASYNC_GEN_BYTES = 8 * 1024       # > 8 KB runs off the UI thread so the window never freezes
NARROW_BREAKPOINT = 760          # switch side-by-side to stacked layout below this width

# Unified motion timing tokens (aligned with web/style.css)
DUR_MICRO = 110
DUR_STANDARD = 180
DUR_ENTER = 220
DUR_EXIT = 140
DUR_SPRING = 280
FRAME_MS = 16

# Cohesive light/dark design tokens (aligned 1:1 with the companion web receiver palette)
COLOR_BG = ("#F1F5F9", "#0F1117")
COLOR_CARD = ("#FFFFFF", "#181B22")
COLOR_CARD_BORDER = ("#E2E8F0", "#272C38")
COLOR_INSET = ("#F8FAFC", "#11141B")
COLOR_INSET_BORDER = ("#CBD5E1", "#2D3342")

COLOR_TEXT_PRIMARY = ("#0F172A", "#F1F5F9")
COLOR_TEXT_SECONDARY = ("#475569", "#94A3B8")
COLOR_TEXT_MUTED = ("#64748B", "#7C8798")

COLOR_ACCENT = ("#2563EB", "#3B82F6")
COLOR_ACCENT_HOVER = ("#1D4ED8", "#2563EB")
COLOR_ACCENT_SOFT = ("#EFF6FF", "#172554")
COLOR_ACCENT_BORDER = ("#BFDBFE", "#1E40AF")
COLOR_ACCENT_TEXT = ("#1D4ED8", "#93C5FD")

COLOR_SUCCESS = ("#16A34A", "#4ADE80")
COLOR_SUCCESS_SOFT = ("#ECFDF5", "#122B1D")
COLOR_SUCCESS_BORDER = ("#A7F3D0", "#1E4D33")
COLOR_SUCCESS_TEXT = ("#15803D", "#4ADE80")

COLOR_WARN = ("#D97706", "#FBBF24")
COLOR_WARN_SOFT = ("#FFFBEB", "#2C2210")
COLOR_WARN_BORDER = ("#FDE68A", "#5C4315")
COLOR_WARN_TEXT = ("#B45309", "#FCD34D")

COLOR_ERROR = ("#DC2626", "#F87171")
COLOR_ERROR_SOFT = ("#FEF2F2", "#2C1518")
COLOR_ERROR_BORDER = ("#FECACA", "#5C2228")
COLOR_ERROR_TEXT = ("#B91C1C", "#FCA5A5")

COLOR_PILL_BG = ("#F1F5F9", "#222733")
COLOR_PILL_BORDER = ("#E2E8F0", "#2F3646")

COLOR_TOAST_BG = ("#0F172A", "#1F2430")
COLOR_TOAST_BORDER = ("#1E293B", "#343C4E")
COLOR_TOAST_TEXT = ("#F8FAFC", "#F1F5F9")

SECONDARY = dict(
    fg_color=("#F8FAFC", "#222733"),
    hover_color=("#E2E8F0", "#2E3545"),
    border_width=1,
    border_color=("#CBD5E1", "#343C4E"),
    text_color=("#1E293B", "#E2E8F0"),
    text_color_disabled=("#94A3B8", "#4B5563"),
)

DANGER_SUBTLE = dict(
    fg_color=("#FFF5F5", "#24161A"),
    hover_color=("#FEE2E2", "#3B1B20"),
    border_width=1,
    border_color=("#FECACA", "#54242B"),
    text_color=("#DC2626", "#F87171"),
    text_color_disabled=("#FCA5A5", "#5C3036"),
)

PRIMARY_BTN = dict(
    fg_color=COLOR_ACCENT,
    hover_color=COLOR_ACCENT_HOVER,
    text_color="#FFFFFF",
    text_color_disabled=("#DBEAFE", "#93C5FD"),
)

ACCENT_OUTLINE = dict(
    fg_color=COLOR_ACCENT_SOFT,
    hover_color=("#DBEAFE", "#1E3A8A"),
    border_width=1,
    border_color=COLOR_ACCENT_BORDER,
    text_color=COLOR_ACCENT_TEXT,
    text_color_disabled=("#94A3B8", "#4B5563"),
)

SUCCESS_OUTLINE = dict(
    fg_color=COLOR_SUCCESS_SOFT,
    hover_color=COLOR_SUCCESS_SOFT,
    border_width=1,
    border_color=COLOR_SUCCESS_BORDER,
    text_color=COLOR_SUCCESS_TEXT,
)

WARN_OUTLINE = dict(
    fg_color=COLOR_WARN_SOFT,
    hover_color=("#FEF3C7", "#3B2D14"),
    border_width=1,
    border_color=COLOR_WARN_BORDER,
    text_color=COLOR_WARN_TEXT,
)


def _recommended(label: str, is_default: bool) -> str:
    return f"{label}（推荐）" if is_default else label


def _version_menu_label(version: int, ec: str = DEFAULT_EC) -> str:
    mods = 17 + 4 * version
    net_b = core.net_bytes_per_qr(version, ec)
    tag = VERSION_LABELS.get(version, "自定义")
    suffix = "，推荐" if version == DEFAULT_VERSION else ""
    return f"V{version} {tag}（{mods}×{mods}，约 {net_b} B/张{suffix}）"


def _format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    return f"{num_bytes / 1024:.1f} KB"


def _set_app_user_model_id():
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


def _system_animations_enabled() -> bool:
    """Respect Windows 'Show animations in Windows' (SPI_GETCLIENTAREAANIMATION)."""
    try:
        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
        if ok:
            return bool(enabled.value)
    except (AttributeError, OSError):
        pass
    return True


def _copy_image_to_clipboard(img: Image.Image) -> bool:
    """Copy a PIL image onto the Windows clipboard as CF_DIB (no extra dependencies)."""
    try:
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "BMP")
        dib = buf.getvalue()[14:]  # strip 14-byte BITMAPFILEHEADER

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        CF_DIB = 8
        GHND = 0x0042

        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p

        hmem = kernel32.GlobalAlloc(GHND, len(dib))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            return False
        ctypes.memmove(ptr, dib, len(dib))
        kernel32.GlobalUnlock(hmem)

        if not user32.OpenClipboard(None):
            kernel32.GlobalFree(hmem)
            return False
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(CF_DIB, hmem):
                kernel32.GlobalFree(hmem)
                return False
            return True
        finally:
            user32.CloseClipboard()
    except Exception:
        return False


def _detect_readable_text(raw: bytes) -> tuple[str, str] | None:
    """Return (decoded_text, encoding_label) if raw bytes look like plain text, else None."""
    if not raw or b"\x00" in raw:
        return None
    for enc, label in (("utf-8-sig", "UTF-8"), ("gb18030", "GBK")):
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        # Reject binary blobs that happen to decode under GB18030 by checking control-char density
        sample = text[:4096]
        if sample:
            ctrl = sum(1 for ch in sample if ord(ch) < 32 and ch not in "\r\n\t\f\v")
            if ctrl / len(sample) > 0.02:
                continue
        return text, label
    return None


def _settings_file_path() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
    return base / "QRGenerator" / "settings.json"


# --------------------------------------------------------------- easing & color
def _ease_out_quad(t: float) -> float:
    return 1.0 - (1.0 - t) * (1.0 - t)


def _ease_out_cubic(t: float) -> float:
    u = 1.0 - t
    return 1.0 - u * u * u


def _ease_out_quart(t: float) -> float:
    u = 1.0 - t
    return 1.0 - u * u * u * u


def _ease_in_cubic(t: float) -> float:
    return t * t * t


def _spring_ease(t: float) -> float:
    if t >= 1.0:
        return 1.0
    return 1.0 - math.exp(-6.0 * t) * math.cos(8.0 * t)


def _resolve_hex(color) -> str:
    if isinstance(color, (tuple, list)):
        mode = ctk.get_appearance_mode().lower()
        return color[1] if mode == "dark" else color[0]
    return str(color)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(v)))) for v in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def _lerp_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


class Animator:
    """Interruptible 60fps Tk animation scheduler with reduced-motion fallback.

    Each animation is keyed by a unique string so starting a new animation on the
    same widget/property cancels the in-flight job and blends seamlessly from the
    current live value.
    """

    def __init__(self, root: tk.Misc, enabled: bool = True):
        self.root = root
        self.enabled = enabled
        self._jobs: dict[str, str] = {}
        self._live: dict[str, object] = {}

    def _is_active(self) -> bool:
        if not self.enabled:
            return False
        try:
            if not self.root.winfo_exists():
                return False
            if self.root.state() == "withdrawn":
                return False
        except tk.TclError:
            return False
        return True

    def cancel(self, key: str):
        job = self._jobs.pop(key, None)
        if job is not None:
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass

    def cancel_all(self):
        for key in list(self._jobs.keys()):
            self.cancel(key)

    def run(self, key: str, duration_ms: int, easing, on_step, on_done=None):
        self.cancel(key)
        if duration_ms <= 0 or not self._is_active():
            on_step(1.0)
            if on_done:
                on_done()
            return

        start = time.perf_counter()
        dur_s = duration_ms / 1000.0

        def tick():
            self._jobs.pop(key, None)
            try:
                if not self.root.winfo_exists():
                    return
            except tk.TclError:
                return
            t = min(1.0, (time.perf_counter() - start) / dur_s)
            on_step(easing(t))
            if t < 1.0:
                self._jobs[key] = self.root.after(FRAME_MS, tick)
            elif on_done:
                on_done()

        self._jobs[key] = self.root.after(FRAME_MS, tick)

    def animate_float(self, key: str, from_val: float, to_val: float, duration_ms: int, easing, setter, on_done=None):
        start_val = float(self._live.get(key, from_val))
        if abs(to_val - start_val) < 1e-4 or duration_ms <= 0 or not self._is_active():
            self.cancel(key)
            self._live[key] = to_val
            setter(to_val)
            if on_done:
                on_done()
            return

        def step(p: float):
            val = start_val + (to_val - start_val) * p
            self._live[key] = val
            setter(val)

        def finish():
            self._live[key] = to_val
            setter(to_val)
            if on_done:
                on_done()

        self.run(key, duration_ms, easing, step, finish)

    def animate_color(
        self,
        key: str,
        widget,
        option: str,
        to_color,
        duration_ms: int,
        easing=_ease_out_quad,
        from_color=None,
        on_done=None,
    ):
        target_rgb = _hex_to_rgb(_resolve_hex(to_color))
        if key in self._live and isinstance(self._live[key], tuple):
            start_rgb = self._live[key]
        else:
            src = from_color if from_color is not None else widget.cget(option)
            try:
                start_rgb = _hex_to_rgb(_resolve_hex(src))
            except Exception:
                start_rgb = target_rgb

        if start_rgb == target_rgb or duration_ms <= 0 or not self._is_active():
            self.cancel(key)
            self._live[key] = target_rgb
            try:
                widget.configure(**{option: to_color})
            except tk.TclError:
                pass
            if on_done:
                on_done()
            return

        def step(p: float):
            rgb = _lerp_rgb(start_rgb, target_rgb, max(0.0, min(1.0, p)))
            self._live[key] = rgb
            try:
                widget.configure(**{option: _rgb_to_hex(rgb)})
            except tk.TclError:
                self.cancel(key)

        def finish():
            self._live[key] = target_rgb
            try:
                # Re-apply original light/dark tuple so future theme switches stay native
                widget.configure(**{option: to_color})
            except tk.TclError:
                pass
            if on_done:
                on_done()

        self.run(key, duration_ms, easing, step, finish)


class ToastBanner(ctk.CTkFrame):
    """Non-blocking bottom-center floating notification with optional action (e.g. Undo / Open folder)."""

    KIND_DOT = {
        "info": COLOR_ACCENT,
        "success": COLOR_SUCCESS,
        "warning": COLOR_WARN,
        "error": COLOR_ERROR,
    }

    def __init__(self, master, animator: Animator):
        super().__init__(
            master,
            fg_color=COLOR_TOAST_BG,
            border_width=1,
            border_color=COLOR_TOAST_BORDER,
            corner_radius=12,
        )
        self._anim = animator
        self._hide_job: str | None = None
        self._remaining_ms: int = 0
        self._started_at: float = 0.0
        self._hovered = False
        self._visible = False
        self._action_cb = None

        self._dot = ctk.CTkFrame(self, width=8, height=8, corner_radius=4, fg_color=COLOR_ACCENT)
        self._dot.pack(side="left", padx=(14, 8), pady=12)

        self._msg = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12),
            text_color=COLOR_TOAST_TEXT,
            anchor="w",
        )
        self._msg.pack(side="left", padx=(0, 12), pady=10)

        self._action_btn = ctk.CTkButton(
            self,
            text="",
            height=26,
            width=64,
            corner_radius=7,
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12, weight="bold"),
            fg_color=("#2563EB", "#3B82F6"),
            hover_color=("#1D4ED8", "#2563EB"),
            text_color="#FFFFFF",
            command=self._on_action,
        )

        self._close_btn = ctk.CTkButton(
            self,
            text="×",
            height=24,
            width=24,
            corner_radius=6,
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=13, weight="bold"),
            fg_color="transparent",
            hover_color=("#1E293B", "#2E3545"),
            text_color=("#94A3B8", "#94A3B8"),
            command=self.dismiss,
        )
        self._close_btn.pack(side="right", padx=(0, 8), pady=8)

        for w in (self, self._msg, self._dot):
            w.bind("<Enter>", self._on_enter)
            w.bind("<Leave>", self._on_leave)

    def _on_action(self):
        cb = self._action_cb
        self.dismiss()
        if cb:
            cb()

    def _on_enter(self, event=None):
        self._hovered = True
        if self._hide_job is not None:
            try:
                self.master.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None
            elapsed = int((time.perf_counter() - self._started_at) * 1000)
            self._remaining_ms = max(1200, self._remaining_ms - elapsed)

    def _on_leave(self, event=None):
        if not self._hovered or not self._visible:
            return
        self._hovered = False
        if self._remaining_ms > 0:
            self._schedule_hide(self._remaining_ms)

    def _schedule_hide(self, ms: int):
        if self._hide_job is not None:
            try:
                self.master.after_cancel(self._hide_job)
            except tk.TclError:
                pass
        self._remaining_ms = ms
        self._started_at = time.perf_counter()
        self._hide_job = self.master.after(ms, self.dismiss)

    def show(
        self,
        message: str,
        kind: str = "info",
        duration_ms: int | None = None,
        action_label: str | None = None,
        action_callback=None,
    ):
        if duration_ms is None:
            if action_label:
                duration_ms = 5500
            elif kind == "error":
                duration_ms = 4500
            else:
                duration_ms = 3000

        self._dot.configure(fg_color=self.KIND_DOT.get(kind, COLOR_ACCENT))
        self._msg.configure(text=message)
        self._action_cb = action_callback

        if action_label and action_callback:
            btn_w = max(56, len(action_label) * 14 + 22)
            self._action_btn.configure(text=action_label, width=btn_w)
            self._action_btn.pack(side="right", padx=(0, 6), pady=8)
        else:
            self._action_btn.pack_forget()

        was_visible = self._visible
        self._visible = True
        self.lift()

        def set_y(y_val: float):
            try:
                self.place(relx=0.5, rely=1.0, y=int(round(y_val)), anchor="s")
            except tk.TclError:
                pass

        if was_visible:
            # Subtle 4px micro-bump when replacing an active toast
            self._anim.animate_float("toast.y", -14.0, -20.0, 90, _ease_out_quad, set_y, on_done=lambda: (
                self._anim.animate_float("toast.y", -20.0, -18.0, 120, _ease_out_cubic, set_y)
            ))
        else:
            set_y(28.0)
            self._anim.animate_float("toast.y", 28.0, -18.0, DUR_ENTER, _ease_out_quart, set_y)

        if not self._hovered:
            self._schedule_hide(duration_ms)

    def dismiss(self):
        if self._hide_job is not None:
            try:
                self.master.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None
        if not self._visible:
            return
        self._visible = False
        self._action_cb = None

        def set_y(y_val: float):
            try:
                self.place(relx=0.5, rely=1.0, y=int(round(y_val)), anchor="s")
            except tk.TclError:
                pass

        def hide():
            if not self._visible:
                try:
                    self.place_forget()
                except tk.TclError:
                    pass

        self._anim.animate_float("toast.y", -18.0, 36.0, DUR_EXIT, _ease_in_cubic, set_y, on_done=hide)


class _PixelExactQRImage(ctk.CTkImage):
    """CTkImage wrapper that draws exact 1:1 physical pixels without BICUBIC/LANCZOS resampling."""

    def __init__(self, pil_image: Image.Image, logical_size: tuple[int, int]):
        super().__init__(light_image=pil_image, dark_image=pil_image, size=logical_size)
        self._exact_photo: ImageTk.PhotoImage | None = None

    def create_scaled_photo_image(self, widget_scaling: float, appearance_mode: str) -> ImageTk.PhotoImage:
        if self._exact_photo is None:
            self._exact_photo = ImageTk.PhotoImage(self._light_image)
        return self._exact_photo


class CustomVersionDialog(ctk.CTkToplevel):
    """Inline-validated QR Version dialog (10-35, never spawns a secondary error popup)."""

    def __init__(self, parent, current_value: int, ec_level: str, on_confirm):
        super().__init__(parent)
        self.title("自定义目标二维码版本")
        self.configure(fg_color=COLOR_BG)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self._ec_level = ec_level
        self._on_confirm = on_confirm

        card = ctk.CTkFrame(self, fg_color=COLOR_CARD, border_width=1, border_color=COLOR_CARD_BORDER, corner_radius=12)
        card.pack(fill="both", expand=True, padx=16, pady=16)

        ctk.CTkLabel(
            card,
            text=f"输入 {VERSION_MIN}–{VERSION_MAX} 之间的 QR Version",
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=14, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(16, 4))

        ctk.CTkLabel(
            card,
            text="数值越大单张容量越高、所需二维码越少，但模块更密。",
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
        ).pack(fill="x", padx=18, pady=(0, 12))

        self._var = tk.StringVar(value=str(current_value))
        self._entry = ctk.CTkEntry(
            card,
            textvariable=self._var,
            height=36,
            corner_radius=8,
            font=ctk.CTkFont(family=MONO_FONT_FAMILY, size=14),
            fg_color=COLOR_INSET,
            border_color=COLOR_INSET_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
        )
        self._entry.pack(fill="x", padx=18)

        self._hint = ctk.CTkLabel(
            card,
            text="",
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12),
            text_color=COLOR_TEXT_SECONDARY,
            anchor="w",
        )
        self._hint.pack(fill="x", padx=18, pady=(8, 12))

        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=18, pady=(0, 16))
        ctk.CTkButton(
            btns,
            text="取消",
            width=76,
            height=32,
            corner_radius=8,
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12),
            command=self.destroy,
            **SECONDARY,
        ).pack(side="right")
        self._ok_btn = ctk.CTkButton(
            btns,
            text="确定",
            width=84,
            height=32,
            corner_radius=8,
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12, weight="bold"),
            command=self._submit,
            **PRIMARY_BTN,
        )
        self._ok_btn.pack(side="right", padx=(0, 8))

        self._var.trace_add("write", lambda *_: self._validate())
        self.bind("<Return>", lambda e: self._submit())
        self.bind("<Escape>", lambda e: self.destroy())
        self._validate()

        # Center over parent window
        self.update_idletasks()
        w, h = 360, 215
        px = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        py = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
        self.geometry(f"{w}x{h}+{max(0, px)}+{max(0, py)}")
        self._entry.focus_set()
        self._entry.select_range(0, "end")

    def _validate(self) -> int | None:
        raw = self._var.get().strip()
        try:
            val = int(raw)
        except ValueError:
            val = -1
        if VERSION_MIN <= val <= VERSION_MAX:
            mods = 17 + 4 * val
            net_b = core.net_bytes_per_qr(val, self._ec_level)
            self._hint.configure(
                text=f"V{val}-{self._ec_level}：{mods}×{mods} 模块 · 单张约 {net_b} B 净载荷",
                text_color=COLOR_TEXT_SECONDARY,
            )
            self._entry.configure(border_color=COLOR_ACCENT)
            self._ok_btn.configure(state="normal")
            return val
        self._hint.configure(
            text=f"请输入 {VERSION_MIN}–{VERSION_MAX} 之间的整数",
            text_color=COLOR_ERROR_TEXT,
        )
        self._entry.configure(border_color=COLOR_ERROR)
        self._ok_btn.configure(state="disabled")
        return None

    def _submit(self):
        val = self._validate()
        if val is None:
            return
        self.destroy()
        self._on_confirm(val)


class DS4608GuideDialog(ctk.CTkToplevel):
    """Non-blocking dialog showing official Zebra DS4608 setup barcodes."""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Zebra DS4608 扫码枪优化引导（可选）")
        self.configure(fg_color=COLOR_BG)
        self.resizable(True, True)
        self.transient(parent)
        self._photo_refs: list[ctk.CTkImage] = []

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=14, pady=14)

        intro = ctk.CTkFrame(scroll, fg_color=COLOR_ACCENT_SOFT, border_width=1, border_color=COLOR_ACCENT_BORDER, corner_radius=10)
        intro.pack(fill="x", pady=(0, 12))
        ctk.CTkLabel(
            intro,
            text=(
                "以下设置条码均摘自官方手册 reference/ds4608-prg-en.pdf，均为一次性硬件参数写入；\n"
                "不改出厂设置也可直接使用 QRD2（接收端已自带大小写自动纠偏）。"
            ),
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12),
            text_color=COLOR_ACCENT_TEXT,
            justify="left",
            anchor="w",
        ).pack(fill="x", padx=14, pady=10)

        items = [
            (
                "1. 推荐提速：USB 轮询间隔设为 2 msec（约 1.5 倍速，兼顾稳定性）",
                "出厂默认 3 msec；改为 2 msec 可显著缩短长码输入耗时。\n"
                "注意：实测 1 msec 在 Windows 浏览器输入框下处理 1,400+ 字符长码时易引发 Shift 修饰键串位或重复键，故不建议对浏览器使用 1 msec。",
                "usb_polling_2ms.png",
                "p.73 · USB Polling Interval = 2 msec",
            ),
            (
                "1b. 恢复出厂稳定默认值：3 msec（零误码保障）",
                "若在 2 msec 下仍偶发 CRC20 校验拦截，请扫此条码恢复出厂默认 3 msec。",
                "usb_polling_3ms_default.png",
                "p.73 · *3 msec (Factory Default)",
            ),
            (
                "2. 屏幕反光/高密优化：Mobile Phone/Display Mode 增强",
                "提升笔记本反光屏、高分屏的首次识读率（Hand-held 与 Hands-free 双模式增强）。",
                "mobile_display_enhanced.png",
                "p.173 · Enhanced in Both Modes (3)",
            ),
            (
                "3. 可选防大写锁：USB Caps Lock Override (Enable)",
                "开启后即使键盘误按 Caps Lock，扫码枪也保持原始大小写输出。",
                "caps_lock_override.png",
                "p.70 · Override Caps Lock Key (Enable)",
            ),
        ]

        for title_text, desc_text, fname, ref_text in items:
            card = ctk.CTkFrame(scroll, fg_color=COLOR_CARD, border_width=1, border_color=COLOR_CARD_BORDER, corner_radius=10)
            card.pack(fill="x", pady=(0, 10))
            ctk.CTkLabel(
                card,
                text=title_text,
                font=ctk.CTkFont(family=UI_FONT_FAMILY, size=13, weight="bold"),
                text_color=COLOR_TEXT_PRIMARY,
                anchor="w",
            ).pack(fill="x", padx=14, pady=(12, 2))
            ctk.CTkLabel(
                card,
                text=desc_text,
                font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12),
                text_color=COLOR_TEXT_SECONDARY,
                justify="left",
                anchor="w",
                wraplength=520,
            ).pack(fill="x", padx=14, pady=(0, 8))

            img_path = DS4608_ASSETS_DIR / fname
            if img_path.is_file():
                pil_img = Image.open(img_path).convert("RGB")
                disp_w = min(360, pil_img.width)
                disp_h = max(48, round(pil_img.height * (disp_w / pil_img.width)))
                ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(disp_w, disp_h))
                self._photo_refs.append(ctk_img)
                stage = ctk.CTkFrame(card, fg_color="#FFFFFF", corner_radius=8, border_width=1, border_color=COLOR_INSET_BORDER)
                stage.pack(padx=14, pady=(0, 6))
                ctk.CTkLabel(stage, image=ctk_img, text="", fg_color="#FFFFFF").pack(padx=12, pady=8)

            ctk.CTkLabel(
                card,
                text=ref_text,
                font=ctk.CTkFont(family=MONO_FONT_FAMILY, size=11),
                text_color=COLOR_TEXT_MUTED,
                anchor="w",
            ).pack(fill="x", padx=14, pady=(0, 10))

        ctk.CTkButton(
            scroll,
            text="关闭",
            width=96,
            height=34,
            corner_radius=8,
            font=ctk.CTkFont(family=UI_FONT_FAMILY, size=12, weight="bold"),
            command=self.destroy,
            **PRIMARY_BTN,
        ).pack(pady=(4, 6))

        self.bind("<Escape>", lambda e: self.destroy())
        self.update_idletasks()
        w, h = 620, min(720, max(520, int(parent.winfo_screenheight() * 0.78)))
        px = parent.winfo_rootx() + max(0, (parent.winfo_width() - w) // 2)
        py = parent.winfo_rooty() + max(0, (parent.winfo_height() - h) // 2)
        self.geometry(f"{w}x{h}+{px}+{py}")


def _draw_qr_placeholder(bg_hex: str, fg_hex: str, accent_hex: str, size: int = 180) -> Image.Image:
    """Render a crisp minimalist QR glyph for the preview empty state."""
    img = Image.new("RGBA", (size, size), bg_hex)
    draw = ImageDraw.Draw(img)
    pad = 18
    cell = (size - 2 * pad) // 7

    def finder(gx: int, gy: int, color: str):
        x0, y0 = pad + gx * cell, pad + gy * cell
        x1, y1 = x0 + 3 * cell, y0 + 3 * cell
        draw.rounded_rectangle((x0, y0, x1, y1), radius=9, outline=color, width=5)
        draw.rounded_rectangle(
            (x0 + cell - 2, y0 + cell - 2, x0 + 2 * cell + 2, y0 + 2 * cell + 2),
            radius=4,
            fill=color,
        )

    finder(0, 0, fg_hex)
    finder(4, 0, fg_hex)
    finder(0, 4, fg_hex)

    dots = ((4, 4), (6, 4), (5, 5), (4, 6), (6, 6), (3, 2), (2, 3))
    for gx, gy in dots:
        x0, y0 = pad + gx * cell + 3, pad + gy * cell + 3
        x1, y1 = pad + (gx + 1) * cell - 3, pad + (gy + 1) * cell - 3
        color = accent_hex if (gx, gy) in ((5, 5), (6, 6)) else fg_hex
        draw.rounded_rectangle((x0, y0, x1, y1), radius=4, fill=color)

    return img


class App(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self, persist_settings: bool | None = None, animations: bool | None = None):
        _set_app_user_model_id()  # must happen before the first window is created
        super().__init__()
        self.TkdndVersion = TkinterDnD._require(self)  # load the tkdnd extension for file drag-and-drop
        if APP_ICON.exists():
            self.iconbitmap(default=str(APP_ICON))  # also stops CTk from applying its default icon
        self.title("二维码压缩生成工具")
        self.configure(fg_color=COLOR_BG)
        self._fit_window_to_screen(1220, 780)
        self.minsize(560, 500)
        # Open maximized when interactive (keep withdrawn windows withdrawn in tests)
        self.after(0, self._maybe_maximize)

        # Skip user settings persistence during unit tests so recommended defaults are always tested cleanly
        if persist_settings is None:
            persist_settings = ("unittest" not in sys.modules) and (os.environ.get("QRGEN_NO_PERSIST") != "1")
        self._persist_settings = persist_settings

        anim_enabled = _system_animations_enabled() if animations is None else animations
        self.animator = Animator(self, enabled=anim_enabled)

        self.batch = None
        self.current_index = 0
        self.selected_file: Path | None = None
        self._selected_file_text_info: tuple[str, str] | None = None
        self._image_cache: dict[tuple[str, int, int], ctk.CTkImage] = {}
        self._last_est_codes: int = 0
        self._is_stale = False
        self._layout_mode: str = "wide"  # "wide" or "narrow"

        # Timers & async generation state
        self._auto_gen_job: str | None = None
        self._resize_job: str | None = None
        self._drop_leave_job: str | None = None
        self._busy_job: str | None = None
        self._beep_listener: beep.MicBeepListener | None = None
        self._beep_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._beep_poll_job: str | None = None
        self.beep_nav = tk.BooleanVar(master=self, value=False)
        self._gen_poll_job: str | None = None
        self._gen_queue: queue.Queue = queue.Queue()
        self._gen_seq = 0
        self._is_dragging = False
        self._preview_is_white = False

        # Settings (edited through the menu bar or quick settings popup)
        self.target_version = tk.IntVar(value=DEFAULT_VERSION)
        self.ec_level = tk.StringVar(value=DEFAULT_EC)
        self.compress_mode = tk.StringVar(value=DEFAULT_COMPRESS)
        self.preview_size = tk.IntVar(value=PREVIEW_AUTO)
        self.appearance_mode = tk.StringVar(value=DEFAULT_APPEARANCE)
        self._last_fit = 0

        if self._persist_settings:
            self._load_persisted_settings()

        # Typography
        self.section_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=15, weight="bold")
        self.btn_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=12)
        self.btn_bold_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=12, weight="bold")
        self.hint_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=12)
        self.badge_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=11, weight="bold")
        self.mono_font = ctk.CTkFont(family=MONO_FONT_FAMILY, size=13)
        self.page_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=14, weight="bold")
        self.big_button_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=14, weight="bold")
        self.empty_title_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=15, weight="bold")
        self.file_title_font = ctk.CTkFont(family=UI_FONT_FAMILY, size=15, weight="bold")

        self._placeholder_img = ctk.CTkImage(
            light_image=_draw_qr_placeholder("#F8FAFC", "#CBD5E1", "#93C5FD"),
            dark_image=_draw_qr_placeholder("#11141B", "#334155", "#2563EB"),
            size=(88, 88),
        )

        self._build_widgets()
        self._build_menu()
        self.toast = ToastBanner(self, self.animator)

        self._sync_menu_states()
        self._update_settings_summary()
        self._update_input_stats()
        self._update_placeholder_visibility()
        self._show_empty_preview(animate=False)
        self._enable_file_drop(self)

        # Keyboard shortcuts (Windows standard)
        self.bind("<Return>", self._on_return)
        self.bind("<KP_Enter>", self._on_return)
        self.bind("<space>", self._on_space_nav)
        self.bind("<Control-Return>", self._on_ctrl_return)
        self.bind("<Control-KP_Enter>", self._on_ctrl_return)
        self.bind("<Right>", lambda e: self._on_arrow_nav(1))
        self.bind("<Left>", lambda e: self._on_arrow_nav(-1))
        self.bind("<Home>", lambda e: self._on_home_end(0))
        self.bind("<End>", lambda e: self._on_home_end(-1))
        self.bind("<Control-s>", self._on_ctrl_s)
        self.bind("<Control-S>", self._on_ctrl_s)
        self.bind("<Control-o>", self._on_ctrl_o)
        self.bind("<Control-O>", self._on_ctrl_o)
        self.bind("<Control-Shift-C>", self._on_ctrl_shift_c)
        self.bind("<Control-Shift-c>", self._on_ctrl_shift_c)
        self.main_area.bind("<Configure>", self._on_window_configure, add="+")

    def _maybe_maximize(self):
        try:
            if self.state() != "withdrawn":
                self.state("zoomed")
        except tk.TclError:
            pass

    def _fit_window_to_screen(self, width: int, height: int):
        """Use the preferred size, shrunk to fit the screen (both already in CTk's DPI-scaled units)."""
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        w = min(width, int(screen_w * 0.92))
        h = min(height, int(screen_h * 0.85))  # leave room for the taskbar and title bar
        x = max(0, int((screen_w - w) / 2))
        y = max(0, int((screen_h - h) / 3))
        self.geometry(f"{w}x{h}+{x}+{y}")

    # -------------------------------------------------------- persistence
    def _load_persisted_settings(self):
        path = _settings_file_path()
        if not path.is_file():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return
        if isinstance(data.get("target_version"), int) and VERSION_MIN <= data["target_version"] <= VERSION_MAX:
            self.target_version.set(data["target_version"])
        if data.get("ec_level") in core.EC_LEVELS:
            self.ec_level.set(data["ec_level"])
        if data.get("compress_mode") in core.COMPRESS_MODES:
            self.compress_mode.set(data["compress_mode"])
        if data.get("preview_size") in (PREVIEW_AUTO, 300, 450, 600):
            self.preview_size.set(data["preview_size"])
        if data.get("appearance_mode") in ("system", "light", "dark"):
            self.appearance_mode.set(data["appearance_mode"])
            ctk.set_appearance_mode(data["appearance_mode"])

    def _save_persisted_settings(self):
        if not self._persist_settings:
            return
        path = _settings_file_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "target_version": int(self.target_version.get()),
                "ec_level": self.ec_level.get(),
                "compress_mode": self.compress_mode.get(),
                "preview_size": int(self.preview_size.get()),
                "appearance_mode": self.appearance_mode.get(),
            }
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    # ---------------------------------------------------------------- menu
    def _populate_settings_menu(self, menu: tk.Menu):
        """Populate either the main 设置 menu or the bottom quick-settings popup."""
        ver_menu = tk.Menu(menu, tearoff=0)
        for ver in VERSION_CHOICES:
            ver_menu.add_radiobutton(
                label=_version_menu_label(ver, DEFAULT_EC),
                variable=self.target_version,
                value=ver,
                command=lambda: self._on_settings_changed(regenerate=True),
            )
        ver_menu.add_separator()
        ver_menu.add_command(label="自定义版本…", command=self._custom_target_version)
        menu.add_cascade(label="二维码密度（Version）", menu=ver_menu)

        ec_menu = tk.Menu(menu, tearoff=0)
        for value, label in EC_CHOICES:
            ec_menu.add_radiobutton(
                label=_recommended(label, value == DEFAULT_EC),
                variable=self.ec_level,
                value=value,
                command=lambda: self._on_settings_changed(regenerate=True),
            )
        menu.add_cascade(label="纠错等级", menu=ec_menu)

        compress_menu = tk.Menu(menu, tearoff=0)
        for value, label in COMPRESS_CHOICES:
            compress_menu.add_radiobutton(
                label=_recommended(label, value == DEFAULT_COMPRESS),
                variable=self.compress_mode,
                value=value,
                command=lambda: self._on_settings_changed(regenerate=True),
            )
        menu.add_cascade(label="压缩", menu=compress_menu)
        menu.add_separator()
        menu.add_command(label="扫码枪优化引导…", command=self._open_ds4608_guide)
        menu.add_command(label="恢复推荐设置", command=self._reset_settings)

    def _build_menu(self):
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="打开文件…", accelerator="Ctrl+O", command=self.upload_file)
        file_menu.add_command(label="导入文本到编辑区…", command=self.import_file)
        file_menu.add_separator()
        file_menu.add_command(label="生成二维码", accelerator="Ctrl+Enter", command=self.on_generate)
        file_menu.add_command(label="复制当前二维码图片", accelerator="Ctrl+Shift+C", command=self.copy_current_qr)
        file_menu.add_command(label="保存二维码到文件…", accelerator="Ctrl+S", command=self.save_to_files)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.destroy)
        menubar.add_cascade(label="文件", menu=file_menu)
        self._file_menu = file_menu

        edit = tk.Menu(menubar, tearoff=0)
        edit.add_command(label="撤销", accelerator="Ctrl+Z", command=self._text_undo)
        edit.add_command(label="重做", accelerator="Ctrl+Y", command=self._text_redo)
        edit.add_separator()
        edit.add_command(label="剪切", accelerator="Ctrl+X", command=lambda: self._raw_text.event_generate("<<Cut>>"))
        edit.add_command(label="复制", accelerator="Ctrl+C", command=lambda: self._raw_text.event_generate("<<Copy>>"))
        edit.add_command(label="粘贴", accelerator="Ctrl+V", command=self.paste_clipboard)
        edit.add_command(label="全选", accelerator="Ctrl+A", command=self._select_all)
        edit.add_separator()
        edit.add_command(label="清空", command=self.clear_text)
        menubar.add_cascade(label="编辑", menu=edit)

        settings = tk.Menu(menubar, tearoff=0)
        self._populate_settings_menu(settings)
        menubar.add_cascade(label="设置", menu=settings)
        self._settings_menu = settings

        view = tk.Menu(menubar, tearoff=0)
        size_menu = tk.Menu(view, tearoff=0)
        for value, label in PREVIEW_CHOICES:
            size_menu.add_radiobutton(
                label=_recommended(label, value == PREVIEW_AUTO),
                variable=self.preview_size,
                value=value,
                command=self._on_preview_size_changed,
            )
        view.add_cascade(label="二维码显示大小", menu=size_menu)

        theme_menu = tk.Menu(view, tearoff=0)
        for value, label in APPEARANCE_CHOICES:
            theme_menu.add_radiobutton(
                label=_recommended(label, value == DEFAULT_APPEARANCE),
                variable=self.appearance_mode,
                value=value,
                command=self._on_appearance_change,
            )
        view.add_cascade(label="外观主题", menu=theme_menu)
        menubar.add_cascade(label="视图", menu=view)

        # Quick settings popup (shares exact same options when user clicks bottom summary)
        self._quick_settings_menu = tk.Menu(self, tearoff=0)
        self._populate_settings_menu(self._quick_settings_menu)

        self.menubar = menubar
        self.config(menu=menubar)

    def _sync_menu_states(self):
        """Enable file actions only when there is a batch to copy or save."""
        if hasattr(self, "_file_menu"):
            has_batch = "normal" if self.batch is not None else "disabled"
            try:
                self._file_menu.entryconfigure("复制当前二维码图片", state=has_batch)
                self._file_menu.entryconfigure("保存二维码到文件…", state=has_batch)
            except tk.TclError:
                pass

    def _show_quick_settings(self, event=None):
        self._sync_menu_states()
        if event is not None:
            x, y = event.x_root, event.y_root
        else:
            x = self.settings_summary.winfo_rootx()
            y = self.settings_summary.winfo_rooty()
        try:
            self._quick_settings_menu.tk_popup(x, y)
        finally:
            self._quick_settings_menu.grab_release()

    def _on_appearance_change(self):
        ctk.set_appearance_mode(self.appearance_mode.get())
        self._save_persisted_settings()
        # Re-apply non-white empty well theme color if currently in empty state
        if self.batch is None:
            self._show_empty_preview(animate=False)

    def _on_preview_size_changed(self):
        self._save_persisted_settings()
        self._render_current(notify_clamp=True)

    def _on_settings_changed(self, regenerate: bool = False):
        self._sync_menu_states()
        self._update_settings_summary()
        self._update_input_stats()
        self._save_persisted_settings()
        if self.selected_file is not None:
            self._refresh_file_card_info()
        if regenerate and self._has_input():
            self.on_generate(silent_toast="settings")

    def _custom_target_version(self):
        def apply_val(value: int):
            self.target_version.set(value)
            self._on_settings_changed(regenerate=True)

        CustomVersionDialog(self, int(self.target_version.get()), self.ec_level.get(), apply_val)

    def _open_ds4608_guide(self):
        DS4608GuideDialog(self)

    def _reset_settings(self):
        prev = (
            int(self.target_version.get()),
            self.ec_level.get(),
            self.compress_mode.get(),
            int(self.preview_size.get()),
        )
        defaults = (
            DEFAULT_VERSION,
            DEFAULT_EC,
            DEFAULT_COMPRESS,
            PREVIEW_AUTO,
        )
        if prev == defaults:
            self.toast.show("当前已是推荐设置", kind="info")
            return

        self.target_version.set(defaults[0])
        self.ec_level.set(defaults[1])
        self.compress_mode.set(defaults[2])
        self.preview_size.set(defaults[3])
        self._on_settings_changed(regenerate=bool(self.batch))
        self._render_current()

        def undo_reset():
            self.target_version.set(prev[0])
            self.ec_level.set(prev[1])
            self.compress_mode.set(prev[2])
            self.preview_size.set(prev[3])
            self._on_settings_changed(regenerate=bool(self.batch))
            self._render_current()

        self.toast.show("已恢复推荐设置", kind="info", action_label="撤销", action_callback=undo_reset)

    def _update_settings_summary(self):
        ver = int(self.target_version.get())
        ec = self.ec_level.get()
        net_b = core.net_bytes_per_qr(ver, ec)
        parts = [
            "QRD2",
            f"V{ver}-{ec} (~{net_b} B/张)",
            f"压缩 {COMPRESS_LABELS[self.compress_mode.get()]}",
        ]
        self.settings_summary.configure(text=" · ".join(parts) + "  ▾")

    def _text_undo(self):
        try:
            self._raw_text.edit_undo()
            self._on_text_change()
        except tk.TclError:
            pass

    def _text_redo(self):
        try:
            self._raw_text.edit_redo()
            self._on_text_change()
        except tk.TclError:
            pass

    def _select_all(self):
        self._raw_text.tag_add("sel", "1.0", "end")
        return "break"

    def _add_context_menu(self, widget):
        menu = tk.Menu(widget, tearoff=0)
        menu.add_command(label="撤销", command=self._text_undo)
        menu.add_command(label="重做", command=self._text_redo)
        menu.add_separator()
        menu.add_command(label="剪切", command=lambda: widget.event_generate("<<Cut>>"))
        menu.add_command(label="复制", command=lambda: widget.event_generate("<<Copy>>"))
        menu.add_command(label="粘贴", command=self.paste_clipboard)
        menu.add_separator()
        menu.add_command(label="全选", command=self._select_all)

        def show_menu(event):
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        widget.bind("<Button-3>", show_menu)
        widget.bind("<Control-a>", lambda e: self._select_all())

    # ------------------------------------------------------------- layout
    def _build_widgets(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # Full-bleed root container ensures uniform canvas background painting across DPI scales.
        root_container = ctk.CTkFrame(self, fg_color=COLOR_BG, corner_radius=0)
        root_container.grid(row=0, column=0, sticky="nsew")
        root_container.grid_columnconfigure(0, weight=1)
        root_container.grid_rowconfigure(0, weight=1)

        self.main_area = ctk.CTkFrame(root_container, fg_color="transparent")
        self.main_area.grid(row=0, column=0, sticky="nsew", padx=18, pady=16)

        self.left_pane = ctk.CTkFrame(self.main_area, fg_color="transparent")
        self.right_pane = ctk.CTkFrame(self.main_area, fg_color="transparent")
        self._apply_layout_mode("wide")

        self._build_left(self.left_pane)
        self._build_right(self.right_pane)

    def _apply_layout_mode(self, mode: str):
        self._layout_mode = mode
        if mode == "wide":
            self.main_area.grid_columnconfigure(0, weight=11, uniform="col")
            self.main_area.grid_columnconfigure(1, weight=9, uniform="col")
            self.main_area.grid_rowconfigure(0, weight=1, uniform="")
            self.main_area.grid_rowconfigure(1, weight=0, uniform="")
            self.left_pane.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=0)
            self.right_pane.grid(row=0, column=1, sticky="nsew", padx=(8, 0), pady=0)
        else:
            self.main_area.grid_columnconfigure(0, weight=1, uniform="")
            self.main_area.grid_columnconfigure(1, weight=0, uniform="")
            self.main_area.grid_rowconfigure(0, weight=1, uniform="row")
            self.main_area.grid_rowconfigure(1, weight=1, uniform="row")
            self.left_pane.grid(row=0, column=0, sticky="nsew", padx=0, pady=(0, 8))
            self.right_pane.grid(row=1, column=0, sticky="nsew", padx=0, pady=(8, 0))

    def _on_window_configure(self, event=None):
        try:
            scaling = ScalingTracker.get_widget_scaling(self.main_area)
            raw_w = event.width if (event is not None and event.width > 0) else self.main_area.winfo_width()
            logical_w = raw_w / max(0.5, scaling)
        except Exception:
            return
        if logical_w < 100:
            return
        # Hysteresis band (720 / 760) prevents oscillation right at the breakpoint
        if self._layout_mode == "wide" and logical_w < NARROW_BREAKPOINT - 40:
            self._apply_layout_mode("narrow")
        elif self._layout_mode == "narrow" and logical_w >= NARROW_BREAKPOINT:
            self._apply_layout_mode("wide")

    def _section_label(self, parent, text):
        return ctk.CTkLabel(parent, text=text, font=self.section_font, text_color=COLOR_TEXT_PRIMARY)

    def _build_left(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        self.input_card = ctk.CTkFrame(
            parent,
            corner_radius=14,
            fg_color=COLOR_CARD,
            border_width=1,
            border_color=COLOR_CARD_BORDER,
        )
        self.input_card.grid(row=0, column=0, sticky="nsew")
        self.input_card.grid_columnconfigure(0, weight=1)
        self.input_card.grid_rowconfigure(2, weight=1)

        # Header: title + live count pill
        header = ctk.CTkFrame(self.input_card, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 0))
        self._section_label(header, "原始信息").pack(side="left")

        self.char_pill = ctk.CTkFrame(
            header,
            fg_color=COLOR_PILL_BG,
            border_width=1,
            border_color=COLOR_PILL_BORDER,
            corner_radius=12,
        )
        self.char_pill.pack(side="right")
        self.char_count = ctk.CTkLabel(
            self.char_pill,
            text="0 字符",
            font=self.badge_font,
            text_color=COLOR_TEXT_SECONDARY,
        )
        self.char_count.pack(padx=10, pady=3)

        # Toolbar row (unified 打开文件… + 粘贴; 清空 appears only when there is content)
        toolbar = ctk.CTkFrame(self.input_card, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=18, pady=(12, 0))
        for label, width, command in (
            ("打开文件…", 96, self.upload_file),
            ("粘贴", 64, self.paste_clipboard),
        ):
            ctk.CTkButton(
                toolbar,
                text=label,
                width=width,
                height=30,
                corner_radius=8,
                font=self.btn_font,
                command=command,
                **SECONDARY,
            ).pack(side="left", padx=(0, 8))

        self.clear_btn = ctk.CTkButton(
            toolbar,
            text="清空",
            width=62,
            height=30,
            corner_radius=8,
            font=self.btn_font,
            command=self.clear_text,
            **DANGER_SUBTLE,
        )
        # Hidden in empty state ("此刻没用的，就不出现")

        # Row 2: Text input box (or File preview card when a file is selected)
        self.text = ctk.CTkTextbox(
            self.input_card,
            wrap="word",
            font=self.mono_font,
            corner_radius=10,
            fg_color=COLOR_INSET,
            border_width=1,
            border_color=COLOR_INSET_BORDER,
            text_color=COLOR_TEXT_PRIMARY,
            scrollbar_button_color=("#CBD5E1", "#334155"),
            scrollbar_button_hover_color=("#94A3B8", "#475569"),
        )
        self.text.grid(row=2, column=0, sticky="nsew", padx=18, pady=(12, 0))
        self._raw_text = self.text._textbox
        self._raw_text.configure(padx=10, pady=8, spacing1=2, spacing3=2, undo=True, autoseparators=True, maxundo=-1)
        self._raw_text.bind("<<Modified>>", self._on_text_change)
        self._raw_text.bind("<FocusIn>", self._on_text_focus_in)
        self._raw_text.bind("<FocusOut>", self._on_text_focus_out)
        self._add_context_menu(self._raw_text)

        # Non-polluting placeholder overlay inside the textbox
        self._text_placeholder = ctk.CTkLabel(
            self.text,
            text="在此输入或粘贴文本（Ctrl+V），或将 ≤ 200 KB 的文件拖入窗口…",
            font=self.hint_font,
            text_color=COLOR_TEXT_MUTED,
            fg_color="transparent",
            anchor="nw",
            justify="left",
        )
        self._text_placeholder.bind("<Button-1>", lambda e: self._raw_text.focus_set())
        self.text.bind(
            "<Configure>",
            lambda e: self._text_placeholder.configure(wraplength=max(160, e.width - 36)),
        )

        # File preview card (replaces textbox cleanly when a file is chosen/dropped)
        self.file_card = ctk.CTkFrame(
            self.input_card,
            corner_radius=12,
            fg_color=COLOR_INSET,
            border_width=1,
            border_color=COLOR_ACCENT_BORDER,
        )
        self.file_card.grid_columnconfigure(0, weight=1)
        self.file_card.grid_rowconfigure(0, weight=1)

        file_inner = ctk.CTkFrame(self.file_card, fg_color="transparent")
        file_inner.grid(row=0, column=0, padx=24, pady=20)

        self.file_badge = ctk.CTkLabel(
            file_inner,
            text="FILE · QRD2",
            font=self.badge_font,
            text_color=COLOR_ACCENT_TEXT,
            fg_color=COLOR_ACCENT_SOFT,
            corner_radius=8,
            padx=10,
            pady=4,
        )
        self.file_badge.pack(pady=(0, 12))

        self.file_name_label = ctk.CTkLabel(
            file_inner,
            text="",
            font=self.file_title_font,
            text_color=COLOR_TEXT_PRIMARY,
            wraplength=360,
            justify="center",
        )
        self.file_name_label.pack(pady=(0, 4))

        self.file_meta_label = ctk.CTkLabel(
            file_inner,
            text="",
            font=self.hint_font,
            text_color=COLOR_TEXT_SECONDARY,
            justify="center",
        )
        self.file_meta_label.pack(pady=(0, 12))

        # Inline large-file optimization suggestion (shown only for 40–200 KB files)
        self.file_warn_bar = ctk.CTkFrame(
            file_inner,
            fg_color=COLOR_WARN_SOFT,
            border_width=1,
            border_color=COLOR_WARN_BORDER,
            corner_radius=10,
        )
        self.file_warn_label = ctk.CTkLabel(
            self.file_warn_bar,
            text="",
            font=self.hint_font,
            text_color=COLOR_WARN_TEXT,
            wraplength=320,
            justify="left",
        )
        self.file_warn_label.pack(side="left", padx=(12, 10), pady=8)
        self.file_warn_action = ctk.CTkButton(
            self.file_warn_bar,
            text="切换为 V28 高密",
            height=26,
            width=118,
            corner_radius=7,
            font=self.btn_bold_font,
            command=self._apply_large_file_density,
            **WARN_OUTLINE,
        )
        self.file_warn_action.pack(side="right", padx=(0, 10), pady=8)

        file_actions = ctk.CTkFrame(file_inner, fg_color="transparent")
        file_actions.pack(pady=(12, 0))
        ctk.CTkButton(
            file_actions,
            text="更换文件…",
            width=92,
            height=30,
            corner_radius=8,
            font=self.btn_font,
            command=self.upload_file,
            **SECONDARY,
        ).pack(side="left", padx=4)

        self.switch_to_text_btn = ctk.CTkButton(
            file_actions,
            text="改为文本编辑",
            width=116,
            height=30,
            corner_radius=8,
            font=self.btn_bold_font,
            command=self._convert_file_to_text_mode,
            **ACCENT_OUTLINE,
        )
        # Shown only when the selected file is detected as readable UTF-8/GBK text

        ctk.CTkButton(
            file_actions,
            text="移除文件",
            width=84,
            height=30,
            corner_radius=8,
            font=self.btn_font,
            command=lambda: self.clear_file_selection(with_undo=True),
            **DANGER_SUBTLE,
        ).pack(side="left", padx=4)

        # Drag-and-drop visual guidance bar (placed smoothly during drag)
        self._drop_banner = ctk.CTkFrame(
            self.input_card,
            fg_color=COLOR_ACCENT_SOFT,
            border_width=2,
            border_color=COLOR_ACCENT,
            corner_radius=12,
        )
        ctk.CTkLabel(
            self._drop_banner,
            text="松开鼠标，立即生成文件二维码（QRD2 · 最大 200 KB）",
            font=self.btn_bold_font,
            text_color=COLOR_ACCENT_TEXT,
            padx=18,
            pady=12,
        ).pack()

        # Bottom row: clickable settings summary + primary generate button
        bottom = ctk.CTkFrame(self.input_card, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="ew", padx=18, pady=(14, 16))
        bottom.grid_columnconfigure(0, weight=1)

        self.settings_summary = ctk.CTkLabel(
            bottom,
            text="",
            font=self.hint_font,
            text_color=COLOR_TEXT_MUTED,
            anchor="w",
            justify="left",
            cursor="hand2",
        )
        self.settings_summary.grid(row=0, column=0, sticky="ew", padx=(0, 14))
        self.settings_summary.bind("<Button-1>", self._show_quick_settings)
        self.settings_summary.bind(
            "<Enter>",
            lambda e: self.animator.animate_color(
                "settings_summary.hover", self.settings_summary, "text_color", COLOR_ACCENT_TEXT, DUR_MICRO
            ),
        )
        self.settings_summary.bind(
            "<Leave>",
            lambda e: self.animator.animate_color(
                "settings_summary.hover", self.settings_summary, "text_color", COLOR_TEXT_MUTED, DUR_MICRO
            ),
        )
        bottom.bind(
            "<Configure>",
            lambda e: self.settings_summary.configure(wraplength=max(180, e.width - 210)),
        )

        self.generate_btn = ctk.CTkButton(
            bottom,
            text="生成二维码",
            font=self.big_button_font,
            height=40,
            width=156,
            corner_radius=10,
            command=self.on_generate,
            **PRIMARY_BTN,
        )
        self.generate_btn.grid(row=0, column=1, sticky="e")

    def _build_right(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        preview_card = ctk.CTkFrame(
            parent,
            corner_radius=14,
            fg_color=COLOR_CARD,
            border_width=1,
            border_color=COLOR_CARD_BORDER,
        )
        preview_card.grid(row=0, column=0, sticky="nsew")
        preview_card.grid_columnconfigure(0, weight=1)
        preview_card.grid_rowconfigure(1, weight=1)

        # Header: title + batch badge + stale badge + scanner-beep auto-advance toggle
        header = ctk.CTkFrame(preview_card, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=18, pady=(16, 0))
        self._section_label(header, "二维码预览").pack(side="left", padx=(0, 10))

        self.batch_badge_frame = ctk.CTkFrame(
            header,
            fg_color=COLOR_ACCENT_SOFT,
            border_width=1,
            border_color=COLOR_ACCENT_BORDER,
            corner_radius=12,
        )
        self.batch_badge = ctk.CTkLabel(
            self.batch_badge_frame,
            text="",
            font=self.badge_font,
            text_color=COLOR_ACCENT_TEXT,
        )
        self.batch_badge.pack(padx=10, pady=3)

        self.stale_badge_frame = ctk.CTkFrame(
            header,
            fg_color=COLOR_WARN_SOFT,
            border_width=1,
            border_color=COLOR_WARN_BORDER,
            corner_radius=12,
        )
        ctk.CTkLabel(
            self.stale_badge_frame,
            text="内容已改",
            font=self.badge_font,
            text_color=COLOR_WARN_TEXT,
        ).pack(padx=8, pady=3)

        # Copy / save stay in the 文件 menu (Ctrl+Shift+C / Ctrl+S); this corner is for the
        # hands-free option: each scanner "good read" beep turns to the next code.
        self.beep_nav_check = ctk.CTkCheckBox(
            header,
            text="听扫码声自动翻页",
            variable=self.beep_nav,
            command=self._on_beep_nav_toggled,
            font=self.btn_font,
            text_color=COLOR_TEXT_PRIMARY,
            fg_color=COLOR_ACCENT,
            hover_color=COLOR_ACCENT_HOVER,
            border_color=("#CBD5E1", "#4B5563"),
            checkbox_width=18,
            checkbox_height=18,
            border_width=2,
            corner_radius=5,
        )
        self.beep_nav_check.pack(side="right")

        # QR display stage
        self.preview_well = ctk.CTkFrame(
            preview_card,
            fg_color=COLOR_INSET,
            border_width=1,
            border_color=COLOR_CARD_BORDER,
            corner_radius=12,
        )
        self.preview_well.grid(row=1, column=0, sticky="nsew", padx=18, pady=(14, 16))
        self.preview_well.grid_columnconfigure(0, weight=1)
        self.preview_well.grid_rowconfigure(0, weight=1)
        self.preview_well.grid_propagate(False)

        # Empty-state self-explanatory guide
        self.empty_guide = ctk.CTkFrame(self.preview_well, fg_color="transparent")
        ctk.CTkLabel(self.empty_guide, image=self._placeholder_img, text="").pack(pady=(0, 12))
        ctk.CTkLabel(
            self.empty_guide,
            text="输入文本，或将文件拖到此处",
            font=self.empty_title_font,
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(pady=(0, 4))
        ctk.CTkLabel(
            self.empty_guide,
            text="文本和文件都按 QRD2 编码 · 用网页接收端还原",
            font=self.hint_font,
            text_color=COLOR_TEXT_MUTED,
            wraplength=300,
            justify="center",
        ).pack()

        self.preview_label = ctk.CTkLabel(
            self.preview_well,
            text="",
            fg_color="transparent",
        )
        self.preview_caption_label = ctk.CTkLabel(
            self.preview_well,
            text="",
            font=ctk.CTkFont(family=MONO_FONT_FAMILY, size=12),
            text_color="#334155",
            fg_color="transparent",
        )
        self.preview_well.bind("<Configure>", self._on_preview_resize)
        self.preview_well.bind("<MouseWheel>", self._on_preview_wheel)
        self.preview_label.bind("<MouseWheel>", self._on_preview_wheel)

        # Footer controls (shown once a batch is generated)
        self.preview_footer = ctk.CTkFrame(preview_card, fg_color="transparent")
        self.preview_footer.grid(row=2, column=0, sticky="ew", padx=18, pady=(0, 16))
        self.preview_footer.grid_columnconfigure(0, weight=1)

        self.progress_bar = ctk.CTkProgressBar(
            self.preview_footer,
            height=5,
            corner_radius=3,
            fg_color=COLOR_PILL_BG,
            progress_color=COLOR_ACCENT,
        )
        self.progress_bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.progress_bar.set(0)

        self.nav_row = ctk.CTkFrame(self.preview_footer, fg_color="transparent")
        self.nav_row.grid(row=1, column=0, sticky="ew")
        self.nav_row.grid_columnconfigure(1, weight=1)

        self.prev_btn = ctk.CTkButton(
            self.nav_row,
            text="◀",
            width=48,
            height=34,
            corner_radius=8,
            font=self.btn_bold_font,
            command=lambda: self._nav(-1),
            state="disabled",
            **SECONDARY,
        )
        self.prev_btn.grid(row=0, column=0, sticky="w")

        self.page_label = ctk.CTkLabel(
            self.nav_row,
            text="",
            font=self.page_font,
            text_color=COLOR_TEXT_PRIMARY,
        )
        self.page_label.grid(row=0, column=1)

        self.next_btn = ctk.CTkButton(
            self.nav_row,
            text="▶",
            width=48,
            height=34,
            corner_radius=8,
            font=self.btn_bold_font,
            command=lambda: self._nav(1),
            state="disabled",
            **SECONDARY,
        )
        self.next_btn.grid(row=0, column=2, sticky="e")

        self.result_status = ctk.CTkLabel(
            self.preview_footer,
            text="",
            font=self.hint_font,
            text_color=COLOR_TEXT_MUTED,
            justify="center",
        )
        self.result_status.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.preview_footer.bind(
            "<Configure>",
            lambda e: self.result_status.configure(wraplength=max(200, e.width - 16)),
        )
        self.preview_footer.grid_remove()

    # ----------------------------------------------------------- helpers
    def _has_input(self) -> bool:
        if self.selected_file is not None:
            return True
        return bool(self.text.get("1.0", "end-1c").strip())

    def _update_placeholder_visibility(self):
        if self.selected_file is not None:
            self._text_placeholder.place_forget()
            return
        content = self.text.get("1.0", "end-1c")
        if content:
            self._text_placeholder.place_forget()
        else:
            self._text_placeholder.place(x=14, y=12, anchor="nw")

    def _update_clear_button_visibility(self):
        has_anything = self.selected_file is not None or bool(self.text.get("1.0", "end-1c"))
        if has_anything:
            if not self.clear_btn.winfo_ismapped():
                self.clear_btn.pack(side="right")
        else:
            self.clear_btn.pack_forget()

    def _set_stale(self, stale: bool):
        self._is_stale = stale
        if stale and self.batch is not None:
            if not self.stale_badge_frame.winfo_ismapped():
                self.stale_badge_frame.pack(side="left", padx=(6, 0))
            self.generate_btn.configure(text="重新生成")
        else:
            self.stale_badge_frame.pack_forget()
            if self.generate_btn.cget("state") == "normal":
                self.generate_btn.configure(text="生成二维码")

    def _show_empty_preview(self, animate: bool = True):
        self.preview_well.grid_configure(pady=(14, 16))
        self.preview_label.grid_forget()
        self.preview_caption_label.grid_forget()
        self.empty_guide.grid(row=0, column=0, padx=18, pady=18)

        if animate and self._preview_is_white:
            self.animator.animate_color(
                "preview_well.fg",
                self.preview_well,
                "fg_color",
                COLOR_INSET,
                DUR_EXIT,
                _ease_out_cubic,
                from_color="#FFFFFF",
            )
        else:
            self.animator.cancel("preview_well.fg")
            self.preview_well.configure(fg_color=COLOR_INSET)
        self._preview_is_white = False
        self.preview_well.configure(border_color=COLOR_CARD_BORDER)

        self.batch_badge_frame.pack_forget()
        self.stale_badge_frame.pack_forget()
        self.preview_footer.grid_remove()
        self._sync_menu_states()

    def _on_text_focus_in(self, event=None):
        if not self._is_dragging:
            self.animator.animate_color("text.border", self.text, "border_color", COLOR_ACCENT, DUR_MICRO)

    def _on_text_focus_out(self, event=None):
        if not self._is_dragging:
            self.animator.animate_color("text.border", self.text, "border_color", COLOR_INSET_BORDER, DUR_MICRO)

    def _pulse_pill_border(self):
        self.animator.animate_color(
            "char_pill.border",
            self.char_pill,
            "border_color",
            COLOR_ACCENT,
            90,
            _ease_out_quad,
            on_done=lambda: self.animator.animate_color(
                "char_pill.border",
                self.char_pill,
                "border_color",
                COLOR_PILL_BORDER,
                DUR_STANDARD,
                _ease_out_cubic,
            ),
        )

    def _pulse_text_error(self):
        """Gentle non-modal border pulse when user attempts to generate with empty input."""
        target_end = COLOR_ACCENT if self.focus_get() is self._raw_text else COLOR_INSET_BORDER
        self.animator.animate_color(
            "text.border",
            self.text,
            "border_color",
            COLOR_ERROR,
            110,
            _ease_out_quad,
            on_done=lambda: self.animator.animate_color(
                "text.border",
                self.text,
                "border_color",
                target_end,
                420,
                _ease_out_cubic,
            ),
        )

    def _update_input_stats(self):
        self._update_clear_button_visibility()
        self._update_placeholder_visibility()

        if self.selected_file is not None:
            try:
                size = self.selected_file.stat().st_size
                est_codes = core.estimate_qr_count(size, int(self.target_version.get()), self.ec_level.get())
                self.char_count.configure(text=f"{_format_bytes(size)} · 约 {est_codes} 张")
            except OSError:
                self.char_count.configure(text="文件")
            self._last_est_codes = 0
            return

        content = self.text.get("1.0", "end-1c")
        n_chars = len(content)
        if n_chars == 0:
            self.char_count.configure(text="0 字符")
            self._last_est_codes = 0
            return

        byte_len = len(content.encode("utf-8"))
        self.char_count.configure(text=f"{n_chars:,} 字符 · {_format_bytes(byte_len)}")
        self._last_est_codes = 0

    def _cancel_auto_gen(self):
        if self._auto_gen_job is not None:
            try:
                self.after_cancel(self._auto_gen_job)
            except tk.TclError:
                pass
            self._auto_gen_job = None

    def _schedule_auto_generate(self, delay_ms: int = 320):
        self._cancel_auto_gen()
        if self.selected_file is not None:
            return
        content = self.text.get("1.0", "end-1c")
        if not content.strip():
            # Input cleared by backspacing — never leave a stale QR code on screen
            if self.batch is not None:
                self.batch = None
                self.current_index = 0
                self._image_cache.clear()
                self._show_empty_preview(animate=True)
            self._set_stale(False)
            return

        byte_len = len(content.encode("utf-8"))
        if byte_len > AUTO_GEN_TEXT_LIMIT:
            if self.batch is not None:
                self._set_stale(True)
            return

        # Auto-generate only in live interactive window (keeps unit tests deterministic)
        try:
            if self.state() == "withdrawn":
                return
        except tk.TclError:
            return

        def run_auto():
            self._auto_gen_job = None
            if self.selected_file is None and self.text.get("1.0", "end-1c").strip():
                self.on_generate(keep_focus=True, silent_toast="none")

        self._auto_gen_job = self.after(delay_ms, run_auto)

    # ----------------------------------------------------------- actions
    def paste_clipboard(self):
        self.clear_file_selection(with_undo=False)
        try:
            content = self.clipboard_get()
        except tk.TclError:
            self.toast.show("剪贴板中没有文本内容", kind="warning")
            return
        if not content:
            self.toast.show("剪贴板为空", kind="warning")
            return
        self.text.insert("insert", content)
        self._on_text_change()
        # Generate immediately on paste for effortless one-step workflow
        if content.strip():
            self.on_generate(keep_focus=False, silent_toast="none")

    def destroy(self):
        self._cancel_auto_gen()
        self._clear_busy_timer()
        if hasattr(self, "animator"):
            self.animator.cancel_all()
        self._stop_beep_listener()
        for attr in ("_resize_job", "_drop_leave_job", "_beep_poll_job", "_gen_poll_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        super().destroy()

    def clear_text(self):
        self._cancel_auto_gen()
        self._gen_seq += 1
        self._clear_busy_timer()
        self.generate_btn.configure(state="normal", text="生成二维码")
        prev_text = self.text.get("1.0", "end-1c")
        prev_file = self.selected_file
        prev_file_text_info = self._selected_file_text_info
        prev_batch = self.batch
        prev_index = self.current_index
        had_anything = bool(prev_text) or (prev_file is not None) or (prev_batch is not None)

        if self.selected_file is not None:
            self.selected_file = None
            self._selected_file_text_info = None
            self.file_card.grid_forget()
            self.text.grid(row=2, column=0, sticky="nsew", padx=18, pady=(12, 0))
            self._raw_text.configure(state="normal")

        self.text.delete("1.0", "end")
        self.batch = None
        self.current_index = 0
        self._image_cache.clear()
        self._set_stale(False)
        self._show_empty_preview(animate=True)
        self._on_settings_changed(regenerate=False)
        self._on_text_change(schedule_auto=False)

        if had_anything:
            def undo_clear():
                self._cancel_auto_gen()
                if prev_text:
                    self.text.delete("1.0", "end")
                    self.text.insert("1.0", prev_text)
                if prev_file is not None and prev_file.is_file():
                    self.selected_file = prev_file
                    self._selected_file_text_info = prev_file_text_info
                    self._enter_file_mode_ui()
                self.batch = prev_batch
                self.current_index = prev_index
                self._on_settings_changed(regenerate=False)
                self._update_input_stats()
                if self.batch is not None:
                    self._render_current()
                else:
                    self._show_empty_preview(animate=False)

            self.toast.show("已清空内容", kind="info", action_label="撤销", action_callback=undo_clear)

    def _on_text_change(self, event=None, schedule_auto: bool = True):
        self._raw_text.edit_modified(False)
        self._update_input_stats()
        if schedule_auto:
            self._schedule_auto_generate()

    def import_file(self):
        path_str = filedialog.askopenfilename(title="选择文本文件")
        if not path_str:
            return
        path = Path(path_str)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            self.toast.show(f"无法读取文件：{exc}", kind="error")
            return
        if not raw:
            self.toast.show(f"{path.name} 是空文件", kind="warning")
            return

        detected = _detect_readable_text(raw)
        if detected is None:
            # Smart fallback: binary file seamlessly switches to QRD2 file transfer instead of an error dialog
            if self.select_upload_file(path, announce_override="检测到非文本文件，已自动切换为文件传输（QRD2）"):
                return
            return

        content, enc_label = detected
        self.clear_file_selection(with_undo=False)
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self._on_text_change(schedule_auto=False)
        self.on_generate(silent_toast="none")
        if enc_label != "UTF-8":
            self.toast.show(f"已按 {enc_label} 编码自动读取 {path.name}", kind="success")
        else:
            self.toast.show(f"已导入文本 {path.name}", kind="success")

    # ------------------------------------------------------- drag and drop
    def _enable_file_drop(self, widget):
        """Accept files dropped anywhere on the window (tkdnd targets are per widget, so register all)."""
        try:
            widget.drop_target_register(DND_FILES)
            widget.dnd_bind("<<DropEnter>>", self._on_drop_enter)
            widget.dnd_bind("<<DropLeave>>", self._on_drop_leave)
            widget.dnd_bind("<<Drop>>", self._on_drop)
        except tk.TclError:
            pass
        for child in widget.winfo_children():
            if not isinstance(child, tk.Menu):
                self._enable_file_drop(child)

    def _on_drop_enter(self, event):
        if self._drop_leave_job is not None:
            try:
                self.after_cancel(self._drop_leave_job)
            except tk.TclError:
                pass
            self._drop_leave_job = None
        if not self._is_dragging:
            self._is_dragging = True
            self.text.configure(border_width=2, border_color=COLOR_ACCENT)
            self.file_card.configure(border_width=2, border_color=COLOR_ACCENT)
            self._drop_banner.place(relx=0.5, rely=0.5, anchor="center")
            self._drop_banner.lift()
        return event.action

    def _finish_drop_leave(self):
        self._drop_leave_job = None
        self._is_dragging = False
        has_focus = self.focus_get() is self._raw_text
        self.text.configure(border_width=1, border_color=COLOR_ACCENT if has_focus else COLOR_INSET_BORDER)
        self.file_card.configure(border_width=1, border_color=COLOR_ACCENT_BORDER)
        self._drop_banner.place_forget()

    def _on_drop_leave(self, event):
        # 30ms debounce eliminates flicker as cursor crosses child widget boundaries
        if self._drop_leave_job is not None:
            try:
                self.after_cancel(self._drop_leave_job)
            except tk.TclError:
                pass
        self._drop_leave_job = self.after(30, self._finish_drop_leave)
        return event.action

    def _on_drop(self, event):
        if self._drop_leave_job is not None:
            try:
                self.after_cancel(self._drop_leave_job)
            except tk.TclError:
                pass
            self._drop_leave_job = None
        self._finish_drop_leave()
        paths = [Path(p) for p in self.tk.splitlist(event.data)]
        self.handle_dropped_paths(paths)
        return event.action

    def handle_dropped_paths(self, paths):
        files = [p for p in paths if p.is_file()]
        if not files:
            self.toast.show("请拖入文件（不支持文件夹）", kind="warning")
            return
        extra_note = f"一次仅支持单个文件，已载入：{files[0].name}" if len(paths) > 1 else None
        self.select_upload_file(files[0], announce_override=extra_note)

    # ----------------------------------------------------------- upload / file card
    def upload_file(self):
        path = filedialog.askopenfilename(title="选择要生成二维码的文件")
        if not path:
            return
        self.select_upload_file(Path(path))

    def _enter_file_mode_ui(self):
        self.text.grid_forget()
        self.file_card.grid(row=2, column=0, sticky="nsew", padx=18, pady=(12, 0))
        self._refresh_file_card_info()
        # Subtle border settle animation
        self.animator.animate_color(
            "file_card.border",
            self.file_card,
            "border_color",
            COLOR_ACCENT_BORDER,
            DUR_STANDARD,
            _ease_out_cubic,
            from_color=COLOR_ACCENT,
        )

    def _refresh_file_card_info(self):
        if self.selected_file is None:
            return
        try:
            size = self.selected_file.stat().st_size
        except OSError:
            size = 0
        self.file_name_label.configure(text=self.selected_file.name)

        if self.batch is not None and self.batch.kind == "F" and self.batch.filename == self.selected_file.name:
            comp_tag = "QRD2 Brotli" if self.batch.flag == "B" else "QRD2 原样"
            self.file_meta_label.configure(text=f"{_format_bytes(size)} · 共 {self.batch.total} 张 · {comp_tag}")
        else:
            self.file_meta_label.configure(text=f"{_format_bytes(size)} · 即将按 QRD2 编码")

        # Show inline optimization hint for large files (40–200 KB) instead of blocking askyesno popup
        if size > core.WARN_FILE_BYTES:
            ver = int(self.target_version.get())
            ec = self.ec_level.get()
            est = self.batch.total if (self.batch and self.batch.kind == "F") else core.estimate_qr_count(size, ver, ec)
            self.file_warn_label.configure(
                text=f"文件较大（{_format_bytes(size)}，共 {est} 张），扫码较耗时"
                + ("，建议提升目标密度至 V28" if ver < 28 else "")
            )
            if ver < 28:
                if not self.file_warn_action.winfo_ismapped():
                    self.file_warn_action.pack(side="right", padx=(0, 10), pady=8)
            else:
                self.file_warn_action.pack_forget()
            if not self.file_warn_bar.winfo_ismapped():
                self.file_warn_bar.pack(pady=(0, 6))
        else:
            self.file_warn_bar.pack_forget()

        # Offer one-click switch to text editing if the file is readable UTF-8/GBK text
        if self._selected_file_text_info is not None:
            if not self.switch_to_text_btn.winfo_ismapped():
                self.switch_to_text_btn.pack(side="left", padx=4)
        else:
            self.switch_to_text_btn.pack_forget()

    def _apply_large_file_density(self):
        self.target_version.set(28)
        self._on_settings_changed(regenerate=True)

    def _convert_file_to_text_mode(self):
        if self._selected_file_text_info is None or self.selected_file is None:
            return
        content, enc_label = self._selected_file_text_info
        fname = self.selected_file.name
        self.clear_file_selection(with_undo=False)
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self._on_text_change(schedule_auto=False)
        self.on_generate(silent_toast="none")
        note = f"已切换为文本编辑（{fname} · {enc_label}）" if enc_label != "UTF-8" else f"已将 {fname} 转为文本编辑"
        self.toast.show(note, kind="success")

    def select_upload_file(self, path: Path, announce_override: str | None = None):
        """Use path as the file to encode (QRD2 protocol), after size checks. Returns True if accepted."""
        path = Path(path)
        try:
            raw = path.read_bytes()
        except OSError as exc:
            self.toast.show(f"无法读取文件：{exc}", kind="error")
            return False

        size = len(raw)
        if size == 0:
            self.toast.show(f"{path.name} 是空文件，无法生成二维码", kind="error")
            return False
        if size >= core.MAX_FILE_BYTES:
            self.toast.show(
                f"文件过大（{_format_bytes(size)}），需小于 {core.MAX_FILE_BYTES // 1024} KB",
                kind="error",
            )
            return False

        self._cancel_auto_gen()
        self.selected_file = path
        self._selected_file_text_info = _detect_readable_text(raw)
        self._enter_file_mode_ui()
        self._on_settings_changed(regenerate=False)

        # Immediately generate QR batch so the preview is never stuck on an old code
        self.on_generate(silent_toast="none")
        if announce_override:
            self.toast.show(announce_override, kind="info")
        return True

    def clear_file_selection(self, with_undo: bool = False):
        if self.selected_file is None:
            return
        self._gen_seq += 1
        self._clear_busy_timer()
        self.generate_btn.configure(state="normal", text="生成二维码")
        prev_file = self.selected_file
        prev_text_info = self._selected_file_text_info
        prev_batch = self.batch
        prev_index = self.current_index

        self.selected_file = None
        self._selected_file_text_info = None
        self.file_card.grid_forget()
        self.text.grid(row=2, column=0, sticky="nsew", padx=18, pady=(12, 0))
        self._raw_text.configure(state="normal")
        self._on_settings_changed(regenerate=False)

        if self.text.get("1.0", "end-1c").strip():
            self.on_generate(silent_toast="none")
        else:
            self.batch = None
            self.current_index = 0
            self._image_cache.clear()
            self._show_empty_preview(animate=True)

        if with_undo:
            def undo_remove():
                if prev_file.is_file():
                    self.selected_file = prev_file
                    self._selected_file_text_info = prev_text_info
                    self.batch = prev_batch
                    self.current_index = prev_index
                    self._enter_file_mode_ui()
                    self._on_settings_changed(regenerate=False)
                    if self.batch is not None:
                        self._render_current()

            self.toast.show(
                f"已移除文件 {prev_file.name}",
                kind="info",
                action_label="撤销",
                action_callback=undo_remove,
            )

    # ----------------------------------------------------------- generate
    def _clear_busy_timer(self):
        if self._busy_job is not None:
            try:
                self.after_cancel(self._busy_job)
            except tk.TclError:
                pass
            self._busy_job = None

    def _finish_generate(self, seq: int, batch, err, keep_focus: bool, silent_toast: str):
        if seq != self._gen_seq:
            return  # superseded by a newer generation request
        self._clear_busy_timer()
        self.generate_btn.configure(state="normal", text="生成二维码")
        if err is not None:
            self.toast.show(f"生成失败：{err}", kind="error")
            return

        self.batch = batch
        self.current_index = 0
        self._image_cache.clear()
        self._set_stale(False)
        if self.selected_file is not None:
            self._refresh_file_card_info()
        self._render_current(is_new_batch=True)
        if not keep_focus:
            # Move focus out of the textbox so Enter / Space / Left / Right immediately flip QR pages
            self.preview_well.focus_set()

        if silent_toast == "settings":
            self.toast.show(f"已按新设置更新（共 {batch.total} 张）", kind="info", duration_ms=2200)

    def on_generate(self, keep_focus: bool = False, silent_toast: str = "none"):
        self._cancel_auto_gen()
        content = None
        selected_file = self.selected_file
        if selected_file is None:
            content = self.text.get("1.0", "end-1c")
            if not content.strip():
                self._pulse_text_error()
                self._raw_text.focus_set()
                self.toast.show("请先输入文本，或拖入要生成的文件", kind="warning")
                return

        compress = self.compress_mode.get()
        target_version = int(self.target_version.get())
        ec_level = self.ec_level.get()

        self._gen_seq += 1
        seq = self._gen_seq

        def compute():
            if selected_file is not None:
                return core.generate_file_batch(
                    selected_file, target_version=target_version, ec_level=ec_level, compress=compress
                )
            return core.generate_batch(content, target_version=target_version, ec_level=ec_level, compress=compress)

        # Estimate workload size; run large payloads on a worker thread so UI stays 60fps.
        # In withdrawn/unittest state, always run synchronously for deterministic assertions.
        try:
            is_headless = self.state() == "withdrawn"
        except tk.TclError:
            is_headless = True

        if selected_file is not None:
            try:
                est_bytes = selected_file.stat().st_size
            except OSError:
                est_bytes = 0
        else:
            est_bytes = len(content.encode("utf-8"))

        if is_headless or est_bytes <= ASYNC_GEN_BYTES:
            try:
                batch = compute()
            except Exception as exc:
                self._finish_generate(seq, None, exc, keep_focus, silent_toast)
                return
            self._finish_generate(seq, batch, None, keep_focus, silent_toast)
            return

        # Delayed busy indicator (>120ms) prevents flicker on fast generations
        self._clear_busy_timer()
        self._busy_job = self.after(120, lambda: self.generate_btn.configure(state="disabled", text="生成中…"))

        def worker():
            try:
                batch = compute()
                err = None
            except Exception as exc:
                batch = None
                err = exc
            self._gen_queue.put((seq, batch, err, keep_focus, silent_toast))

        threading.Thread(target=worker, daemon=True).start()
        self._schedule_gen_poll()

    def _schedule_gen_poll(self):
        if self._gen_poll_job is not None:
            return

        def poll():
            self._gen_poll_job = None
            try:
                if not self.winfo_exists():
                    return
            except tk.TclError:
                return
            latest = None
            while True:
                try:
                    latest = self._gen_queue.get_nowait()
                except queue.Empty:
                    break
            if latest is not None:
                seq, batch, err, keep_focus, silent_toast = latest
                self._finish_generate(seq, batch, err, keep_focus, silent_toast)
                if seq == self._gen_seq:
                    return
            # Still waiting for current generation sequence to finish
            self._gen_poll_job = self.after(16, poll)

        self._gen_poll_job = self.after(16, poll)

    # ----------------------------------------------------------- preview & render
    def _fit_size(self) -> int:
        """Largest square (in CTk logical px) that fits the preview area."""
        scaling = ScalingTracker.get_widget_scaling(self.preview_well)
        w = self.preview_well.winfo_width() / scaling
        h = (self.preview_well.winfo_height() / scaling) - 26
        return max(120, int(min(w, h)) - 2 * PREVIEW_PAD)

    def _on_preview_resize(self, event=None):
        if not self.batch:
            return
        if self._resize_job is not None:
            try:
                self.after_cancel(self._resize_job)
            except tk.TclError:
                pass

        def do_resize():
            self._resize_job = None
            if not self.batch:
                return
            fit = self._fit_size()
            if abs(fit - self._last_fit) > 4:
                self._render_current()

        # 40ms debounce prevents repetitive PIL resizes while dragging window borders
        self._resize_job = self.after(40, do_resize)

    def _get_cached_ctk_image(
        self, batch: core.QRBatch, idx: int, size: int, scaling: float | None = None
    ) -> tuple[_PixelExactQRImage, int]:
        if scaling is None:
            scaling = ScalingTracker.get_widget_scaling(self.preview_well)
        target_phys = max(120, round(size * scaling))
        matrix = batch.qr_matrices[idx]
        total_mods = len(matrix) + 8  # border=4 on both sides
        k = max(2, target_phys // total_mods) if target_phys >= total_mods * 2 else 1

        key = (batch.session, idx, k, round(scaling, 3))
        cached = self._image_cache.get(key)
        if cached is not None:
            return cached, k

        pil_img = core.render_matrix_image(matrix, box_size=k, border=4)
        disp = (max(1, round(pil_img.width / scaling)), max(1, round(pil_img.height / scaling)))
        ctk_img = _PixelExactQRImage(pil_img, logical_size=disp)
        if len(self._image_cache) > 64:
            self._image_cache.clear()
        self._image_cache[key] = ctk_img
        return ctk_img, k

    def _render_current(self, is_new_batch: bool = False, nav_delta: int = 0, notify_clamp: bool = False):
        batch = self.batch
        if not batch:
            return
        idx = self.current_index
        multi = batch.total > 1

        # Reveal footer, batch badge & export actions on first render so _fit_size sees final stage geometry
        self.preview_well.grid_configure(pady=(14, 12))
        self.empty_guide.grid_forget()
        if not self.preview_label.winfo_ismapped():
            self.preview_label.grid(row=0, column=0, padx=16, pady=(14, 4))
        if not self.preview_caption_label.winfo_ismapped():
            self.preview_caption_label.grid(row=1, column=0, padx=16, pady=(0, 10))

        if multi:
            self.progress_bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
            self.nav_row.grid(row=1, column=0, sticky="ew")
        else:
            # Hide unnecessary pagination chrome for single-code batches ("此刻没用的，就不出现")
            self.progress_bar.grid_remove()
            self.nav_row.grid_remove()

        self.preview_footer.grid()
        if not self.batch_badge_frame.winfo_ismapped():
            self.batch_badge_frame.pack(side="left")
        self._sync_menu_states()
        self.update_idletasks()

        # Pure white quiet-zone stage ensures scanners read reliably even in dark mode;
        # ease smoothly from dark inset so it never harshly flashes white.
        if not self._preview_is_white:
            self._preview_is_white = True
            self.animator.animate_color(
                "preview_well.fg",
                self.preview_well,
                "fg_color",
                "#FFFFFF",
                DUR_STANDARD,
                _ease_out_cubic,
                from_color=COLOR_INSET,
            )
        else:
            self.preview_well.configure(fg_color="#FFFFFF")
        self.preview_well.configure(border_color=COLOR_INSET_BORDER)

        fit = self._fit_size()
        self._last_fit = fit
        chosen = self.preview_size.get()
        if chosen == PREVIEW_AUTO:
            size = fit
        else:
            size = min(chosen, fit)
            if notify_clamp and size < chosen:
                self.toast.show(f"当前窗口空间有限，已自动适配至 {size} px", kind="info", duration_ms=2600)

        scaling = ScalingTracker.get_widget_scaling(self.preview_well)
        ctk_img, px_per_mod = self._get_cached_ctk_image(batch, idx, size, scaling=scaling)
        self.preview_label.configure(image=ctk_img, text="", fg_color="#FFFFFF")
        self.preview_label.image = ctk_img

        ver_actual = (len(batch.qr_matrices[idx]) - 17) // 4
        self.preview_caption_label.configure(
            text=f"{batch.session} · {idx + 1}/{batch.total} · V{ver_actual}-{batch.ec_level} · {px_per_mod}px/mod"
        )

        # Unified batch badge format (#session · mode)
        if batch.kind == "F":
            mode_tag = "文件传输"
        elif batch.flag == "B":
            mode_tag = "QRD2 Brotli"
        else:
            mode_tag = "QRD2 原样"
        self.batch_badge.configure(text=f"#{batch.session} · {mode_tag}")

        # Always keep progress_bar value accurate (even when hidden for single-page batches)
        target_progress = (idx + 1) / batch.total
        if is_new_batch or not multi:
            self.animator.cancel("progress_bar.val")
            self.animator._live["progress_bar.val"] = target_progress
            self.progress_bar.set(target_progress)
        else:
            self.animator.animate_float(
                "progress_bar.val",
                float(self.progress_bar.get()),
                target_progress,
                DUR_STANDARD,
                _ease_out_cubic,
                self.progress_bar.set,
            )

        self.page_label.configure(text=f"{idx + 1} / {batch.total}")
        if nav_delta != 0 and multi:
            # Brief accent highlight on page counter so page change registers immediately
            self.animator.animate_color(
                "page_label.text",
                self.page_label,
                "text_color",
                COLOR_TEXT_PRIMARY,
                DUR_STANDARD,
                _ease_out_cubic,
                from_color=COLOR_ACCENT,
            )

        # Self-explanatory metadata & scanner guidance
        ratio = batch.payload_bytes / batch.original_bytes if batch.original_bytes else 0
        size_info = (
            f"{_format_bytes(batch.original_bytes)} → {_format_bytes(batch.payload_bytes)} ({ratio:.0%})"
            if batch.flag in ("B", "D")
            else f"{_format_bytes(batch.original_bytes)} · 未压缩"
        )
        prefix = f"{batch.filename} · " if batch.kind == "F" else ""
        base = f"共 {batch.total} 张 · {prefix}{size_info} · 请用配套网页接收端扫描还原"

        if multi:
            meta = f"{base}\nEnter / 空格 / ← → / 滚轮翻页 · Ctrl+S 保存"
        else:
            meta = base
        self.result_status.configure(text=meta)

        self.prev_btn.configure(state="normal" if idx > 0 else "disabled")
        self.next_btn.configure(state="normal" if idx < batch.total - 1 else "disabled")

    def _flash_nav_button(self, btn: ctk.CTkButton):
        """Brief visual press confirmation when flipping pages via keyboard."""
        if btn.cget("state") == "disabled":
            return
        self.animator.animate_color(
            f"nav_flash.{id(btn)}",
            btn,
            "border_color",
            SECONDARY["border_color"],
            DUR_MICRO,
            _ease_out_quad,
            from_color=COLOR_ACCENT,
        )

    def _nav(self, delta: int, via_keyboard: bool = False):
        if not self.batch:
            return
        new_idx = self.current_index + delta
        if 0 <= new_idx < self.batch.total:
            self.current_index = new_idx
            self._render_current(nav_delta=delta)
            if via_keyboard and self.batch.total > 1:
                self._flash_nav_button(self.next_btn if delta > 0 else self.prev_btn)

    def _on_arrow_nav(self, delta: int):
        if self.focus_get() is self._raw_text:
            return
        self._nav(delta, via_keyboard=True)

    def _on_return(self, event):
        if self.focus_get() is self._raw_text:
            return  # let Enter insert a newline while editing
        self._nav(1, via_keyboard=True)

    def _on_space_nav(self, event):
        if self.focus_get() is self._raw_text:
            return
        self._nav(1, via_keyboard=True)
        return "break"

    def _on_home_end(self, target: int):
        if self.focus_get() is self._raw_text or not self.batch:
            return
        new_idx = 0 if target == 0 else self.batch.total - 1
        if new_idx != self.current_index:
            delta = new_idx - self.current_index
            self.current_index = new_idx
            self._render_current(nav_delta=delta)

    def _on_preview_wheel(self, event):
        if not self.batch or self.batch.total <= 1:
            return
        delta = -1 if event.delta > 0 else 1
        self._nav(delta)

    def _on_ctrl_return(self, event):
        self.on_generate()
        return "break"

    def _on_ctrl_s(self, event):
        if self.batch is not None:
            self.save_to_files()
        return "break"

    def _on_ctrl_o(self, event):
        self.upload_file()
        return "break"

    def _on_ctrl_shift_c(self, event):
        if self.batch is not None:
            self.copy_current_qr()
        return "break"

    # ----------------------------------------------------------- scanner-beep auto-advance
    def _on_beep_nav_toggled(self):
        if self.beep_nav.get():
            self._beep_queue = queue.SimpleQueue()
            listener = beep.MicBeepListener(on_beep=lambda q=self._beep_queue: q.put(1))
            try:
                listener.start()
            except beep.MicUnavailable as exc:
                self.beep_nav.set(False)
                self.toast.show(f"无法开启听声翻页：{exc}", kind="error")
                return
            self._beep_listener = listener
            self._beep_poll_job = self.after(50, self._poll_beeps)
            self.toast.show("已开启：麦克风听到扫码枪“嘀”声即自动切到下一张", kind="success", duration_ms=2600)
        else:
            self._stop_beep_listener()
            self.toast.show("已关闭听声翻页", kind="info", duration_ms=1800)

    def _stop_beep_listener(self):
        if self._beep_poll_job is not None:
            try:
                self.after_cancel(self._beep_poll_job)
            except tk.TclError:
                pass
            self._beep_poll_job = None
        listener, self._beep_listener = self._beep_listener, None
        if listener is not None:
            listener.stop()

    def _poll_beeps(self):
        self._beep_poll_job = None
        beeps = 0
        while True:
            try:
                self._beep_queue.get_nowait()
            except queue.Empty:
                break
            beeps += 1
        for _ in range(beeps):
            self._on_scanner_beep()
        if self._beep_listener is not None:
            if not self._beep_listener.running:
                self._beep_listener = None
                self.beep_nav.set(False)
                self.toast.show("麦克风已断开，听声翻页已关闭", kind="warning")
                return
            self._beep_poll_job = self.after(50, self._poll_beeps)

    def _on_scanner_beep(self):
        """One "good read" beep: the code on screen was scanned, show the next one."""
        batch = self.batch
        if batch is None or batch.total <= 1:
            return
        if self.current_index < batch.total - 1:
            self._nav(1, via_keyboard=True)
            if self.current_index == batch.total - 1:
                self.toast.show(f"已到最后一张（{batch.total}/{batch.total}）", kind="info", duration_ms=2200)
        else:
            self.toast.show(f"全部 {batch.total} 张已扫完", kind="success", duration_ms=2600)

    # ----------------------------------------------------------- export & copy
    def copy_current_qr(self):
        if not self.batch:
            self.toast.show("请先生成二维码", kind="info")
            return
        img = self.batch.images[self.current_index]
        if not _copy_image_to_clipboard(img):
            self.toast.show("复制图片失败，请改用 文件 → 保存二维码到文件…", kind="error")
            return

        page_note = f"（第 {self.current_index + 1}/{self.batch.total} 张）" if self.batch.total > 1 else ""
        self.toast.show(f"已复制二维码图片到剪贴板{page_note}", kind="success", duration_ms=2200)

    def save_to_files(self):
        if not self.batch:
            self.toast.show("请先生成二维码", kind="info")
            return
        outdir = filedialog.askdirectory(title="选择保存目录")
        if not outdir:
            return
        try:
            saved = core.save_batch(self.batch, Path(outdir))
        except Exception as exc:
            self.toast.show(f"保存失败：{exc}", kind="error")
            return


        def open_dir():
            try:
                os.startfile(str(saved))
            except OSError:
                pass

        self.toast.show(
            f"已保存 {self.batch.total} 张 PNG 与合并 PDF",
            kind="success",
            action_label="打开目录",
            action_callback=open_dir,
        )


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
