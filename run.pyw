"""FLAC播放器 启动器（.pyw：双击无控制台窗口）。"""
from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# 依赖缺失时给出可读提示，而不是一闪而过的 traceback
_MISSING = []
try:
    import PySide6  # noqa: F401
except ImportError:
    _MISSING.append("PySide6-Essentials")
try:
    import soundfile  # noqa: F401
except ImportError:
    _MISSING.append("soundfile")
try:
    import sounddevice  # noqa: F401
except ImportError:
    _MISSING.append("sounddevice")
try:
    import mutagen  # noqa: F401
except ImportError:
    _MISSING.append("mutagen")

if _MISSING:
    msg = ("缺少运行依赖：" + "、".join(_MISSING) +
           "\n\n请在命令行执行：\n    pip install -r requirements.txt")
    try:
        import tkinter.messagebox as mb
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        mb.showerror("FLAC播放器 · 缺少依赖", msg)
    except Exception:
        print(msg)
    sys.exit(1)

from run import main

if __name__ == "__main__":
    sys.exit(main())
