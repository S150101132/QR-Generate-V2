import tempfile
import unittest
from pathlib import Path

from qrgen import core


class TextBatchTests(unittest.TestCase):
    def test_text_uses_qrd2_and_roundtrips(self):
        text = "Server: 10.1.2.3\nUser: admin\n中文配置说明\n" * 60
        batch = core.generate_batch(text)
        self.assertEqual(batch.kind, "T")
        self.assertIn(batch.flag, ("B", "P"))
        self.assertEqual(batch.target_version, core.DEFAULT_VERSION)
        self.assertEqual(batch.ec_level, core.DEFAULT_EC)
        self.assertTrue(all(p.startswith(f"Q2.{batch.session}.") for p in batch.payloads))
        self.assertEqual(batch.total, len(batch.images))
        self.assertEqual(batch.total, len(batch.qr_matrices))

        rec = core.reassemble_qrd2(batch.payloads)
        self.assertEqual(rec["kind"], "T")
        self.assertEqual(rec["raw"].decode("utf-8"), text)

    def test_plain_text_mode_removed(self):
        self.assertFalse(hasattr(core, "generate_plain_text_batch"), "raw-text QR mode was removed; encode via QRD2")

    def test_empty_text_rejected(self):
        with self.assertRaises(ValueError):
            core.generate_batch("   \n")

    def test_incompressible_falls_back_to_plain(self):
        # 256 distinct bytes of pseudo-random data cannot shrink under Brotli
        import hashlib
        raw = b"".join(hashlib.sha256(f"seed:{i}".encode()).digest() for i in range(4))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "random.bin"
            path.write_bytes(raw)
            batch = core.generate_file_batch(path, compress="auto")
        self.assertEqual(batch.flag, "P")
        rec = core.reassemble_qrd2(batch.payloads)
        self.assertEqual(rec["raw"], raw)
        self.assertEqual(rec["filename"], "random.bin")


class FileBatchTests(unittest.TestCase):
    def test_uploaded_file_uses_qrd2_with_chinese_filename(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "测试报告_2026_配置.txt"
            path.write_text("abc " * 500, encoding="utf-8")
            batch = core.generate_file_batch(path)
        self.assertEqual(batch.kind, "F")
        self.assertTrue(all(p.startswith(f"Q2.{batch.session}.") for p in batch.payloads))
        rec = core.reassemble_qrd2(batch.payloads)
        self.assertEqual(rec["kind"], "F")
        self.assertEqual(rec["filename"], "测试报告_2026_配置.txt")
        self.assertEqual(rec["raw"].decode("utf-8"), "abc " * 500)


if __name__ == "__main__":
    unittest.main()
