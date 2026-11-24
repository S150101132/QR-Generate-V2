"""Modern (CustomTkinter) GUI for the QR compression/generation tool.

All generation/display settings live in the menu bar (设置 / 视图) so the
page itself is just the input area on the left and the QR preview on the
right.
"""

import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from customtkinter.windows.widgets.scaling import ScalingTracker
from tkinterdnd2 import DND_FILES, TkinterDnD

from . import core

ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")

APP_ICON = Path(__file__).resolve().parent / "assets" / "app.ico"
# Own taskbar identity: without it every pythonw.exe GUI groups under one Python button/icon.
APP_USER_MODEL_ID = "QRGenerator.App"

MONO_FONT_FAMILY = "Consolas"
INPUT_HINT = "提示：文字可直接粘贴（Ctrl+V）；把文件拖到窗口即可上传；生成选项在“设置”菜单。"

# Menu choices. The first value of each default is the recommended one.
CHUNK_SIZE_CHOICES = (300, 500, 750, 1000, 1500)
CHUNK_SIZE_MIN, CHUNK_SIZE_MAX = 100, 2000
EC_CHOICES = (("L", "L（7%）"), ("M", "M（15%）"), ("Q", "Q（25%）"), ("H", "H（30%）"))
DEFAULT_EC = "M"
COMPRESS_CHOICES = (("auto", "自动（仅在变小时压缩）"), ("on", "始终压缩"), ("off", "不压缩"))
COMPRESS_LABELS = {"auto": "自动", "on": "开启", "off": "关闭"}
DEFAULT_COMPRESS = "auto"
# How text typed/pasted into the input box is encoded. Uploaded files always use QRD1.
TEXT_FORMAT_CHOICES = (("plain", "纯文本（扫码可直接输入到记事本）"), ("qrd1", "QRD1 压缩（需用网页接收端还原）"))
TEXT_FORMAT_LABELS = {"plain": "纯文本", "qrd1": "QRD1 压缩"}
DEFAULT_TEXT_FORMAT = "plain"
NEWLINE_CHOICES = (
    ("cr", "仅 CR（扫码枪需关闭 Keypad Emulation、开启 Function Key Mapping）"),
    ("crlf", "CRLF"),
    ("lf", "仅 LF"),
)
NEWLINE_LABELS = {"crlf": "CRLF", "cr": "CR", "lf": "LF"}
PREVIEW_AUTO = 0  # fit the preview area
PREVIEW_CHOICES = ((PREVIEW_AUTO, "适应窗口"), (300, "300 px"), (450, "450 px"), (600, "600 px"))
PREVIEW_PAD = 16

SECONDARY = dict(fg_color=("gray85", "gray25"), hover_color=("gray75", "gray35"), text_color=("gray10", "gray95"))


def _recommended(label: str, is_default: bool) -> str:
    return f"{label}（推荐）" if is_default else label


def _set_app_user_model_id():
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass


class App(ctk.CTk, TkinterDnD.DnDWrapper):
    def __init__(self):
        _set_app_user_model_id()  # must happen before the first window is created
        super().__init__()
        self.TkdndVersion = TkinterDnD._require(self)  # load the tkdnd extension for file drag-and-drop
        if APP_ICON.exists():
            self.iconbitmap(default=str(APP_ICON))  # also stops CTk from applying its default icon
        self.title("二维码压缩生成工具")
        self._fit_window_to_screen(1200, 760)
        self.minsize(760, 440)
        # open maximized: the input area and the QR preview both benefit from the space
        self.after(0, lambda: self.state("zoomed"))

        self.batch = None
        self.current_index = 0
        self.selected_file: Path | None = None

        # settings (edited through the menu bar)
        self.chunk_size = tk.IntVar(value=core.DEFAULT_CHUNK_SIZE)
        self.ec_level = tk.StringVar(value=DEFAULT_EC)
        self.compress_mode = tk.StringVar(value=DEFAULT_COMPRESS)
        self.text_format = tk.StringVar(value=DEFAULT_TEXT_FORMAT)
        self.newline = tk.StringVar(value=core.DEFAULT_NEWLINE)
        self.preview_size = tk.IntVar(value=PREVIEW_AUTO)
        self._last_fit = 0

        self.section_font = ctk.CTkFont(size=13, weight="bold")
        self.hint_font = ctk.CTkFont(size=12)
        self.mono_font = ctk.CTkFont(family=MONO_FONT_FAMILY, size=13)
        self.big_button_font = ctk.CTkFont(size=14, weight="bold")

        self._build_widgets()
        self._build_menu()
        self._update_settings_summary()
        self._enable_file_drop(self)

        self.bind("<Return>", self._on_return)
        self.bind("<KP_Enter>", self._on_return)
        self.bind("<Right>", lambda e: self._nav(1))
        self.bind("<Left>", lambda e: self._nav(-1))

    def _fit_window_to_screen(self, width: int, height: int):
        """Use the preferred size, shrunk to fit the screen (both already in CTk's DPI-scaled units)."""
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        w = min(width, int(screen_w * 0.92))
        h = min(height, int(screen_h * 0.85))  # leave room for the taskbar and title bar
        x = max(0, int((screen_w - w) / 2))
        y = max(0, int((screen_h - h) / 3))
        self.geometry(f"{w}x{h}+{x}+{y}")

    # ---------------------------------------------------------------- menu
    def _build_menu(self):
        menubar = tk.Menu(self)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="从文件导入文本…", command=self.import_file)
        file_menu.add_command(label="上传文件…", command=self.upload_file)
        file_menu.add_separator()
        file_menu.add_command(label="保存二维码到文件…", command=self.save_to_files)
        file_menu.add_separator()
        file_menu.add_command(label="退出", command=self.destroy)
        menubar.add_cascade(label="文件", menu=file_menu)

        edit = tk.Menu(menubar, tearoff=0)
        edit.add_command(label="剪切", accelerator="Ctrl+X", command=lambda: self._raw_text.event_generate("<<Cut>>"))
        edit.add_command(label="复制", accelerator="Ctrl+C", command=lambda: self._raw_text.event_generate("<<Copy>>"))
        edit.add_command(label="粘贴", accelerator="Ctrl+V", command=self.paste_clipboard)
        edit.add_command(label="全选", accelerator="Ctrl+A", command=self._select_all)
        edit.add_separator()
        edit.add_command(label="清空", command=self.clear_text)
        menubar.add_cascade(label="编辑", menu=edit)

        settings = tk.Menu(menubar, tearoff=0)

        format_menu = tk.Menu(settings, tearoff=0)
        for value, label in TEXT_FORMAT_CHOICES:
            format_menu.add_radiobutton(
                label=_recommended(label, value == DEFAULT_TEXT_FORMAT),
                variable=self.text_format, value=value, command=self._update_settings_summary,
            )
        settings.add_cascade(label="文本编码方式", menu=format_menu)

        newline_menu = tk.Menu(settings, tearoff=0)
        for value, label in NEWLINE_CHOICES:
            newline_menu.add_radiobutton(
                label=_recommended(label, value == core.DEFAULT_NEWLINE),
                variable=self.newline, value=value, command=self._update_settings_summary,
            )
        settings.add_cascade(label="换行符（纯文本）", menu=newline_menu)

        chunk_menu = tk.Menu(settings, tearoff=0)
        for size in CHUNK_SIZE_CHOICES:
            chunk_menu.add_radiobutton(
                label=_recommended(str(size), size == core.DEFAULT_CHUNK_SIZE),
                variable=self.chunk_size, value=size, command=self._update_settings_summary,
            )
        chunk_menu.add_separator()
        chunk_menu.add_command(label="自定义…", command=self._custom_chunk_size)
        settings.add_cascade(label="每张二维码字符数", menu=chunk_menu)

        ec_menu = tk.Menu(settings, tearoff=0)
        for value, label in EC_CHOICES:
            ec_menu.add_radiobutton(
                label=_recommended(label, value == DEFAULT_EC),
                variable=self.ec_level, value=value, command=self._update_settings_summary,
            )
        settings.add_cascade(label="纠错等级", menu=ec_menu)

        compress_menu = tk.Menu(settings, tearoff=0)
        for value, label in COMPRESS_CHOICES:
            compress_menu.add_radiobutton(
                label=_recommended(label, value == DEFAULT_COMPRESS),
                variable=self.compress_mode, value=value, command=self._update_settings_summary,
            )
        settings.add_cascade(label="压缩（上传文件 / QRD1 文本）", menu=compress_menu)
        settings.add_separator()
        settings.add_command(label="恢复推荐设置", command=self._reset_settings)
        menubar.add_cascade(label="设置", menu=settings)

        view = tk.Menu(menubar, tearoff=0)
        size_menu = tk.Menu(view, tearoff=0)
        for value, label in PREVIEW_CHOICES:
            size_menu.add_radiobutton(
                label=_recommended(label, value == PREVIEW_AUTO),
                variable=self.preview_size, value=value, command=self._render_current,
            )
        view.add_cascade(label="二维码显示大小", menu=size_menu)
        menubar.add_cascade(label="视图", menu=view)

        self.menubar = menubar
        self.config(menu=menubar)

    def _custom_chunk_size(self):
        dialog = ctk.CTkInputDialog(
            title="每张二维码字符数",
            text=f"输入 {CHUNK_SIZE_MIN}–{CHUNK_SIZE_MAX} 之间的整数\n（越小越易扫描，但张数越多）",
        )
        raw = dialog.get_input()
        if raw is None:
            return
        try:
            value = int(raw.strip())
        except ValueError:
            value = -1
        if not CHUNK_SIZE_MIN <= value <= CHUNK_SIZE_MAX:
            messagebox.showerror("无效的值", f"请输入 {CHUNK_SIZE_MIN}–{CHUNK_SIZE_MAX} 之间的整数")
            return
        self.chunk_size.set(value)
        self._update_settings_summary()

    def _reset_settings(self):
        self.chunk_size.set(core.DEFAULT_CHUNK_SIZE)
        self.ec_level.set(DEFAULT_EC)
        self.compress_mode.set(DEFAULT_COMPRESS)
        self.text_format.set(DEFAULT_TEXT_FORMAT)
        self.newline.set(core.DEFAULT_NEWLINE)
        self.preview_size.set(PREVIEW_AUTO)
        self._update_settings_summary()
        self._render_current()

    def _update_settings_summary(self):
        self.settings_summary.configure(
            text=(
                f"文本 {TEXT_FORMAT_LABELS[self.text_format.get()]}"
                + (f"（换行 {NEWLINE_LABELS[self.newline.get()]}）" if self.text_format.get() == "plain" else "")
                + f" · 每张 {self.chunk_size.get()} 字符 · "
                f"纠错 {self.ec_level.get()} · 压缩 {COMPRESS_LABELS[self.compress_mode.get()]}"
            )
        )

    def _select_all(self):
        self._raw_text.tag_add("sel", "1.0", "end")
        return "break"

    def _add_context_menu(self, widget):
        menu = tk.Menu(widget, tearoff=0)
        menu.add_command(label="剪切", command=lambda: widget.event_generate("<<Cut>>"))
        menu.add_command(label="复制", command=lambda: widget.event_generate("<<Copy>>"))
        menu.add_command(label="粘贴", command=self.paste_clipboard)
        menu.add_separator()
        menu.add_command(label="全选", command=self._select_all)

        def show_menu(event):
            menu.tk_popup(event.x_root, event.y_root)

        widget.bind("<Button-3>", show_menu)
        widget.bind("<Control-a>", lambda e: self._select_all())

    # ------------------------------------------------------------- layout
    def _build_widgets(self):
        PAD = 16

        # input area gets the larger share of the window
        self.grid_columnconfigure(0, weight=3, uniform="col")
        self.grid_columnconfigure(1, weight=2, uniform="col")
        self.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(PAD, 8), pady=PAD)
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(8, PAD), pady=PAD)

        self._build_left(left)
        self._build_right(right)

    def _section_label(self, parent, text):
        return ctk.CTkLabel(parent, text=text, font=self.section_font, text_color=("gray30", "gray70"))

    def _build_left(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        input_card = ctk.CTkFrame(parent, corner_radius=14)
        input_card.grid(row=0, column=0, sticky="nsew")
        input_card.grid_columnconfigure(0, weight=1)
        input_card.grid_rowconfigure(2, weight=1)

        head = ctk.CTkFrame(input_card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 0))
        self._section_label(head, "原始信息").pack(side="left", padx=(0, 12))
        for label, width, command in (
            ("从文件导入…", 100, self.import_file),
            ("上传文件…", 90, self.upload_file),
            ("粘贴", 56, self.paste_clipboard),
            ("清空", 56, self.clear_text),
        ):
            ctk.CTkButton(head, text=label, width=width, height=26, command=command, **SECONDARY).pack(
                side="left", padx=(0, 6)
            )
        self.char_count = ctk.CTkLabel(head, text="0 字符", font=self.hint_font, text_color=("gray45", "gray60"))
        self.char_count.pack(side="right")

        self.file_status_row = ctk.CTkFrame(input_card, fg_color=("gray90", "gray20"), corner_radius=8)
        self.file_status_row.grid(row=1, column=0, sticky="ew", padx=16, pady=(8, 0))
        self.file_status_label = ctk.CTkLabel(self.file_status_row, text="", font=self.hint_font, anchor="w")
        self.file_status_label.pack(side="left", padx=10, pady=6, fill="x", expand=True)
        ctk.CTkButton(
            self.file_status_row, text="×", width=28, height=24, command=self.clear_file_selection, **SECONDARY
        ).pack(side="right", padx=6, pady=4)
        self.file_status_row.grid_remove()

        self.text = ctk.CTkTextbox(input_card, wrap="word", font=self.mono_font, corner_radius=10)
        self.text.grid(row=2, column=0, sticky="nsew", padx=16, pady=(8, 12))
        self._raw_text = self.text._textbox
        self._raw_text.bind("<<Modified>>", self._on_text_change)
        self._add_context_menu(self._raw_text)

        bottom = ctk.CTkFrame(input_card, fg_color="transparent")
        bottom.grid(row=3, column=0, sticky="ew", padx=16, pady=(0, 14))
        bottom.grid_columnconfigure(0, weight=1)
        self.settings_summary = ctk.CTkLabel(
            bottom, text="", font=self.hint_font, text_color=("gray45", "gray60"), anchor="w"
        )
        self.settings_summary.grid(row=0, column=0, sticky="w")
        self.generate_btn = ctk.CTkButton(
            bottom, text="生成二维码 ▶", font=self.big_button_font, height=40, width=180, command=self.on_generate
        )
        self.generate_btn.grid(row=0, column=1, sticky="e")

        self.status = ctk.CTkLabel(
            parent, text=INPUT_HINT,
            font=self.hint_font, text_color=("gray45", "gray60"), justify="left", anchor="w",
        )
        self.status.grid(row=1, column=0, sticky="ew", pady=(8, 0))

    def _build_right(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        preview_card = ctk.CTkFrame(parent, corner_radius=14)
        preview_card.grid(row=0, column=0, sticky="nsew")
        preview_card.grid_columnconfigure(0, weight=1)
        preview_card.grid_rowconfigure(1, weight=1)

        nav = ctk.CTkFrame(preview_card, fg_color="transparent")
        nav.grid(row=0, column=0, sticky="ew", padx=16, pady=(12, 0))
        self._section_label(nav, "二维码预览").pack(side="left", padx=(0, 10))
        self.prev_btn = ctk.CTkButton(nav, text="◀", width=36, command=lambda: self._nav(-1), state="disabled", **SECONDARY)
        self.prev_btn.pack(side="left")
        self.next_btn = ctk.CTkButton(nav, text="▶", width=36, command=lambda: self._nav(1), state="disabled", **SECONDARY)
        self.next_btn.pack(side="left", padx=6)
        self.page_label = ctk.CTkLabel(nav, text="尚未生成", font=self.hint_font)
        self.page_label.pack(side="left", padx=6)
        self.save_btn = ctk.CTkButton(nav, text="保存…", width=72, command=self.save_to_files, state="disabled", **SECONDARY)
        self.save_btn.pack(side="right")

        self.preview_well = ctk.CTkFrame(preview_card, fg_color="white", corner_radius=10)
        self.preview_well.grid(row=1, column=0, sticky="nsew", padx=16, pady=(10, 16))
        self.preview_well.grid_columnconfigure(0, weight=1)
        self.preview_well.grid_rowconfigure(0, weight=1)
        self.preview_well.grid_propagate(False)
        self.preview_label = ctk.CTkLabel(self.preview_well, text="", fg_color="white")
        self.preview_label.grid(row=0, column=0)
        self.preview_well.bind("<Configure>", self._on_preview_resize)

        self.result_status = ctk.CTkLabel(
            parent, text="", font=self.hint_font, text_color=("gray45", "gray60"), justify="left", anchor="w",
            wraplength=440,
        )
        self.result_status.grid(row=1, column=0, sticky="ew", pady=(8, 0))

    # ----------------------------------------------------------- actions
    def paste_clipboard(self):
        self.clear_file_selection()
        try:
            content = self.clipboard_get()
        except tk.TclError:
            messagebox.showinfo("粘贴", "剪贴板中没有文本内容")
            return
        self.text.insert("insert", content)
        self._on_text_change()

    def clear_text(self):
        self.clear_file_selection()
        self.text.delete("1.0", "end")
        self._on_text_change()

    def _on_text_change(self, event=None):
        self._raw_text.edit_modified(False)
        content = self.text.get("1.0", "end-1c")
        self.char_count.configure(text=f"{len(content)} 字符")

    def import_file(self):
        self.clear_file_selection()
        path = filedialog.askopenfilename(title="选择文本文件")
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            messagebox.showerror("导入失败", "文件不是 UTF-8 文本编码（如果是图片/压缩包等非文本文件，请用“上传文件…”）")
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", content)
        self._on_text_change()

    # ------------------------------------------------------- drag and drop
    def _enable_file_drop(self, widget):
        """Accept files dropped anywhere on the window (tkdnd targets are per widget, so register all)."""
        widget.drop_target_register(DND_FILES)
        widget.dnd_bind("<<DropEnter>>", self._on_drop_enter)
        widget.dnd_bind("<<DropLeave>>", self._on_drop_leave)
        widget.dnd_bind("<<Drop>>", self._on_drop)
        for child in widget.winfo_children():
            if not isinstance(child, tk.Menu):
                self._enable_file_drop(child)

    def _on_drop_enter(self, event):
        self.text.configure(border_width=2, border_color=("#3B8ED0", "#1F6AA5"))
        self.status.configure(text="松开鼠标即可上传该文件")
        return event.action

    def _on_drop_leave(self, event):
        self.text.configure(border_width=0)
        self.status.configure(text=INPUT_HINT)
        return event.action

    def _on_drop(self, event):
        self._on_drop_leave(event)
        paths = [Path(p) for p in self.tk.splitlist(event.data)]
        self.handle_dropped_paths(paths)
        return event.action

    def handle_dropped_paths(self, paths):
        files = [p for p in paths if p.is_file()]
        if not files:
            messagebox.showwarning("无法上传", "请拖入文件（不支持文件夹）")
            return
        if len(paths) > 1:
            messagebox.showinfo("一次只能上传一个文件", f"将上传第一个文件：{files[0].name}")
        self.select_upload_file(files[0])

    # ----------------------------------------------------------- upload
    def upload_file(self):
        path = filedialog.askopenfilename(title="选择要编码的文件")
        if not path:
            return
        self.select_upload_file(Path(path))

    def select_upload_file(self, path: Path):
        """Use path as the file to encode (QRD1 protocol), after size checks. Returns True if accepted."""
        size = Path(path).stat().st_size
        if size == 0:
            messagebox.showerror("文件为空", f"{Path(path).name} 是空文件")
            return False
        if size >= core.MAX_FILE_BYTES:
            messagebox.showerror(
                "文件过大", f"文件大小 {size / 1024:.1f} KB，需小于 {core.MAX_FILE_BYTES // 1024} KB"
            )
            return False
        if size > core.WARN_FILE_BYTES:
            proceed = messagebox.askyesno(
                "文件较大",
                f"文件大小 {size / 1024:.1f} KB，会生成较多张二维码、扫描会比较慢，确定继续吗？",
            )
            if not proceed:
                return False

        self.selected_file = Path(path)
        self.file_status_label.configure(text=f"已选择文件：{self.selected_file.name}（{size / 1024:.1f} KB）")
        self.file_status_row.grid()
        self._raw_text.configure(state="disabled")
        return True

    def clear_file_selection(self):
        if self.selected_file is None:
            return
        self.selected_file = None
        self.file_status_row.grid_remove()
        self._raw_text.configure(state="normal")
        self._on_text_change()

    def on_generate(self):
        content = None
        if self.selected_file is None:
            content = self.text.get("1.0", "end-1c")
            if not content.strip():
                messagebox.showwarning("提示", "请先输入或导入要编码的文本，或上传文件")
                return

        self.generate_btn.configure(state="disabled")
        self.status.configure(text="生成中…")
        self.update_idletasks()
        compress = self.compress_mode.get()
        chunk_size = int(self.chunk_size.get())
        ec_level = self.ec_level.get()
        try:
            if self.selected_file is not None:
                batch = core.generate_file_batch(
                    self.selected_file, chunk_size=chunk_size, ec_level=ec_level, compress=compress
                )
            elif self.text_format.get() == "plain":
                batch = core.generate_plain_text_batch(
                    content, chunk_size=chunk_size, ec_level=ec_level, newline=self.newline.get()
                )
            else:
                batch = core.generate_batch(content, chunk_size=chunk_size, ec_level=ec_level, compress=compress)
        except Exception as exc:
            messagebox.showerror("生成失败", str(exc))
            self.status.configure(text="")
            return
        finally:
            self.generate_btn.configure(state="normal")
            self.status.configure(text=INPUT_HINT)

        self.batch = batch
        self.current_index = 0
        self.save_btn.configure(state="normal")
        self._render_current()

    def _fit_size(self) -> int:
        """Largest square (in CTk logical px) that fits the preview area."""
        scaling = ScalingTracker.get_widget_scaling(self.preview_well)
        w = self.preview_well.winfo_width() / scaling
        h = self.preview_well.winfo_height() / scaling
        return max(120, int(min(w, h)) - 2 * PREVIEW_PAD)

    def _on_preview_resize(self, event=None):
        if self.preview_size.get() != PREVIEW_AUTO or not self.batch:
            return
        fit = self._fit_size()
        if abs(fit - self._last_fit) > 4:
            self._render_current()

    def _render_current(self):
        batch = self.batch
        if not batch:
            return
        idx = self.current_index
        img = batch.images[idx]

        size = self.preview_size.get()
        if size == PREVIEW_AUTO:
            size = self._fit_size()
            self._last_fit = size
        scale = min(size / img.width, size / img.height)
        disp = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=disp)
        self.preview_label.configure(image=ctk_img, text="")
        self.preview_label.image = ctk_img

        self.page_label.configure(text=f"批次 {batch.session}   第 {idx + 1} / {batch.total} 张")
        if batch.flag == "R":
            summary = (
                f"纯文本（未压缩、未编码）：{batch.original_bytes} 字节，共 {batch.total} 张。"
                "按顺序扫入记事本即可得到原文"
            )
        else:
            ratio = batch.payload_bytes / batch.original_bytes if batch.original_bytes else 0
            mode = "已压缩" if batch.flag == "D" else "未压缩（压缩后更大，已自动跳过）"
            kind_line = f"文件：{batch.filename}\n" if batch.kind == "F" else ""
            summary = (
                f"{kind_line}QRD1 {mode}：原文 {batch.original_bytes} 字节 → 编码后 {batch.payload_bytes} 字节"
                f"（{ratio:.1%}），需用网页接收端还原"
            )
        self.result_status.configure(
            text=f"{summary}\n← → 或回车键翻页（扫码枪扫完常自动发送回车，可直接跳下一张）"
        )
        self.prev_btn.configure(state="normal" if idx > 0 else "disabled")
        self.next_btn.configure(state="normal" if idx < batch.total - 1 else "disabled")

    def _nav(self, delta):
        if not self.batch:
            return
        new_idx = self.current_index + delta
        if 0 <= new_idx < self.batch.total:
            self.current_index = new_idx
            self._render_current()

    def _on_return(self, event):
        if self.focus_get() is self._raw_text:
            return  # let Enter insert a newline while editing
        self._nav(1)

    def save_to_files(self):
        if not self.batch:
            messagebox.showinfo("保存", "请先生成二维码")
            return
        outdir = filedialog.askdirectory(title="选择保存目录")
        if not outdir:
            return
        try:
            saved = core.save_batch(self.batch, Path(outdir))
        except Exception as exc:
            messagebox.showerror("保存失败", str(exc))
            return
        messagebox.showinfo("已保存", f"已保存 {self.batch.total} 张图片和合并 PDF 到：\n{saved}")


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
