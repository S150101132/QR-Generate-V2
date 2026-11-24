import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from qrgen import core
from qrgen.gui import App, DEFAULT_COMPRESS, DEFAULT_EC, PREVIEW_AUTO


class WindowsGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = App()
        cls.app.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.app.destroy()

    def test_windows_edit_controls(self):
        app = self.app
        edit_menu = app.nametowidget(app.menubar.entrycget("编辑", "menu"))
        self.assertEqual(edit_menu.entrycget("粘贴", "accelerator"), "Ctrl+V")
        self.assertTrue(app._raw_text.bind("<Button-3>"), "Right click must open the menu")
        self.assertTrue(app._raw_text.bind("<Control-a>"), "Ctrl+A must select all")

    def test_recommended_defaults(self):
        self.assertEqual(core.DEFAULT_CHUNK_SIZE, 750)
        self.assertEqual(self.app.chunk_size.get(), 750)
        self.assertEqual(self.app.ec_level.get(), DEFAULT_EC)
        self.assertEqual(self.app.compress_mode.get(), DEFAULT_COMPRESS)
        self.assertEqual(self.app.text_format.get(), "plain")
        self.assertEqual(self.app.preview_size.get(), PREVIEW_AUTO)

    def test_settings_live_in_menu(self):
        menubar = self.app.menubar
        labels = [
            menubar.entrycget(i, "label")
            for i in range(menubar.index("end") + 1)
            if menubar.type(i) == "cascade"
        ]
        self.assertEqual(labels, ["文件", "编辑", "设置", "视图"])
        # no settings widgets left on the page itself
        for widget_name in ("chunk_size_label", "size_value_label"):
            self.assertFalse(hasattr(self.app, widget_name), f"{widget_name} should be in the menu, not on the page")

    def test_file_drop_targets_registered(self):
        app = self.app
        self.assertTrue(app.TkdndVersion, "tkdnd extension must load")
        # plain Tk widgets (CTk widgets forward bind() to inner widgets, so query those)
        for widget in (app, app._raw_text, app.preview_label._label):
            self.assertTrue(widget.bind("<<Drop>>"), f"{widget} must handle <<Drop>>")

    def test_dropped_file_is_uploaded(self):
        app = self.app
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "数据 file.txt"
            path.write_text("drop me " * 100, encoding="utf-8")
            # tkdnd passes Tcl-quoted lists; braces wrap paths that contain spaces
            event = SimpleNamespace(data="{%s}" % path.as_posix(), action="copy")
            app._on_drop(event)
            self.assertEqual(app.selected_file, path)
            app.on_generate()
            self.assertEqual(app.batch.kind, "F")
            self.assertTrue(app.batch.payloads[0].startswith("QRD1|"))
            app.clear_file_selection()
        self.assertIsNone(app.selected_file)

    def test_generate_with_defaults(self):
        app = self.app
        app.clear_text()
        app.text.insert("1.0", "hello world " * 200)
        app._on_text_change()
        self.assertIn("张", app.char_count.cget("text"))
        app.on_generate()
        self.assertIsNotNone(app.batch)
        self.assertIn("750", app.settings_summary.cget("text"))
        self.assertEqual(app.batch.flag, "R", "pasted text must default to plain text")
        self.assertEqual("".join(app.batch.payloads), "hello world " * 200)
        self.assertEqual(app.newline.get(), "cr")
        self.assertAlmostEqual(app.progress_bar.get(), 1 / app.batch.total, places=3)
        if app.batch.total > 1:
            app._nav(1)
            self.assertAlmostEqual(app.progress_bar.get(), 2 / app.batch.total, places=3)
        app.clear_text()

    def test_clear_and_undo_restores_state(self):
        app = self.app
        app.clear_text()
        app.text.insert("1.0", "recoverable payload")
        app._on_text_change(schedule_auto=False)
        app.on_generate()
        self.assertIsNotNone(app.batch)
        old_session = app.batch.session

        app.clear_text()
        self.assertIsNone(app.batch)
        self.assertEqual(app.text.get("1.0", "end-1c"), "")
        self.assertTrue(app.toast._visible)

        # Trigger Undo from toast
        app.toast._on_action()
        self.assertEqual(app.text.get("1.0", "end-1c"), "recoverable payload")
        self.assertIsNotNone(app.batch)
        self.assertEqual(app.batch.session, old_session)
        app.clear_text()

    def test_text_file_auto_detected_and_switchable(self):
        app = self.app
        app.clear_text()
        with tempfile.TemporaryDirectory() as tmp:
            txt_path = Path(tmp) / "note.txt"
            txt_path.write_text("你好，这是可编辑文本", encoding="utf-8")
            self.assertTrue(app.select_upload_file(txt_path))
            self.assertEqual(app.batch.kind, "F")
            self.assertIsNotNone(app._selected_file_text_info)

            app._convert_file_to_text_mode()
            self.assertIsNone(app.selected_file)
            self.assertEqual(app.batch.flag, "R")
            self.assertIn("可编辑文本", app.text.get("1.0", "end-1c"))
        app.clear_text()

    def test_settings_change_regenerates_active_batch(self):
        app = self.app
        app.clear_text()
        app.text.insert("1.0", "A" * 900)
        app._on_text_change(schedule_auto=False)
        app.on_generate()
        self.assertEqual(app.batch.total, 2)

        app.chunk_size.set(300)
        app._on_settings_changed(regenerate=True)
        self.assertEqual(app.batch.total, 3)

        app.chunk_size.set(core.DEFAULT_CHUNK_SIZE)
        app._on_settings_changed(regenerate=True)
        self.assertEqual(app.batch.total, 2)
        app.clear_text()

    def test_beep_toggle_replaces_copy_save_buttons(self):
        app = self.app
        for name in ("copy_img_btn", "save_btn"):
            self.assertFalse(hasattr(app, name), f"{name} was replaced by the 听扫码声自动翻页 checkbox; copy/save live in the 文件 menu")
        self.assertEqual(app.beep_nav_check.cget("text"), "听扫码声自动翻页")
        self.assertFalse(app.beep_nav.get(), "the microphone must stay off until the user ticks the box")
        file_menu = app.nametowidget(app.menubar.entrycget("文件", "menu"))
        file_menu.index("复制当前二维码图片")
        file_menu.index("保存二维码到文件…")

    def test_scanner_beep_turns_to_next_code(self):
        app = self.app
        app.clear_text()
        app.text.insert("1.0", "B" * 2000)
        app._on_text_change(schedule_auto=False)
        app.on_generate()
        total = app.batch.total
        self.assertGreater(total, 2)
        for expected in range(1, total):
            app._on_scanner_beep()
            self.assertEqual(app.current_index, expected)
        app._on_scanner_beep()  # past the last code: stays put
        self.assertEqual(app.current_index, total - 1)
        app.clear_text()
        app._on_scanner_beep()  # no batch: nothing happens
        self.assertIsNone(app.batch)

    def test_animator_respects_reduced_motion(self):
        app = self.app
        app.animator.enabled = False
        vals = []
        app.animator.animate_float("test.v", 0.0, 1.0, 200, lambda t: t, vals.append)
        self.assertEqual(vals, [1.0])


if __name__ == "__main__":
    unittest.main()
