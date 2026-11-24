"""Compress text (or a small file) and render it as one or more QR codes.

Each QR code carries a small machine-readable header so a receiver
(scanning the codes in any order, via a keyboard-emulating scanner)
can reassemble and decompress the original text or file:

    QRD1|<session>|<flag>|<kind>|<index>|<total>|<name>|<base64-chunk>

- session: 6 hex chars identifying this batch, so chunks from
  different runs are never mixed together.
- flag: 'D' = raw-DEFLATE-compressed then base64; 'P' = plain, base64 only
  (used automatically when compression would not shrink the data).
- kind: 'T' = text (receiver decodes the reassembled bytes as UTF-8 and
  shows it); 'F' = file (receiver offers it as a binary download).
- index/total: 1-based chunk position and chunk count.
- name: base64 of the original filename, UTF-8 encoded; empty for text.

Raw DEFLATE (zlib with no header/trailer, wbits=-15) is used rather than
brotli or zlib-wrapped DEFLATE: the receiver is a browser-based web app,
and the standard `DecompressionStream('deflate-raw')` Web API decodes
exactly this format natively, with zero server-side dependencies or
external libraries. Brotli compresses ~20-35% smaller but isn't one of
the formats DecompressionStream supports, so it would need a JS decoder
library shipped to the client -- not worth it for a receiver that should
work by just opening a page.
"""

import base64
import uuid
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import qrcode
from qrcode.constants import ERROR_CORRECT_L, ERROR_CORRECT_M, ERROR_CORRECT_Q, ERROR_CORRECT_H
from PIL import Image, ImageDraw, ImageFont

PROTOCOL = "QRD1"
EC_LEVELS = {"L": ERROR_CORRECT_L, "M": ERROR_CORRECT_M, "Q": ERROR_CORRECT_Q, "H": ERROR_CORRECT_H}

# 750 base64 chars/chunk gives QR version 22 (105x105 modules) at EC level M:
# 2.5x fewer codes than the old 300 (version 13). Denser codes need a larger
# on-screen preview to scan reliably off a monitor; lower it via the GUI
# 设置 menu or --chunk-size if a scanner struggles.
DEFAULT_CHUNK_SIZE = 750

# A QR-code file transfer is scan-by-scan, so it only makes sense for small
# files. 200KB already needs ~900 codes at the default chunk size; anything
# bigger belongs on a USB drive or a real network transfer.
MAX_FILE_BYTES = 200 * 1024
WARN_FILE_BYTES = 40 * 1024


@dataclass
class QRBatch:
    session: str
    flag: str  # 'D' (deflate-compressed), 'P' (plain base64) or 'R' (raw text, no QRD1 header)
    kind: str  # 'T' (text) or 'F' (file)
    total: int
    original_bytes: int
    payload_bytes: int
    filename: str = ""
    images: list = field(default_factory=list)
    filenames: list = field(default_factory=list)
    payloads: list = field(default_factory=list)  # exact string encoded in each QR code


def split_text_utf8(text: str, max_bytes: int) -> list[str]:
    """Split text into pieces of at most max_bytes UTF-8 bytes, never inside a character or a CRLF pair.

    Joining the pieces gives back the original text exactly.
    """
    if max_bytes < 4:
        raise ValueError("每张二维码字符数过小")
    pieces, current, size = [], [], 0
    i = 0
    while i < len(text):
        unit = text[i : i + 2] if text.startswith("\r\n", i) else text[i]
        unit_bytes = len(unit.encode("utf-8"))
        if current and size + unit_bytes > max_bytes:
            pieces.append("".join(current))
            current, size = [], 0
        current.append(unit)
        size += unit_bytes
        i += len(unit)
    if current:
        pieces.append("".join(current))
    return pieces


COMPRESS_MODES = ("auto", "on", "off")


def _compress_bytes(raw: bytes, compress: str) -> tuple[str, str]:
    if compress not in COMPRESS_MODES:
        raise ValueError(f"未知压缩模式: {compress}")

    if compress == "off":
        return "P", base64.b64encode(raw).decode("ascii")

    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)  # raw deflate, no zlib/gzip wrapper
    compressed = compressor.compress(raw) + compressor.flush()
    if compress == "on" or len(compressed) < len(raw):
        return "D", base64.b64encode(compressed).decode("ascii")
    return "P", base64.b64encode(raw).decode("ascii")


def encode_payload(text: str, compress: str = "auto") -> tuple[str, str]:
    return _compress_bytes(text.encode("utf-8"), compress)


def chunk_string(s: str, size: int) -> list[str]:
    if not s:
        return [""]
    return [s[i : i + size] for i in range(0, len(s), size)]


def build_qr_image(data: str, ec_level: str, box_size: int, border: int) -> Image.Image:
    qr = qrcode.QRCode(
        error_correction=EC_LEVELS[ec_level],
        box_size=box_size,
        border=border,
    )
    qr.add_data(data)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")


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


def _build_batch(
    raw: bytes,
    kind: str,
    filename: str,
    chunk_size: int,
    ec_level: str,
    box_size: int,
    border: int,
    compress: str,
) -> QRBatch:
    if ec_level not in EC_LEVELS:
        raise ValueError(f"未知纠错等级: {ec_level}")

    flag, payload_b64 = _compress_bytes(raw, compress)
    name_b64 = base64.b64encode(filename.encode("utf-8")).decode("ascii") if filename else ""
    chunks = chunk_string(payload_b64, chunk_size)
    total = len(chunks)
    session = uuid.uuid4().hex[:6]

    images, filenames, payloads = [], [], []
    for idx, chunk in enumerate(chunks, start=1):
        line = f"{PROTOCOL}|{session}|{flag}|{kind}|{idx}|{total}|{name_b64}|{chunk}"
        img = build_qr_image(line, ec_level, box_size, border)
        label = f"file: {filename}" if kind == "F" else ("compressed" if flag == "D" else "plain")
        caption = f"{session}  {idx}/{total}  ({label})"
        images.append(add_caption(img, caption))
        filenames.append(f"{session}_{idx:03d}_of_{total:03d}.png")
        payloads.append(line)

    payload_len = len(base64.b64decode(payload_b64))
    return QRBatch(
        payloads=payloads,
        session=session,
        flag=flag,
        kind=kind,
        total=total,
        original_bytes=len(raw),
        payload_bytes=payload_len,
        filename=filename,
        images=images,
        filenames=filenames,
    )


def generate_batch(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    ec_level: str = "M",
    box_size: int = 8,
    border: int = 4,
    compress: str = "auto",
) -> QRBatch:
    if not text.strip():
        raise ValueError("输入文本为空")
    return _build_batch(text.encode("utf-8"), "T", "", chunk_size, ec_level, box_size, border, compress)


# Line endings written into plain-text QR codes. A USB HID keyboard scanner
# (Zebra DS4608) by default types control characters as Alt+numpad codes
# (Keypad Emulation), which editors insert as invisible characters, so line
# breaks vanish. After "Disable Keypad Emulation" + "Enable Function Key
# Mapping", a key log confirmed CR -> Return key, LF -> Ctrl+J (dropped by
# Notepad, "Join Lines" in Notepad++), Tab -> Tab. So CR alone is the only line
# ending that reliably becomes a line break.
NEWLINES = {"cr": "\r", "crlf": "\r\n", "lf": "\n"}
DEFAULT_NEWLINE = "cr"


def normalize_newlines(text: str, newline: str = DEFAULT_NEWLINE) -> str:
    if newline not in NEWLINES:
        raise ValueError(f"未知换行符: {newline}")
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    return unified.replace("\n", NEWLINES[newline])


def generate_plain_text_batch(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    ec_level: str = "M",
    box_size: int = 8,
    border: int = 4,
    newline: str = DEFAULT_NEWLINE,
) -> QRBatch:
    """Encode text as-is: each QR code holds a plain slice of the text, no header, no compression.

    Any scanner can read it straight into Notepad; scanning all codes in order
    reproduces the text. Line breaks are normalized to `newline` (CRLF by
    default) so scanners type them as Enter. chunk_size is the UTF-8 byte limit
    per code (equal to the character count for English text).
    """
    if not text.strip():
        raise ValueError("输入文本为空")
    if ec_level not in EC_LEVELS:
        raise ValueError(f"未知纠错等级: {ec_level}")

    text = normalize_newlines(text, newline)
    pieces = split_text_utf8(text, chunk_size)
    total = len(pieces)
    session = uuid.uuid4().hex[:6]
    images, filenames = [], []
    for idx, piece in enumerate(pieces, start=1):
        img = build_qr_image(piece, ec_level, box_size, border)
        images.append(add_caption(img, f"{session}  {idx}/{total}  (text)"))
        filenames.append(f"{session}_{idx:03d}_of_{total:03d}.png")

    raw_len = len(text.encode("utf-8"))
    return QRBatch(
        session=session,
        flag="R",
        kind="T",
        total=total,
        original_bytes=raw_len,
        payload_bytes=raw_len,
        images=images,
        filenames=filenames,
        payloads=pieces,
    )


def generate_file_batch(
    file_path,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    ec_level: str = "M",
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
    return _build_batch(raw, "F", file_path.name, chunk_size, ec_level, box_size, border, compress)


def save_batch(batch: QRBatch, outdir: Path, write_pdf: bool = True) -> Path:
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    for img, fname in zip(batch.images, batch.filenames):
        img.save(outdir / fname)
    if write_pdf and batch.images:
        pdf_path = outdir / f"{batch.session}.pdf"
        batch.images[0].save(pdf_path, save_all=True, append_images=batch.images[1:])
    return outdir
