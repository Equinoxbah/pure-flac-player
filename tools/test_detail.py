"""细节交互测试：进度条拖拽、音量滚轮、列表双击、键盘。"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QApplication

from flacplayer.mainwindow import MainWindow

app = QApplication(sys.argv)
win = MainWindow()
win.show()
res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond), extra))
    print(("PASS " if cond else "FAIL ") + name, extra, flush=True)


def send(widget, etype, pos: QPointF, button=Qt.MouseButton.LeftButton,
         buttons=Qt.MouseButton.LeftButton, gpos=None):
    g = gpos or widget.mapToGlobal(pos.toPoint())
    ev = QMouseEvent(etype, pos, QPointF(g), button, buttons, Qt.KeyboardModifier.NoModifier)
    app.sendEvent(widget, ev)


def run():
    check("初始曲库非空", len(win.list.tracks()) > 0, str(len(win.list.tracks())))
    win._play_index(0)
    QTimer.singleShot(1200, phase2)


def phase2():
    check("播放中", win.engine.state == "playing", win.engine.state)
    # 拖动进度条到 50%
    sb = win.seek
    y = sb.height() / 2
    send(sb, QEvent.Type.MouseButtonPress, QPointF(sb.width() * 0.5, y))
    check("进入拖拽", sb._dragging)
    send(sb, QEvent.Type.MouseMove, QPointF(sb.width() * 0.7, y))
    send(sb, QEvent.Type.MouseButtonRelease, QPointF(sb.width() * 0.7, y),
         button=Qt.MouseButton.LeftButton, buttons=Qt.MouseButton.NoButton)
    QTimer.singleShot(900, phase3)


def phase3():
    dur = win.engine.duration()
    pos = win.engine.position()
    check("拖拽跳转到 70%", abs(pos / dur - 0.7) < 0.12, f"{pos:.2f}/{dur:.2f}={pos/dur:.2f}")
    # 音量滚轮
    vb = win.vol
    before = vb.value()
    ev = QWheelEvent(QPointF(10, 10), QPointF(vb.mapToGlobal(QPoint(10, 10))),
                     QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                     Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    app.sendEvent(vb, ev)
    check("滚轮调音量", vb.value() > before, f"{before:.2f} -> {vb.value():.2f}")
    check("引擎音量同步", abs(win.engine.volume - vb.value()) < 0.01)
    # 列表双击播放第 3 行
    tl = win.list
    row_y = tl.offsetHeight_hint if hasattr(tl, "offsetHeight_hint") else 62 * 2 + 30
    gpos = QPointF(tl.mapToGlobal(QPoint(200, int(row_y))))
    ev2 = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(200, row_y), gpos,
                      Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    app.sendEvent(tl, ev2)
    QTimer.singleShot(1000, phase4)


def phase4():
    n = len(win.list.tracks())
    expect = 2 if n > 2 else 0
    check("双击选中行可播放", win.engine.current_index() == expect,
          f"idx={win.engine.current_index()} / 共 {n} 首")
    check("仍在播放", win.engine.state == "playing", win.engine.state)
    # 空格暂停
    win.toggle_play()
    check("空格暂停", win.engine.state == "paused", win.engine.state)
    win.toggle_play()
    check("再空格继续", win.engine.state == "playing", win.engine.state)

    def finish():
        win._quitting = True
        win.close()
        print("\n==== 汇总 ====")
        bad = [r for r in res if not r[1]]
        print(f"{len(res) - len(bad)}/{len(res)} 通过")
        for n, _, e in bad:
            print(" 失败:", n, e)

    QTimer.singleShot(600, finish)


QTimer.singleShot(500, run)
QTimer.singleShot(15000, app.quit)
app.exec()
