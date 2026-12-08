"""Compress text (or a small file) and render it as QRD2 Alphanumeric QR codes.

QRD2 protocol design (replacing legacy QRD1):
- Outer QR frame (100% ISO/IEC 18004 Alphanumeric charset `0-9A-Z $%*+-./:`):
      Q2.<session:5B36>.<index>/<total>.<base45-chunk>.<crc20:4B36>
  Every character uses QR Alphanumeric Mode (5.5 bits/char) with RFC 9285 Base45
  (16 bits per 3 chars = 16.5 QR bits -> 96.97% bit utilization, +29.3% net payload
  over Base64 in Byte Mode), and uppercase-only syntax allows 100% Caps Lock
  auto-recovery on USB HID keyboard-emulating scanners.
- Per-frame 20-bit CRC (`<crc20:4B36>`, 4 Base36 chars, never space) catches HID
  keystroke drops/swaps immediately on the exact scanned code.
- Inner one-time stream header (carried once in chunk 1, never repeated per QR):
      magic('Q', 1B) | flags(1B) | orig_crc32(4B BE) | name_len(1B) | name_utf8 | payload
  flags bit0: 0=text('T'), 1=file('F'); bits1..3: comp_id (0=plain, 1=deflate-raw, 2=brotli).
- Compression: Brotli quality 11 (`comp_id=2`, auto-falling back to plain `comp_id=0`
  if compressed bytes >= raw bytes). Decoded client-side via bundled offline `web/brotli.js`.
- Packing: exact ISO/IEC 18004 Alphanumeric capacity bin-packing for the chosen
  `(target_version, ec_level)` so non-final QR codes fill ~99%+ without overflowing.
"""
from __future__ import annotations

import math
import re
import secrets
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import brotli
import qrcode
import qrcode.util
from PIL import Image, ImageDraw, ImageFont
from qrcode.constants import ERROR_CORRECT_H, ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q

PROTOCOL = "Q2"
EC_LEVELS = {
    "L": ERROR_CORRECT_L,
    "M": ERROR_CORRECT_M,
    "Q": ERROR_CORRECT_Q,
    "H": ERROR_CORRECT_H,
}

BASE45_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"
BASE45_MAP = {ch: idx for idx, ch in enumerate(BASE45_CHARSET)}
BASE36_CHARSET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SESSION_LEN = 5

COMP_PLAIN = 0
COMP_DEFLATE_RAW = 1
COMP_BROTLI = 2
COMP_FLAG_LABELS = {COMP_PLAIN: "P", COMP_DEFLATE_RAW: "D", COMP_BROTLI: "B"}

# Balanced default: V25-M (117x117 modules, 1,451 Alphanumeric chars, ~952 net B/QR, 15% EC-M).
# Grounded in DS4608 hardware calibration where EC-M passed 100% through V35-M.
DEFAULT_VERSION = 25
DEFAULT_EC = "M"
VERSION_MIN = 10
VERSION_MAX = 35
COMPRESS_MODES = ("auto", "on", "off")

MAX_FILE_BYTES = 200 * 1024
WARN_FILE_BYTES = 40 * 1024

# Exact ISO/IEC 18004 Alphanumeric character capacity for Versions 1..40 x L/M/Q/H.
ALNUM_CAPACITY: dict[int, dict[str, int]] = {
    1: {"L": 25, "M": 20, "Q": 16, "H": 10},
    2: {"L": 47, "M": 38, "Q": 29, "H": 20},
    3: {"L": 77, "M": 61, "Q": 47, "H": 35},
    4: {"L": 114, "M": 90, "Q": 67, "H": 50},
    5: {"L": 154, "M": 122, "Q": 87, "H": 64},
    6: {"L": 195, "M": 154, "Q": 108, "H": 84},
    7: {"L": 224, "M": 178, "Q": 125, "H": 93},
    8: {"L": 279, "M": 221, "Q": 157, "H": 122},
    9: {"L": 335, "M": 262, "Q": 189, "H": 143},
    10: {"L": 395, "M": 311, "Q": 221, "H": 174},
    11: {"L": 468, "M": 366, "Q": 259, "H": 200},
    12: {"L": 535, "M": 419, "Q": 296, "H": 227},
    13: {"L": 619, "M": 483, "Q": 352, "H": 259},
    14: {"L": 667, "M": 528, "Q": 376, "H": 283},
    15: {"L": 758, "M": 600, "Q": 426, "H": 321},
    16: {"L": 854, "M": 656, "Q": 470, "H": 365},
    17: {"L": 938, "M": 734, "Q": 531, "H": 408},
    18: {"L": 1046, "M": 816, "Q": 574, "H": 452},
    19: {"L": 1153, "M": 909, "Q": 644, "H": 493},
    20: {"L": 1249, "M": 970, "Q": 702, "H": 557},
    21: {"L": 1352, "M": 1035, "Q": 742, "H": 587},
    22: {"L": 1460, "M": 1134, "Q": 823, "H": 640},
    23: {"L": 1588, "M": 1248, "Q": 890, "H": 672},
    24: {"L": 1704, "M": 1326, "Q": 963, "H": 744},
    25: {"L": 1853, "M": 1451, "Q": 1041, "H": 779},
    26: {"L": 1990, "M": 1542, "Q": 1094, "H": 864},
    27: {"L": 2132, "M": 1637, "Q": 1172, "H": 910},
    28: {"L": 2223, "M": 1732, "Q": 1263, "H": 958},
    29: {"L": 2369, "M": 1839, "Q": 1322, "H": 1016},
    30: {"L": 2520, "M": 1994, "Q": 1429, "H": 1080},
    31: {"L": 2677, "M": 2113, "Q": 1499, "H": 1150},
    32: {"L": 2840, "M": 2238, "Q": 1618, "H": 1226},
    33: {"L": 3009, "M": 2369, "Q": 1700, "H": 1307},
    34: {"L": 3183, "M": 2506, "Q": 1787, "H": 1394},
    35: {"L": 3351, "M": 2632, "Q": 1867, "H": 1431},
    36: {"L": 3537, "M": 2780, "Q": 1966, "H": 1530},
    37: {"L": 3729, "M": 2894, "Q": 2071, "H": 1591},
    38: {"L": 3927, "M": 3054, "Q": 2181, "H": 1658},
    39: {"L": 4087, "M": 3220, "Q": 2298, "H": 1774},
    40: {"L": 4296, "M": 3391, "Q": 2420, "H": 1852},
}

QRD2_RE = re.compile(r"^Q2\.([0-9A-Z]{5})\.(\d+)/(\d+)\.([0-9A-Z $%*+\-./:]*)\.([0-9A-Z]{4})$")


@dataclass
class QRBatch:
    session: str
    flag: str  # 'B' (Brotli), 'D' (DEFLATE-raw), or 'P' (Plain)
    kind: str  # 'T' (text) or 'F' (file)
    total: int
    original_bytes: int
    payload_bytes: int
    target_version: int = DEFAULT_VERSION
    ec_level: str = DEFAULT_EC
    filename: str = ""
    images: list = field(default_factory=list)
    qr_matrices: list = field(default_factory=list)
    filenames: list = field(default_factory=list)
    payloads: list = field(default_factory=list)


def validate_version(version: int) -> int:
    if not isinstance(version, int) or isinstance(version, bool) or not (VERSION_MIN <= version <= VERSION_MAX):
        raise ValueError(f"目标二维码版本需在 {VERSION_MIN}–{VERSION_MAX} 之间: {version}")
    return version


def base45_encode(data: bytes) -> str:
    """Encode bytes using RFC 9285 Base45 (100% QR Alphanumeric)."""
    out: list[str] = []
    n = len(data)
    i = 0
    while i + 1 < n:
        x = (data[i] << 8) | data[i + 1]
        e, rem = divmod(x, 45 * 45)
        d, c = divmod(rem, 45)
        out.append(BASE45_CHARSET[c])
        out.append(BASE45_CHARSET[d])
        out.append(BASE45_CHARSET[e])
        i += 2
    if i < n:
        d, c = divmod(data[i], 45)
        out.append(BASE45_CHARSET[c])
        out.append(BASE45_CHARSET[d])
    return "".join(out)


def base45_decode(text: str) -> bytes:
    """Decode RFC 9285 Base45 string back to bytes."""
    if any(ch not in BASE45_MAP for ch in text):
        raise ValueError("Invalid Base45 character")
    n = len(text)
    if n % 3 == 1:
        raise ValueError("Invalid Base45 length (mod 3 == 1)")
    out = bytearray()
    i = 0
    while i + 2 < n:
        c = BASE45_MAP[text[i]]
        d = BASE45_MAP[text[i + 1]]
        e = BASE45_MAP[text[i + 2]]
        val = c + 45 * d + 2025 * e
        if val > 0xFFFF:
            raise ValueError(f"Base45 triplet overflow: {val}")
        out.append(val >> 8)
        out.append(val & 0xFF)
        i += 3
    if i < n:
        c = BASE45_MAP[text[i]]
        d = BASE45_MAP[text[i + 1]]
        val = c + 45 * d
        if val > 0xFF:
            raise ValueError(f"Base45 pair overflow: {val}")
        out.append(val)
    return bytes(out)


def crc20_base36(data_str: str) -> str:
    """Return 20-bit CRC encoded as 4 Base36 chars (0-9A-Z, never space)."""
    c = zlib.crc32(data_str.encode("ascii")) & 0xFFFFF
    chars = []
    for _ in range(4):
        c, r = divmod(c, 36)
        chars.append(BASE36_CHARSET[r])
    return "".join(reversed(chars))


def _frame_overhead(total_digits: int) -> int:
    # Q2.<5>.<idx>/<tot>.<b45>.<4> -> 3 + 5 + 1 + d + 1 + d + 1 + 1 + 4 = 16 + 2*d
    return 16 + 2 * total_digits


def net_bytes_per_qr(target_version: int, ec_level: str = DEFAULT_EC, total_digits: int = 2) -> int:
    """Return exact binary bytes carried by each non-final QR code for (target_version, ec_level)."""
    validate_version(target_version)
    if ec_level not in EC_LEVELS:
        raise ValueError(f"未知纠错等级: {ec_level}")
    max_alnum = ALNUM_CAPACITY[target_version][ec_level]
    avail_chars = max_alnum - _frame_overhead(total_digits)
    return max(2, (avail_chars // 3) * 2)


def estimate_qr_count(stream_bytes: int, target_version: int = DEFAULT_VERSION, ec_level: str = DEFAULT_EC) -> int:
    """Estimate QR count for `stream_bytes` (including ~7B header) at `(target_version, ec_level)`."""
    total_bytes = max(1, stream_bytes + 7)
    digits = 1
    total = 1
    for _ in range(3):
        b_per_qr = net_bytes_per_qr(target_version, ec_level, total_digits=digits)
        total = max(1, math.ceil(total_bytes / b_per_qr))
        new_digits = len(str(total))
        if new_digits == digits:
            return total
        digits = new_digits
    return total


def _compress_bytes(raw: bytes, compress: str) -> tuple[int, bytes]:
    if compress not in COMPRESS_MODES:
        raise ValueError(f"未知压缩模式: {compress}")
    if compress == "off":
        return COMP_PLAIN, raw
    compressed = brotli.compress(raw, quality=11)
    if compress == "on" or len(compressed) < len(raw):
        return COMP_BROTLI, compressed
    return COMP_PLAIN, raw


def _truncate_filename_utf8(filename: str, max_bytes: int = 255) -> bytes:
    raw = filename.encode("utf-8")
    if len(raw) <= max_bytes:
        return raw
    p = Path(filename)
    ext = p.suffix.encode("utf-8")
    if len(ext) >= max_bytes:
        return raw[:max_bytes].decode("utf-8", errors="ignore").encode("utf-8")
    stem_budget = max_bytes - len(ext)
    stem_part = p.stem.encode("utf-8")[:stem_budget].decode("utf-8", errors="ignore").encode("utf-8")
    return stem_part + ext


def build_qr_matrix(data: str, ec_level: str) -> tuple[int, list[list[bool]]]:
    """Build QR boolean module matrix forcing ISO/IEC 18004 Alphanumeric Mode."""
    if ec_level not in EC_LEVELS:
        raise ValueError(f"未知纠错等级: {ec_level}")
    qr = qrcode.QRCode(error_correction=EC_LEVELS[ec_level], box_size=1, border=0)
    qr.add_data(qrcode.util.QRData(data.encode("ascii"), mode=qrcode.util.MODE_ALPHA_NUM), optimize=0)
    qr.make(fit=True)
    return qr.version, qr.get_matrix()


def render_matrix_image(matrix: list[list[bool]], box_size: int, border: int) -> Image.Image:
    """Render a boolean QR matrix to a crisp binary RGB Image with zero interpolation blur."""
    mods = len(matrix)
    total_mods = mods + 2 * border
    px_size = total_mods * box_size
    base = Image.new("1", (total_mods, total_mods), 1)
    px = base.load()
    for r, row in enumerate(matrix):
        yr = r + border
        for c, val in enumerate(row):
            if val:
                px[c + border, yr] = 0
    if box_size > 1:
        base = base.resize((px_size, px_size), Image.Resampling.NEAREST)
    return base.convert("RGB")


def build_qr_image(data: str, ec_level: str, box_size: int, border: int) -> Image.Image:
    _, matrix = build_qr_matrix(data, ec_level)
    return render_matrix_image(matrix, box_size=box_size, border=border)


def add_caption(img: Image.Image, caption: str) -> Image.Image:
    font_size = max(16, img.width // 36)
    try:
        font = ImageFont.load_default(size=font_size)
    except TypeError:
        font = ImageFont.load_default()
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), caption, font=font)
    text_w, text_h = bbox[2] - bbox[0], bbox[3] - bbox[1]
    pad_top = max(6, font_size // 3)
    pad_bottom = max(14, font_size)
    canvas = Image.new("RGB", (img.width, img.height + text_h + pad_top + pad_bottom), "white")
    canvas.paste(img, (0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.text(
        ((img.width - text_w) / 2, img.height + pad_top - bbox[1]),
        caption,
        fill="#334155",
        font=font,
    )
    return canvas


def _pack_stream_chunks(stream: bytes, target_version: int, ec_level: str) -> list[bytes]:
    """Split `stream` into exact Version-aligned byte chunks (fixed-point on digit count)."""
    digits = 1
    chunks: list[bytes] = []
    for _ in range(4):
        b_per_qr = net_bytes_per_qr(target_version, ec_level, total_digits=digits)
        chunks = [stream[i : i + b_per_qr] for i in range(0, len(stream), b_per_qr)] or [b""]
        new_digits = len(str(len(chunks)))
        if new_digits <= digits:
            return chunks
        digits = new_digits
    return chunks


def _build_batch(
    raw: bytes,
    kind: str,
    filename: str,
    target_version: int,
    ec_level: str,
    box_size: int,
    border: int,
    compress: str,
) -> QRBatch:
    validate_version(target_version)
    if ec_level not in EC_LEVELS:
        raise ValueError(f"未知纠错等级: {ec_level}")

    comp_id, payload = _compress_bytes(raw, compress)
    flag = COMP_FLAG_LABELS[comp_id]
    orig_crc32 = zlib.crc32(raw) & 0xFFFFFFFF
    name_bytes = _truncate_filename_utf8(filename) if kind == "F" else b""
    flags_byte = (1 if kind == "F" else 0) | (comp_id << 1)
    stream = struct.pack(">BBIB", ord("Q"), flags_byte, orig_crc32, len(name_bytes)) + name_bytes + payload

    chunks = _pack_stream_chunks(stream, target_version, ec_level)
    total = len(chunks)
    session = "".join(secrets.choice(BASE36_CHARSET) for _ in range(SESSION_LEN))
    max_alnum = ALNUM_CAPACITY[target_version][ec_level]

    images, qr_matrices, filenames, payloads = [], [], [], []
    label = f"file: {filename}" if kind == "F" else ("brotli" if comp_id == COMP_BROTLI else "plain")

    for idx, ch_bytes in enumerate(chunks, start=1):
        b45 = base45_encode(ch_bytes)
        body = f"{PROTOCOL}.{session}.{idx}/{total}.{b45}"
        frame = f"{body}.{crc20_base36(body)}"
        if len(frame) > max_alnum:
            raise AssertionError(f"Frame length {len(frame)} exceeds V{target_version}-{ec_level} cap {max_alnum}")
        ver_actual, matrix = build_qr_matrix(frame, ec_level)
        if idx < total and ver_actual > target_version:
            raise AssertionError(f"Chunk {idx}/{total} overflowed V{target_version} -> V{ver_actual}")
        img = render_matrix_image(matrix, box_size=box_size, border=border)
        caption = f"{session}  {idx}/{total}  (V{ver_actual}-{ec_level} · {label})"
        images.append(add_caption(img, caption))
        qr_matrices.append(matrix)
        filenames.append(f"{session}_{idx:03d}_of_{total:03d}.png")
        payloads.append(frame)

    return QRBatch(
        session=session,
        flag=flag,
        kind=kind,
        total=total,
        original_bytes=len(raw),
        payload_bytes=len(payload),
        target_version=target_version,
        ec_level=ec_level,
        filename=filename,
        images=images,
        qr_matrices=qr_matrices,
        filenames=filenames,
        payloads=payloads,
    )


def decode_qrd2_frame(frame: str, normalize_case: bool = True) -> tuple[str, int, int, bytes]:
    """Parse and verify a single QRD2 frame; strips only CR/LF (Base45 uses space)."""
    s = frame.strip("\r\n")
    if normalize_case:
        s = s.upper()
    m = QRD2_RE.match(s)
    if not m:
        raise ValueError("Invalid QRD2 frame syntax")
    session, idx_s, tot_s, b45, crc_str = m.groups()
    expected = crc20_base36(f"{PROTOCOL}.{session}.{idx_s}/{tot_s}.{b45}")
    if crc_str != expected:
        raise ValueError(f"Chunk CRC20 mismatch: got {crc_str}, expected {expected}")
    idx, tot = int(idx_s), int(tot_s)
    if idx < 1 or tot < 1 or idx > tot:
        raise ValueError(f"Chunk index out of range: {idx}/{tot}")
    return session, idx, tot, base45_decode(b45)


def reassemble_qrd2(frames: list[str], normalize_case: bool = True) -> dict:
    """Reassemble, decompress, and CRC32-verify a complete list of QRD2 frames."""
    chunks: dict[int, bytes] = {}
    sess_ref = None
    tot_ref = None
    for frame in frames:
        sess, idx, tot, chunk_bytes = decode_qrd2_frame(frame, normalize_case=normalize_case)
        if sess_ref is None:
            sess_ref, tot_ref = sess, tot
        elif sess != sess_ref or tot != tot_ref:
            raise ValueError("Mixed sessions or mismatched totals")
        chunks[idx] = chunk_bytes
    if tot_ref is None or len(chunks) != tot_ref:
        raise ValueError(f"Incomplete batch: got {len(chunks)} of {tot_ref}")

    stream = b"".join(chunks[i] for i in range(1, tot_ref + 1))
    if len(stream) < 7:
        raise ValueError("Truncated QRD2 stream header")
    magic, flags_byte, orig_crc32, name_len = struct.unpack(">BBIB", stream[:7])
    if magic != ord("Q") or len(stream) < 7 + name_len:
        raise ValueError("Invalid QRD2 stream header")
    filename = stream[7 : 7 + name_len].decode("utf-8") if name_len else ""
    payload = stream[7 + name_len :]
    comp_id = (flags_byte >> 1) & 0x7
    if comp_id == COMP_PLAIN:
        raw = payload
    elif comp_id == COMP_DEFLATE_RAW:
        raw = zlib.decompress(payload, -15)
    elif comp_id == COMP_BROTLI:
        raw = brotli.decompress(payload)
    else:
        raise ValueError(f"Unknown compression id: {comp_id}")

    actual_crc = zlib.crc32(raw) & 0xFFFFFFFF
    if actual_crc != orig_crc32:
        raise ValueError(f"Stream CRC32 mismatch: {actual_crc:#x} != {orig_crc32:#x}")
    return {
        "session": sess_ref,
        "kind": "F" if (flags_byte & 1) else "T",
        "comp_id": comp_id,
        "filename": filename,
        "raw": raw,
    }


def generate_batch(
    text: str,
    target_version: int = DEFAULT_VERSION,
    ec_level: str = DEFAULT_EC,
    box_size: int = 8,
    border: int = 4,
    compress: str = "auto",
) -> QRBatch:
    if not text.strip():
        raise ValueError("输入文本为空")
    return _build_batch(text.encode("utf-8"), "T", "", target_version, ec_level, box_size, border, compress)


def generate_file_batch(
    file_path,
    target_version: int = DEFAULT_VERSION,
    ec_level: str = DEFAULT_EC,
    box_size: int = 8,
    border: int = 4,
    compress: str = "auto",
) -> QRBatch:
    file_path = Path(file_path)
    raw = file_path.read_bytes()
    if not raw:
        raise ValueError("文件为空")
    if len(raw) >= MAX_FILE_BYTES:
        raise ValueError(f"文件过大（{len(raw) / 1024:.1f}KB），需小于 {MAX_FILE_BYTES // 1024}KB")
    return _build_batch(raw, "F", file_path.name, target_version, ec_level, box_size, border, compress)


def save_batch(batch: QRBatch, outdir: Path, write_pdf: bool = True) -> Path:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    for img, fname in zip(batch.images, batch.filenames):
        img.save(outdir / fname)
    if write_pdf and batch.images:
        pdf_path = outdir / f"{batch.session}.pdf"
        batch.images[0].save(pdf_path, save_all=True, append_images=batch.images[1:])
    return outdir
