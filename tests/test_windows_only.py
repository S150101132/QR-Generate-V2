"""Guard: the client is Windows-only, so macOS code paths must not come back."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCANNED = ["qrgen", "web", "tests", ".claude", "README-Windows.md", "app_main.py",
           "generate_qr.py", "QRGenerator.spec", "build_windows.bat", "setup_windows.bat", "start_windows.bat"]
MAC_MARKERS = re.compile(r"Darwin|py2app|IS_MAC|\bCmd\+|<Command-|/Users/|venv/bin|\.app/Contents|/Applications\b")


class WindowsOnlyTests(unittest.TestCase):
    def test_no_macos_files(self):
        for name in ("setup.py", "venv", ".DS_Store"):
            self.assertFalse((ROOT / name).exists(), f"{name} is a macOS leftover; delete it (client is Windows-only)")

    def test_scripts_have_no_control_characters(self):
        # sed once turned "\a" in "qrgen\assets" into a BEL character; catch that kind of damage.
        for name in ("build_windows.bat", "setup_windows.bat", "start_windows.bat", "QRGenerator.spec"):
            text = (ROOT / name).read_text(encoding="utf-8")
            bad = sorted({hex(ord(c)) for c in text if ord(c) < 32 and c not in "\r\n\t"})
            self.assertEqual(bad, [], f"{name} contains control characters {bad}; rewrite the line with a plain editor")

    def test_app_icon_bundled(self):
        self.assertTrue((ROOT / "qrgen" / "assets" / "app.ico").is_file(), "qrgen/assets/app.ico is missing")
        self.assertIn("qrgen\\assets\\app.ico", (ROOT / "build_windows.bat").read_text(encoding="utf-8"))

    def test_no_macos_code(self):
        hits = []
        for entry in SCANNED:
            path = ROOT / entry
            files = [path] if path.is_file() else [p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
            for f in files:
                if f.name == Path(__file__).name:
                    continue
                for n, line in enumerate(f.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if MAC_MARKERS.search(line):
                        hits.append(f"{f.relative_to(ROOT)}:{n}: {line.strip()}")
        self.assertEqual(hits, [], "macOS-specific code found; use the Windows equivalent (Ctrl, Consolas, .venv-windows):\n" + "\n".join(hits))


if __name__ == "__main__":
    unittest.main()
