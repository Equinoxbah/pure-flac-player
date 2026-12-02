"""生成 README 用的界面截图（裁掉透明外扩）。

用法：
    python tools/make_screenshot.py                  # 输出到 <项目根>/docs
    python tools/make_screenshot.py --music <目录>    # 指定示例曲目目录
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from flacplayer.mainwindow import MainWindow
from flacplayer.metadata import scan_folder

OUT_DIR = os.path.join(ROOT, "docs")
DEMO_DIR = os.path.join(ROOT, "Default track")

_ap = argparse.ArgumentParser()
_ap.add_argument("--music", default=DEMO_DIR, help="示例曲目目录（默认 Default track）")
_args, _rest = _ap.parse_known_args()

os.makedirs(OUT_DIR, exist_ok=True)

app = QApplication(sys.argv)
win = MainWindow()
win.show()
tracks = [t for t in scan_folder(_args.music) if t.extra.get("valid") is not False]
win.library.clear()
win.library.add(tracks)
win._refresh_list()


def save_cover_crop(name):
    pm = win.grab()
    dpr = pm.devicePixelRatio() or 1.0
    s = int(win.SHADOW * dpr)
    pm2 = pm.copy(s, s, pm.width() - 2 * s, pm.height() - 2 * s)
    out = os.path.join(OUT_DIR, f"{name}.png")
    pm2.save(out)
    print("saved", out, pm2.size(), flush=True)


QTimer.singleShot(500, lambda: win._play_index(2))
QTimer.singleShot(3000, lambda: save_cover_crop("screenshot"))


def mini():
    win._toggle_mini()
    QTimer.singleShot(800, lambda: save_cover_crop("screenshot_mini"))


QTimer.singleShot(3400, mini)
QTimer.singleShot(4600, app.quit)
app.exec()
