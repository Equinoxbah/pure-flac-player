"""生成歌词页与桌面歌词的截图。

注意：截图里会出现歌词文本，请只使用自己可合法使用的曲目
（如 tools/make_demo_music.py 生成的示例专辑）来跑本脚本。

用法：
    python tools/shot_lyrics.py                 # 自动在 Default track 里找一首
    python tools/shot_lyrics.py "某首歌.flac"    # 指定曲目
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from flacplayer.library import DEFAULT_LIBRARY
from flacplayer.mainwindow import MainWindow
from flacplayer.metadata import AUDIO_EXTS

OUT_DIR = os.path.join(ROOT, "docs")
TRACK_ARG = sys.argv[1] if len(sys.argv) > 1 else None


def find_track() -> str | None:
    """自动探测测试曲目：命令行 → 项目内 Default track → 用户数据目录 → 兜底第一首。"""
    if TRACK_ARG:
        return TRACK_ARG if os.path.isfile(TRACK_ARG) else None
    candidates = [
        os.path.join(ROOT, "Default track"),
        os.path.join(os.path.dirname(DEFAULT_LIBRARY), "Default track"),
        str(DEFAULT_LIBRARY),
    ]
    for d in candidates:
        if not os.path.isdir(str(d)):
            continue
        for root, _dirs, files in os.walk(str(d)):
            for f in sorted(files):
                if os.path.splitext(f)[1].lower() in AUDIO_EXTS:
                    return os.path.join(root, f)
    return None


TRACK_PATH = find_track()
print("截图用曲目:", TRACK_PATH, flush=True)

os.makedirs(OUT_DIR, exist_ok=True)

app = QApplication(sys.argv)
win = MainWindow()
win.show()


def start():
    if TRACK_PATH is None:
        print("找不到测试曲目，退出", flush=True)
        app.quit()
        return
    idx = win.library.find(TRACK_PATH)
    if idx < 0:
        win._scan([TRACK_PATH])
        QTimer.singleShot(3000, start)
        return
    win._play_index(idx)
    win._set_view("lyrics")


def seek_to_lyrics():
    ly = win._lyrics
    if ly and len(ly.lines) > 8:
        win.engine.seek(ly.lines[7].time + 0.3)


def shot(name, widget=None):
    def _():
        pm = (widget or win).grab()
        if widget is None:
            dpr = pm.devicePixelRatio() or 1.0
            s = int(win.SHADOW * dpr)
            pm = pm.copy(s, s, pm.width() - 2 * s, pm.height() - 2 * s)
        p = os.path.join(OUT_DIR, f"{name}.png")
        pm.save(p)
        print("saved", p, pm.size(), flush=True)
    return _


QTimer.singleShot(500, start)
QTimer.singleShot(7000, seek_to_lyrics)
QTimer.singleShot(9000, shot("screenshot_lyrics"))


def desktop():
    win._toggle_desktop_lyrics(True)
    if win._desktop_lyric:
        win._desktop_lyric.set_position(win.engine.position(), win.engine.duration())
        win._desktop_lyric.resize(820, 150)


QTimer.singleShot(9300, desktop)
QTimer.singleShot(10200, lambda: shot("screenshot_desktop", win._desktop_lyric)())
QTimer.singleShot(10600, app.quit)
app.exec()
