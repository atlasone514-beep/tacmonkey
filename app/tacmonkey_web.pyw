"""TACMonkey 2.0 window from source: python tacmonkey_web.pyw (TACMonkey.exe / farm_ui.pyw opens
it too, see web_main.py). A test copy built from this file sits in its own folder and uses
another install's data: data-folder.txt next to the exe names that folder.
"""
import os
import sys
from pathlib import Path

if getattr(sys, "frozen", False) and not os.environ.get("TACMONKEY_DATA"):
    _pointer = Path(sys.executable).parent / "data-folder.txt"
    if _pointer.exists():
        _data = _pointer.read_text(encoding="utf-8").strip()
        if _data and Path(_data).is_dir():
            os.environ["TACMONKEY_DATA"] = _data

try:
    import webview  # noqa: F401
except ImportError:   # pythonw has no console: say it in a box
    import ctypes
    ctypes.windll.user32.MessageBoxW(
        None, "The 2.0 window needs pywebview:\n\npip install pywebview", "TACMonkey", 0x10)
    sys.exit(1)

import web_main  # noqa: E402

if __name__ == "__main__":
    web_main.main()
