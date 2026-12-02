"""FLAC播放器 —— 无损音乐播放器入口。"""
from __future__ import annotations

import ctypes
import os
import sys

try:
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("FLAC.Player.1")
except Exception:
    pass

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from flacplayer.icon import app_icon
from flacplayer.library import DEFAULT_LIBRARY, ensure_default_library
from flacplayer.mainwindow import MainWindow
from flacplayer.metadata import AUDIO_EXTS


def _playable_args(argv: list[str]) -> list[str]:
    """取出命令行里的文件/文件夹（双击文件、拖到图标、文件关联都会走到这里）。"""
    out = []
    for a in argv:
        if a.startswith("-"):
            continue
        if os.path.isdir(a):
            out.append(os.path.abspath(a))
        elif os.path.isfile(a) and os.path.splitext(a)[1].lower() in AUDIO_EXTS:
            out.append(os.path.abspath(a))
    return out


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName("FLAC播放器")
    app.setOrganizationName("FLAC")
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(app_icon())

    # 默认曲库目录：不存在就建好，示例曲目已挪到这里
    ensure_default_library()

    win = MainWindow()
    win.show()

    paths = _playable_args(sys.argv[1:])
    if paths:
        # 有参数：导入并直接播放第一个文件
        win._scan(paths, autoplay=True)
    else:
        # 无参数且曲库为空：自动导入默认目录
        QTimer.singleShot(200, win._bootstrap_library)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
