"""验证歌词首句居中（开场前 / 第一句刚到时 / 中途 / 结尾）。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

OUT_DIR = os.path.join(ROOT, "docs")
os.makedirs(OUT_DIR, exist_ok=True)

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication

from flacplayer.lyrics import parse_lrc
from flacplayer.lyricswidget import LyricsView

app = QApplication(sys.argv)
v = LyricsView()
v.resize(640, 620)
v.show()
lrc = "\n".join(f"[00:{i * 5:02d}.00]第 {i + 1} 句歌词" for i in range(12))
ly = parse_lrc(lrc, "manual")
v.set_lyrics(ly)
lh = v._line_height()


def center_of(index):
    """第 index 行在控件里的 y 坐标"""
    return index * lh + lh / 2 - v._scroll


def probe(tag):
    print(f"[{tag}] active={v._active} scroll={v._scroll:.1f} "
          f"首句y={center_of(0):.1f} 控件中心={v.height()/2:.1f}", flush=True)
    return v.grab()


def step1():
    probe("歌词刚载入、尚未开始")
    v.set_lyrics(ly)
    shot1 = v.grab()
    shot1.save(os.path.join(OUT_DIR, "_t_before.png"))
    v.set_position(0.5)
    QTimer.singleShot(500, step2)


def step2():
    shot = probe("0.5s 第一句未到")
    shot.save(os.path.join(OUT_DIR, "_t_before2.png"))
    QTimer.singleShot(200, step3)
    v.set_position(5.5)


def step3():
    shot = probe("5.5s 第二句")
    shot.save(os.path.join(OUT_DIR, "_t_line2.png"))
    v.set_position(30.5)
    QTimer.singleShot(900, step4)


def step4():
    shot = probe("30.5s 第七句")
    shot.save(os.path.join(OUT_DIR, "_t_mid.png"))
    v.set_position(59.0)
    QTimer.singleShot(900, step5)


def step5():
    shot = probe("59s 最后一句")
    shot.save(os.path.join(OUT_DIR, "_t_end.png"))
    ok0 = abs(center_of(v._active_index()) - v.height() / 2) < 2
    print("\n当前行垂直居中：", ok0)
    print("首句在开场时位于中心：", abs(center_of(0) - v.height() / 2) < 2)
    QTimer.singleShot(200, lambda: app.quit())


QTimer.singleShot(400, step1)
app.exec()
