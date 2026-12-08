"""Build the offline Linux package for the QR receiver web page.

Usage (from the project root):
    .venv-windows\\Scripts\\python.exe deploy\\build_linux_package.py

Output: dist/qr-receiver-web-linux-<YYYYMMDD>.tar.gz
Text files are written with LF line endings (git on Windows may check them out
with CRLF, which breaks bash), scripts get mode 0755, and SHA256SUMS is added.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import io
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOP = "qr-receiver-web-linux"

# (source, path inside package, executable)
FILES = [
    (ROOT / "web" / "index.html", "html/index.html", False),
    (ROOT / "web" / "style.css", "html/style.css", False),
    (ROOT / "web" / "brotli.js", "html/brotli.js", False),
    (ROOT / "web" / "app.js", "html/app.js", False),
    (ROOT / "deploy" / "linux" / "install.sh", "install.sh", True),
    (ROOT / "deploy" / "linux" / "uninstall.sh", "uninstall.sh", True),
    (ROOT / "deploy" / "linux" / "check.sh", "check.sh", True),
    (ROOT / "deploy" / "linux" / "README.txt", "README.txt", False),
    (ROOT / "deploy" / "linux" / "conf" / "qr-receiver.nginx.conf", "conf/qr-receiver.nginx.conf", False),
    (ROOT / "deploy" / "linux" / "conf" / "qr-receiver.service", "conf/qr-receiver.service", False),
]


def lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def add(tar: tarfile.TarFile, name: str, data: bytes, executable: bool, mtime: float) -> None:
    info = tarfile.TarInfo(f"{TOP}/{name}")
    info.size = len(data)
    info.mode = 0o755 if executable else 0o644
    info.mtime = mtime
    tar.addfile(info, io.BytesIO(data))


def main() -> int:
    missing = [str(src) for src, _, _ in FILES if not src.is_file()]
    if missing:
        print("缺少文件：\n  " + "\n  ".join(missing), file=sys.stderr)
        return 1

    contents = {name: (lf(src.read_bytes()), exe) for src, name, exe in FILES}
    for name, (data, exe) in contents.items():
        if exe and not data.startswith(b"#!/usr/bin/env bash\n"):
            print(f"{name}: 第一行必须是 #!/usr/bin/env bash", file=sys.stderr)
            return 1
    sums = "".join(f"{hashlib.sha256(d).hexdigest()}  {n}\n" for n, (d, _) in contents.items())

    out_dir = ROOT / "dist"
    out_dir.mkdir(exist_ok=True)
    out = out_dir / f"{TOP}-{dt.date.today():%Y%m%d}.tar.gz"
    now = dt.datetime.now().timestamp()
    with tarfile.open(out, "w:gz") as tar:
        for name, (data, exe) in contents.items():
            add(tar, name, data, exe, now)
        add(tar, "SHA256SUMS", sums.encode(), False, now)

    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    print(f"已生成 {out}  ({out.stat().st_size / 1024:.1f} KB)")
    print(f"SHA256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
