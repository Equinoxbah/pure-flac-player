"""重启恢复测试 + 异常文件容错。"""
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from flacplayer.mainwindow import MainWindow

app = QApplication(sys.argv)
win = MainWindow()
win.show()


def run():
    print("恢复曲目数:", len(win.library.tracks))
    print("恢复列表:", len(win.list.tracks()))
    print("恢复音量:", round(win.vol.value(), 2), "引擎:", round(win.engine.volume, 2))
    print("恢复上次曲目:", win.lbl_title.text(), "|", win.lbl_artist.text())
    print("上次曲目时长:", win.lbl_dur.text())
    print("循环:", win.engine.loop)
    print("设备:", win.library.settings.get("device"))
    # 坏文件容错
    from flacplayer.metadata import read_track
    bad = r"E:\music\_bad.flac"
    open(bad, "wb").write(b"not a flac at all")
    t = read_track(bad)
    print("坏文件读取不崩溃:", t.display_title, "| 时长", t.duration)
    win._play_index(0)

    def finish():
        print("播放状态:", win.engine.state)
        win._quitting = True
        win.close()

    QTimer.singleShot(1200, finish)
    os.remove(bad)


QTimer.singleShot(800, run)
QTimer.singleShot(4000, app.quit)
app.exec()
