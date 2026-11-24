"""Modern (CustomTkinter) GUI for the QR compression/generation tool."""

import platform
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from . import core

ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")

PREVIEW_MIN = 160
PREVIEW_MAX = 700
PREVIEW_DEFAULT = 380

MONO_FONT_FAMILY = {"Darwin": "Menlo", "Windows": "Consolas"}.get(platform.system(), "Courier New")
IS_MAC = platform.system() == "Darwin"
SHORTCUT_KEY = "Cmd" if IS_MAC else "Ctrl"
INPUT_HINT = f"提示：文字可直接粘贴（{SHORTCUT_KEY}+V）或从文件导入。"

SECONDARY = dict(fg_color=("gray85", "gray25"), hover_color=("gray75", "gray35"), text_color=("gray10", "gray95"))


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("二维码压缩生成工具")
        self.geometry("1100x660")
        self.minsize(920, 520)

        self.batch = None
        self.current_index = 0
        self.selected_file: Path | None = None
        self.preview_size = tk.IntVar(value=PREVIEW_DEFAULT)

        self.header_font = ctk.CTkFont(size=22, weight="bold")
        self.section_font = ctk.CTkFont(size=13, weight="bold")
        self.hint_font = ctk.CTkFont(size=12)
        self.mono_font = ctk.CTkFont(family=MONO_FONT_FAMILY, size=13)
        self.big_button_font = ctk.CTkFont(size=14, weight="bold")

        self._build_menu()
        self._build_widgets()

        self.bind("<Return>", self._on_return)
        self.bind("<KP_Enter>", self._on_return)
        self.bind("<Right>", lambda e: self._nav(1))
        self.bind("<Left>", lambda e: self._nav(-1))

    # ---------------------------------------------------------------- menu
    def _build_menu(self):
        menubar = tk.Menu(self)
        edit = tk.Menu(menubar, tearoff=0)
        edit.add_command(label="剪切", accelerator=f"{SHORTCUT_KEY}+X", command=lambda: self._raw_text.event_generate("<<Cut>>"))
        edit.add_command(label="复制", accelerator=f"{SHORTCUT_KEY}+C", command=lambda: self._raw_text.event_generate("<<Copy>>"))
        edit.add_command(label="粘贴", accelerator=f"{SHORTCUT_KEY}+V", command=self.paste_clipboard)
        edit.add_command(label="全选", accelerator=f"{SHORTCUT_KEY}+A", command=self._select_all)
        menubar.add_cascade(label="编辑", menu=edit)
        self.config(menu=menubar)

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
        if IS_MAC:
            widget.bind("<Button-2>", show_menu)
            widget.bind("<Control-Button-1>", show_menu)
        modifier = "Command" if IS_MAC else "Control"
        widget.bind(f"<{modifier}-a>", lambda e: self._select_all())

    # ------------------------------------------------------------- layout
    def _build_widgets(self):
        PAD = 18

        self.grid_columnconfigure(0, weight=1, uniform="col")
        self.grid_columnconfigure(1, weight=1, uniform="col")
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, columnspan=2, sticky="w", padx=PAD, pady=(PAD, 6))
        ctk.CTkLabel(header, text="二维码压缩生成工具", font=self.header_font).pack(side="left")

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=1, column=0, sticky="nsew", padx=(PAD, 9), pady=(0, PAD))
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(9, PAD), pady=(0, PAD))

        self._build_left(left)
        self._build_right(right)

    def _section_label(self, parent, text):
        return ctk.CTkLabel(parent, text=text, font=self.section_font, text_color=("gray30", "gray70"))

    def _build_left(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        # --- input card ---
        input_card = ctk.CTkFrame(parent, corner_radius=14)
        input_card.grid(row=0, column=0, sticky="nsew")
        input_card.grid_columnconfigure(0, weight=1)
        input_card.grid_rowconfigure(3, weight=1)

        self._section_label(input_card, "输入文本").grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        toolbar = ctk.CTkFrame(input_card, fg_color="transparent")
        toolbar.grid(row=1, column=0, sticky="ew", padx=16)
        ctk.CTkButton(toolbar, text="从文件导入…", width=110, command=self.import_file, **SECONDARY).pack(side="left")
        ctk.CTkButton(toolbar, text="上传文件…", width=100, command=self.upload_file, **SECONDARY).pack(
            side="left", padx=8
        )
        ctk.CTkButton(toolbar, text="粘贴剪贴板", width=100, command=self.paste_clipboard, **SECONDARY).pack(
            side="left", padx=(0, 8)
        )
        ctk.CTkButton(toolbar, text="清空", width=64, command=self.clear_text, **SECONDARY).pack(side="left")
        self.char_count = ctk.CTkLabel(toolbar, text="0 字符", font=self.hint_font, text_color=("gray45", "gray60"))
        self.char_count.pack(side="right")

        self.file_status_row = ctk.CTkFrame(input_card, fg_color=("gray90", "gray20"), corner_radius=8)
        self.file_status_row.grid(row=2, column=0, sticky="ew", padx=16, pady=(10, 0))
        self.file_status_label = ctk.CTkLabel(self.file_status_row, text="", font=self.hint_font, anchor="w")
        self.file_status_label.pack(side="left", padx=10, pady=6, fill="x", expand=True)
        ctk.CTkButton(
            self.file_status_row, text="×", width=28, height=24, command=self.clear_file_selection, **SECONDARY
        ).pack(side="right", padx=6, pady=4)
        self.file_status_row.grid_remove()

        self.text = ctk.CTkTextbox(input_card, wrap="word", font=self.mono_font, corner_radius=10)
        self.text.grid(row=3, column=0, sticky="nsew", padx=16, pady=(10, 16))
        self._raw_text = self.text._textbox
        self._raw_text.bind("<<Modified>>", self._on_text_change)
        self._add_context_menu(self._raw_text)

        # --- options card ---
        opts_card = ctk.CTkFrame(parent, corner_radius=14)
        opts_card.grid(row=1, column=0, sticky="ew", pady=(14, 0))
        opts_card.grid_columnconfigure(0, weight=1)

        self._section_label(opts_card, "生成选项").grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        chunk_row = ctk.CTkFrame(opts_card, fg_color="transparent")
        chunk_row.grid(row=1, column=0, sticky="ew", padx=16)
        chunk_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(chunk_row, text="每张二维码字符数", font=self.hint_font).grid(row=0, column=0, sticky="w")
        self.chunk_size = tk.IntVar(value=core.DEFAULT_CHUNK_SIZE)
        ctk.CTkSlider(
            chunk_row, from_=100, to=2000, number_of_steps=38, variable=self.chunk_size,
            command=self._on_chunk_size_change,
        ).grid(row=0, column=1, sticky="ew", padx=10)
        self.chunk_size_label = ctk.CTkLabel(chunk_row, text=str(core.DEFAULT_CHUNK_SIZE), width=44, font=self.hint_font)
        self.chunk_size_label.grid(row=0, column=2)
        ctk.CTkLabel(
            chunk_row, text="越小越易扫描，但张数越多", font=self.hint_font, text_color=("gray45", "gray60")
        ).grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 0))

        ec_row = ctk.CTkFrame(opts_card, fg_color="transparent")
        ec_row.grid(row=2, column=0, sticky="ew", padx=16, pady=(12, 0))
        ctk.CTkLabel(ec_row, text="纠错等级", font=self.hint_font).pack(side="left", padx=(0, 10))
        self.ec_level = tk.StringVar(value="M")
        ctk.CTkSegmentedButton(ec_row, values=["L", "M", "Q", "H"], variable=self.ec_level).pack(side="left")

        compress_row = ctk.CTkFrame(opts_card, fg_color="transparent")
        compress_row.grid(row=3, column=0, sticky="ew", padx=16, pady=(10, 16))
        ctk.CTkLabel(compress_row, text="压缩", font=self.hint_font).pack(side="left", padx=(0, 10))
        self._compress_map = {"自动": "auto", "开启": "on", "关闭": "off"}
        self.compress_mode = tk.StringVar(value="自动")
        ctk.CTkSegmentedButton(
            compress_row, values=list(self._compress_map), variable=self.compress_mode
        ).pack(side="left")

        self.generate_btn = ctk.CTkButton(
            opts_card, text="生成二维码 ▶", font=self.big_button_font, height=42, command=self.on_generate
        )
        self.generate_btn.grid(row=4, column=0, sticky="ew", padx=16, pady=(0, 16))

        self.status = ctk.CTkLabel(
            parent, text=INPUT_HINT,
            font=self.hint_font, text_color=("gray45", "gray60"), justify="left", anchor="w", wraplength=440,
        )
        self.status.grid(row=2, column=0, sticky="ew", pady=(10, 0))

    def _build_right(self, parent):
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(0, weight=1)

        preview_card = ctk.CTkFrame(parent, corner_radius=14)
        preview_card.grid(row=0, column=0, sticky="nsew")
        preview_card.grid_columnconfigure(0, weight=1)
        preview_card.grid_rowconfigure(3, weight=1)

        self._section_label(preview_card, "二维码预览").grid(row=0, column=0, sticky="w", padx=16, pady=(14, 6))

        nav = ctk.CTkFrame(preview_card, fg_color="transparent")
        nav.grid(row=1, column=0, sticky="ew", padx=16)
        self.prev_btn = ctk.CTkButton(nav, text="◀", width=36, command=lambda: self._nav(-1), state="disabled", **SECONDARY)
        self.prev_btn.pack(side="left")
        self.next_btn = ctk.CTkButton(nav, text="▶", width=36, command=lambda: self._nav(1), state="disabled", **SECONDARY)
        self.next_btn.pack(side="left", padx=6)
        self.page_label = ctk.CTkLabel(nav, text="尚未生成", font=self.hint_font)
        self.page_label.pack(side="left", padx=10)
        self.save_btn = ctk.CTkButton(nav, text="保存到文件…", command=self.save_to_files, state="disabled", **SECONDARY)
        self.save_btn.pack(side="right")

        size_row = ctk.CTkFrame(preview_card, fg_color="transparent")
        size_row.grid(row=2, column=0, sticky="ew", padx=16, pady=(10, 0))
        size_row.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(size_row, text="显示大小", font=self.hint_font).grid(row=0, column=0, sticky="w")
        ctk.CTkSlider(
            size_row, from_=PREVIEW_MIN, to=PREVIEW_MAX, variable=self.preview_size, command=self._on_size_change,
        ).grid(row=0, column=1, sticky="ew", padx=10)
        self.size_value_label = ctk.CTkLabel(size_row, text=f"{PREVIEW_DEFAULT}px", width=48, font=self.hint_font)
        self.size_value_label.grid(row=0, column=2)

        preview_well = ctk.CTkFrame(preview_card, fg_color="white", corner_radius=10)
        preview_well.grid(row=3, column=0, sticky="nsew", padx=16, pady=16)
        preview_well.grid_columnconfigure(0, weight=1)
        preview_well.grid_rowconfigure(0, weight=1)
        self.preview_label = ctk.CTkLabel(preview_well, text="", fg_color="white")
        self.preview_label.grid(row=0, column=0)

        self.result_status = ctk.CTkLabel(
            parent, text="", font=self.hint_font, text_color=("gray45", "gray60"), justify="left", anchor="w",
            wraplength=440,
        )
        self.result_status.grid(row=1, column=0, sticky="ew", pady=(10, 0))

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

    def upload_file(self):
        path = filedialog.askopenfilename(title="选择要编码的文件")
        if not path:
            return
        size = Path(path).stat().st_size
        if size >= core.MAX_FILE_BYTES:
            messagebox.showerror(
                "文件过大", f"文件大小 {size / 1024:.1f} KB，需小于 {core.MAX_FILE_BYTES // 1024} KB"
            )
            return
        if size > core.WARN_FILE_BYTES:
            proceed = messagebox.askyesno(
                "文件较大",
                f"文件大小 {size / 1024:.1f} KB，会生成较多张二维码、扫描会比较慢，确定继续吗？",
            )
            if not proceed:
                return

        self.selected_file = Path(path)
        self.file_status_label.configure(text=f"已选择文件：{self.selected_file.name}（{size / 1024:.1f} KB）")
        self.file_status_row.grid()
        self._raw_text.configure(state="disabled")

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
        compress = self._compress_map[self.compress_mode.get()]
        chunk_size = int(self.chunk_size.get())
        ec_level = self.ec_level.get()
        try:
            if self.selected_file is not None:
                batch = core.generate_file_batch(
                    self.selected_file, chunk_size=chunk_size, ec_level=ec_level, compress=compress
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

    def _on_chunk_size_change(self, value):
        self.chunk_size_label.configure(text=str(int(float(value))))

    def _on_size_change(self, value):
        self.size_value_label.configure(text=f"{int(float(value))}px")
        if self.batch:
            self._render_current()

    def _render_current(self):
        batch = self.batch
        if not batch:
            return
        idx = self.current_index
        img = batch.images[idx]

        size = int(self.preview_size.get())
        scale = min(size / img.width, size / img.height)
        disp = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=disp)
        self.preview_label.configure(image=ctk_img, text="")
        self.preview_label.image = ctk_img

        ratio = batch.payload_bytes / batch.original_bytes if batch.original_bytes else 0
        mode = "已压缩" if batch.flag == "D" else "未压缩（压缩后更大，已自动跳过）"
        kind_line = f"文件：{batch.filename}\n" if batch.kind == "F" else ""
        self.page_label.configure(text=f"批次 {batch.session}   第 {idx + 1} / {batch.total} 张")
        self.result_status.configure(
            text=(
                f"{kind_line}{mode}：原文 {batch.original_bytes} 字节 → 编码后 {batch.payload_bytes} 字节（{ratio:.1%}）\n"
                f"← → 或回车键翻页（扫码枪扫完常自动发送回车，可直接跳下一张）"
            )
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
