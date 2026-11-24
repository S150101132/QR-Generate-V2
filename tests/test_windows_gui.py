import unittest

from qrgen.gui import App


class WindowsGuiTests(unittest.TestCase):
    def test_windows_edit_controls(self):
        app = App()
        try:
            app.withdraw()
            self.assertIn("Ctrl+V", app.status.cget("text"))
            self.assertTrue(app._raw_text.bind("<Button-3>"), "Right click must open the menu")
            self.assertTrue(app._raw_text.bind("<Control-a>"), "Ctrl+A must select all")
        finally:
            app.destroy()


if __name__ == "__main__":
    unittest.main()
