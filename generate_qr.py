#!/usr/bin/env python3
"""CLI wrapper around qrgen.core: compress text into scannable QR codes."""

import argparse
import sys
import tkinter as tk
from pathlib import Path

from qrgen import core


def read_input(args: argparse.Namespace) -> str:
    if args.file:
        return Path(args.file).read_text(encoding="utf-8")
    if args.clipboard:
        root = tk.Tk()
        root.withdraw()
        try:
            return root.clipboard_get()
        finally:
            root.destroy()
    if args.text:
        return args.text
    data = sys.stdin.read()
    if not data:
        raise SystemExit("No input text provided (use TEXT, -f/--file, -c/--clipboard, or stdin).")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="Compress text into one or more scannable QR codes.")
    parser.add_argument("text", nargs="?", help="Text to encode (omit to use -f/-c/stdin).")
    parser.add_argument("-f", "--file", help="Read input text from a file.")
    parser.add_argument("-c", "--clipboard", action="store_true", help="Read input text from the system clipboard.")
    parser.add_argument("-o", "--outdir", default="output", help="Directory to write QR images/PDF into.")
    parser.add_argument(
        "--chunk-size", type=int, default=core.DEFAULT_CHUNK_SIZE,
        help=f"Base64 characters per QR code (default {core.DEFAULT_CHUNK_SIZE}).",
    )
    parser.add_argument(
        "--format", choices=["plain", "qrd1"], default="plain",
        help="plain (default): raw text, scannable straight into Notepad; qrd1: compressed protocol for web/index.html.",
    )
    parser.add_argument(
        "--newline", choices=list(core.NEWLINES), default=core.DEFAULT_NEWLINE,
        help="Line endings for --format plain (default cr: typed as Enter once the scanner's Function Key Mapping is enabled).",
    )
    parser.add_argument("--ec", choices=list(core.EC_LEVELS), default="M", help="Error correction level (default M).")
    parser.add_argument(
        "--compress", choices=list(core.COMPRESS_MODES), default="auto",
        help="Compression mode: auto (default, only if smaller), on, or off.",
    )
    parser.add_argument("--box-size", type=int, default=8, help="Pixel size per QR module (default 8).")
    parser.add_argument("--border", type=int, default=4, help="Quiet-zone border in modules (default 4).")
    parser.add_argument("--no-pdf", action="store_true", help="Skip generating the combined multi-page PDF.")
    args = parser.parse_args()

    text = read_input(args)
    if args.format == "plain":
        batch = core.generate_plain_text_batch(
            text, chunk_size=args.chunk_size, ec_level=args.ec, box_size=args.box_size, border=args.border,
            newline=args.newline,
        )
    else:
        batch = core.generate_batch(
            text,
            chunk_size=args.chunk_size,
            ec_level=args.ec,
            box_size=args.box_size,
            border=args.border,
            compress=args.compress,
        )
    outdir = core.save_batch(batch, Path(args.outdir), write_pdf=not args.no_pdf)

    for fname in batch.filenames:
        print(f"wrote {outdir / fname}")
    if not args.no_pdf:
        print(f"wrote {outdir / (batch.session + '.pdf')}")

    ratio = batch.payload_bytes / batch.original_bytes if batch.original_bytes else 0
    mode = {"D": "deflate+base64", "P": "base64 only", "R": "plain text"}[batch.flag]
    print(
        f"\nsession={batch.session}  chunks={batch.total}  mode={mode}\n"
        f"original={batch.original_bytes}B  payload={batch.payload_bytes}B  ratio={ratio:.2%}"
    )


if __name__ == "__main__":
    main()
