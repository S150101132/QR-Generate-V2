"""py2app build config. Run after local testing passes:

    ./venv/bin/pip install py2app
    ./venv/bin/python3 setup.py py2app

Produces dist/QR压缩生成工具.app (self-contained, installable by
dragging into /Applications; no system Python needed to run it).
"""

from setuptools import setup

APP = ["app_main.py"]
DATA_FILES = []
OPTIONS = {
    "argv_emulation": False,
    "packages": ["qrgen", "customtkinter", "PIL", "qrcode"],
    "iconfile": None,
    "plist": {
        "CFBundleName": "QR压缩生成工具",
        "CFBundleDisplayName": "QR压缩生成工具",
        "CFBundleShortVersionString": "0.1.0",
        "CFBundleIdentifier": "com.local.qrgen",
        "NSHighResolutionCapable": True,
    },
}

setup(
    app=APP,
    name="QRGenerator",
    data_files=DATA_FILES,
    options={"py2app": OPTIONS},
    setup_requires=["py2app"],
)
