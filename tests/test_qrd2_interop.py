"""End-to-end QRD2 protocol, RFC 9285 Base45, JS web/app.js interop, and fault-injection tests."""
from __future__ import annotations

import hashlib
import json
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from qrgen import core

ROOT = Path(__file__).resolve().parent.parent
WEB_APP_JS = ROOT / "web" / "app.js"


def run_node_qrd2_reassemble(frames: list[str]) -> dict:
    """Invoke the exact production JS decoder in web/app.js (+ web/brotli.js) via Node.js."""
    js = r"""
const fs = require("fs");
const qrd2 = require(process.argv[1]);
const frames = JSON.parse(fs.readFileSync(0, "utf8"));
(async () => {
  const chunks = new Map();
  let sess = null, total = null, capsRecoveredAny = false;
  for (const f of frames) {
    const d = qrd2.decodeQrd2Frame(f, true);
    if (!d.ok) throw new Error("Frame decode failed: " + d.error);
    if (sess === null) { sess = d.session; total = d.total; }
    if (d.session !== sess || d.total !== total) throw new Error("Session/total mismatch");
    if (d.capsRecovered) capsRecoveredAny = true;
    chunks.set(d.idx, d.bytes);
  }
  const out = await qrd2.reassembleQrd2Chunks(chunks, total);
  process.stdout.write(JSON.stringify({
    kind: out.kind,
    flag: out.flag,
    filename: out.filename,
    capsRecoveredAny,
    raw_hex: Buffer.from(out.bytes).toString("hex"),
  }));
})().catch((e) => {
  console.error(e.stack || e.message);
  process.exit(1);
});
"""
    res = subprocess.run(
        ["node", "-e", js, str(WEB_APP_JS)],
        input=json.dumps(frames),
        text=True,
        capture_output=True,
        check=True,
    )
    return json.loads(res.stdout)


class QRD2InteropAndFaultTests(unittest.TestCase):
    def test_rfc9285_vectors_python_and_js(self):
        vectors = [
            (b"AB", "BB8"),
            (b"Hello!!", "%69 VD92EX0"),
            (b"base-45", "UJCLQE7W581"),
            (b"ietf!", "QED8WEX0"),
        ]
        for raw, expected in vectors:
            self.assertEqual(core.base45_encode(raw), expected)
            self.assertEqual(core.base45_decode(expected), raw)

        js = r"""
const qrd2 = require(process.argv[1]);
const vectors = [
  ["4142", "BB8"],
  ["48656c6c6f2121", "%69 VD92EX0"],
  ["626173652d3435", "UJCLQE7W581"],
  ["6965746621", "QED8WEX0"],
];
for (const [hex, enc] of vectors) {
  const dec = qrd2.base45Decode(enc);
  if (Buffer.from(dec).toString("hex") !== hex) throw new Error("Mismatch on " + enc);
}
"""
        subprocess.run(["node", "-e", js, str(WEB_APP_JS)], check=True)

    def test_bin_packing_fill_rate_and_no_version_overflow(self):
        # 12 KB incompressible binary -> multi-chunk batch at V25-M
        raw = b"".join(hashlib.sha256(f"pack:{i}".encode()).digest() for i in range(384))
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "data.bin"
            p.write_bytes(raw)
            batch = core.generate_file_batch(p, target_version=25, ec_level="M", compress="off")
        self.assertGreaterEqual(batch.total, 10)
        cap = core.ALNUM_CAPACITY[25]["M"]
        for idx, frame in enumerate(batch.payloads):
            self.assertLessEqual(len(frame), cap)
            if idx < batch.total - 1:
                self.assertGreaterEqual(len(frame) / cap, 0.98)
            mods = len(batch.qr_matrices[idx])
            ver = (mods - 17) // 4
            self.assertLessEqual(ver, 25)

    def test_python_to_web_js_end_to_end_roundtrips(self):
        # 1. Mixed Chinese + code text (compressed via Brotli-11)
        code_text = (ROOT / "qrgen" / "core.py").read_text(encoding="utf-8") + "\n# 中文校验 10.38.33.15\n"
        b_text = core.generate_batch(code_text, target_version=25, ec_level="M")
        self.assertEqual(b_text.flag, "B")
        out_text = run_node_qrd2_reassemble(b_text.payloads)
        self.assertEqual(out_text["kind"], "T")
        self.assertEqual(bytes.fromhex(out_text["raw_hex"]).decode("utf-8"), code_text)

        # 2. Caps Lock inverted + out-of-order + duplicate chunks
        rng = random.Random(2026)
        shuffled_caps = [p.swapcase() for p in b_text.payloads] + [b_text.payloads[0].swapcase()]
        rng.shuffle(shuffled_caps)
        out_caps = run_node_qrd2_reassemble(shuffled_caps)
        self.assertTrue(out_caps["capsRecoveredAny"])
        self.assertEqual(bytes.fromhex(out_caps["raw_hex"]).decode("utf-8"), code_text)

        # 3. 1-byte file & incompressible binary file with Chinese filename
        for fname, raw in [("x.txt", b"Z"), ("测试_2026_配置.bin", b"".join(hashlib.sha256(f"f:{i}".encode()).digest() for i in range(120)))]:
            with tempfile.TemporaryDirectory() as tmp:
                fp = Path(tmp) / fname
                fp.write_bytes(raw)
                bf = core.generate_file_batch(fp, target_version=22, ec_level="M")
            out_f = run_node_qrd2_reassemble(bf.payloads)
            self.assertEqual(out_f["kind"], "F")
            self.assertEqual(out_f["filename"], fname)
            self.assertEqual(bytes.fromhex(out_f["raw_hex"]), raw)

    def test_fault_injection_zero_silent_corruption(self):
        text = (ROOT / "qrgen" / "core.py").read_text(encoding="utf-8")
        batch = core.generate_batch(text, target_version=20, ec_level="M", compress="off")
        frames = batch.payloads
        rng = random.Random(99)
        trials = 200

        # 1. Single-char drop
        for _ in range(trials):
            f = rng.choice(frames)
            pos = rng.randint(0, len(f) - 1)
            with self.assertRaises(ValueError):
                core.decode_qrd2_frame(f[:pos] + f[pos + 1 :])

        # 2. Single-char substitution
        for _ in range(trials):
            f = rng.choice(frames)
            pos = rng.randint(0, len(f) - 1)
            alt = rng.choice([c for c in core.BASE45_CHARSET if c != f[pos]])
            with self.assertRaises(ValueError):
                core.decode_qrd2_frame(f[:pos] + alt + f[pos + 1 :])

        # 3. Adjacent transposition
        for _ in range(trials):
            f = rng.choice(frames)
            diffs = [i for i in range(len(f) - 1) if f[i] != f[i + 1]]
            pos = rng.choice(diffs)
            with self.assertRaises(ValueError):
                core.decode_qrd2_frame(f[:pos] + f[pos + 1] + f[pos] + f[pos + 2 :])

        # 4. Forged chunk CRC caught by whole-stream CRC32
        sess, idx, tot, b0 = core.decode_qrd2_frame(frames[0])
        tampered = b0[:-1] + bytes([b0[-1] ^ 0x01])
        tbody = f"Q2.{sess}.{idx}/{tot}.{core.base45_encode(tampered)}"
        forged = f"{tbody}.{core.crc20_base36(tbody)}"
        with self.assertRaises(ValueError):
            core.reassemble_qrd2([forged] + frames[1:])


if __name__ == "__main__":
    unittest.main()
