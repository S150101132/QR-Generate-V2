import tempfile
import unittest
from pathlib import Path

from qrgen import core


class SplitTextTests(unittest.TestCase):
    def test_round_trip_and_byte_limit(self):
        text = "Hello 世界 🙂\r\nلسلام عليكم\n" * 80
        pieces = core.split_text_utf8(text, 50)
        self.assertEqual("".join(pieces), text)
        for p in pieces:
            self.assertLessEqual(len(p.encode("utf-8")), 50)
            self.assertFalse(p.endswith("\r") and len(p) < len(text), "CRLF must not be split")

    def test_ascii_uses_full_chunk(self):
        pieces = core.split_text_utf8("a" * 1600, 750)
        self.assertEqual([len(p) for p in pieces], [750, 750, 100])


class PlainTextBatchTests(unittest.TestCase):
    def test_payload_is_raw_text(self):
        text = "Server: 10.1.2.3\nUser: admin\n" * 60
        batch = core.generate_plain_text_batch(text)
        self.assertEqual(batch.flag, "R")
        self.assertEqual("".join(batch.payloads), text)
        self.assertTrue(all(not p.startswith("QRD1|") for p in batch.payloads))
        self.assertEqual(batch.total, len(batch.images))
        self.assertGreater(batch.total, 1)

    def test_empty_text_rejected(self):
        with self.assertRaises(ValueError):
            core.generate_plain_text_batch("   \n")


class FileBatchTests(unittest.TestCase):
    def test_uploaded_file_still_uses_qrd1(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data.txt"
            path.write_text("abc " * 500, encoding="utf-8")
            batch = core.generate_file_batch(path)
        self.assertEqual(batch.kind, "F")
        self.assertTrue(all(p.startswith(f"QRD1|{batch.session}|") for p in batch.payloads))


if __name__ == "__main__":
    unittest.main()
