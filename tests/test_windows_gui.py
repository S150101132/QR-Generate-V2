import unittest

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
        self.assertIn("Ctrl+V", app.status.cget("text"))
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

    def test_generate_with_defaults(self):
        app = self.app
        app.text.insert("1.0", "hello world " * 200)
        app.on_generate()
        self.assertIsNotNone(app.batch)
        self.assertIn("750", app.settings_summary.cget("text"))
        self.assertEqual(app.batch.flag, "R", "pasted text must default to plain text")
        self.assertEqual("".join(app.batch.payloads), "hello world " * 200)


if __name__ == "__main__":
    unittest.main()
