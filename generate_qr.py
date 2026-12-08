#!/usr/bin/env python3
"""CLI wrapper around qrgen.core: compress text into scannable QRD2 QR codes."""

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
    parser = argparse.ArgumentParser(description="Compress text into one or more QRD2 Alphanumeric QR codes.")
    parser.add_argument("text", nargs="?", help="Text to encode (omit to use -f/-c/stdin).")
    parser.add_argument("-f", "--file", help="Read input text from a file.")
    parser.add_argument("-c", "--clipboard", action="store_true", help="Read input text from the system clipboard.")
    parser.add_argument("-o", "--outdir", default="output", help="Directory to write QR images/PDF into.")
    parser.add_argument(
        "--version", type=int, default=core.DEFAULT_VERSION,
        help=(
            f"Target QR Version ({core.VERSION_MIN}-{core.VERSION_MAX}, "
            f"default {core.DEFAULT_VERSION} = ~{core.net_bytes_per_qr(core.DEFAULT_VERSION, core.DEFAULT_EC)} B/QR at EC-{core.DEFAULT_EC})."
        ),
    )
    parser.add_argument("--ec", choices=list(core.EC_LEVELS), default=core.DEFAULT_EC, help=f"Error correction level (default {core.DEFAULT_EC}).")
    parser.add_argument(
        "--compress", choices=list(core.COMPRESS_MODES), default="auto",
        help="Compression mode: auto (default, Brotli-11 if smaller), on, or off.",
    )
    parser.add_argument("--box-size", type=int, default=8, help="Pixel size per QR module (default 8).")
    parser.add_argument("--border", type=int, default=4, help="Quiet-zone border in modules (default 4).")
    parser.add_argument("--no-pdf", action="store_true", help="Skip generating the combined multi-page PDF.")
    args = parser.parse_args()

    text = read_input(args)
    batch = core.generate_batch(
        text,
        target_version=args.version,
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
    mode = {"B": "brotli+base45", "D": "deflate+base45", "P": "plain+base45"}[batch.flag]
    print(
        f"\nsession={batch.session}  chunks={batch.total}  version<=V{batch.target_version}-{batch.ec_level}  mode={mode}\n"
        f"original={batch.original_bytes}B  payload={batch.payload_bytes}B  ratio={ratio:.2%}"
    )


if __name__ == "__main__":
    main()
