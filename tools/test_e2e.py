"""端到端功能回归：播放、切歌、循环、随机、拖放、持久化。"""
import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QTimer, QPoint, Qt, QMimeData, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from flacplayer.library import DEFAULT_LIBRARY
from flacplayer.mainwindow import MainWindow
from flacplayer.metadata import AUDIO_EXTS, scan_folder


def find_music_dir() -> str | None:
    """自动探测一个含音频的目录用于拖放导入（全部相对项目根目录解析）。"""
    candidates = [
        os.path.join(ROOT, "Default track"),
        str(DEFAULT_LIBRARY),
        os.path.join(os.path.dirname(DEFAULT_LIBRARY), "Default track"),
    ]
    for d in candidates:
        if os.path.isdir(str(d)) and scan_folder(str(d)):
            return str(d)
    for d in candidates:
        if os.path.isdir(str(d)):
            return str(d)
    return None


MUSIC_DIR = find_music_dir()
if MUSIC_DIR is None:
    print("找不到可用的音乐目录：请把音频放进 Default track 后再跑本测试。")
    sys.exit(2)
print("拖放导入目录:", MUSIC_DIR)

APPDATA = os.path.join(os.environ["APPDATA"], "FlacPlayer")
shutil.rmtree(APPDATA, ignore_errors=True)

app = QApplication(sys.argv)
win = MainWindow()
win.show()

results = []


def check(name, cond, extra=""):
    results.append((name, bool(cond), extra))
    print(("PASS " if cond else "FAIL ") + name, extra)


def run():
    # 1) 拖放导入
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(MUSIC_DIR)])
    ev = QDropEvent(win.rect().center(), Qt.DropAction.CopyAction, md,
                    Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    win.dropEvent(ev)
    QTimer.singleShot(4000, phase2)


def phase2():
    global N, _MULTI
    N = len(win.library.tracks)
    check("拖放导入曲目数", N >= 1, f"got {N}")
    check("列表同步", len(win.list.tracks()) == N)
    check("状态栏有内容", len(win.status.text()) > 0, win.status.text())
    # 2) 播放第 1 首（大文件首次解码波形需要几秒）
    win._play_index(0)
    QTimer.singleShot(6000, phase3)


def phase3():
    check("正在播放", win.engine.state == "playing", win.engine.state)
    check("播放进度推进", win.engine.position() > 0.5, f"{win.engine.position():.2f}")
    # 封面：有内嵌封面才要求显示（下载来的转码文件常常没有封面）
    trk = win.engine.current_track()
    if trk is not None and trk.cover:
        check("封面已显示", win.cover._pm is not None)
    else:
        check("无封面时回退占位图", win.cover._pm is None, "该文件没有内嵌封面")
    check("标题已更新", bool(win.lbl_title.text()) and win.lbl_title.text() != "未在播放",
          win.lbl_title.text())
    check("波形已加载", win._wave is not None and len(win._wave) > 10,
          f"{None if win._wave is None else len(win._wave)}")
    # 3) 下一首（多首时才验证切歌）
    global _MULTI
    _MULTI = len(win.list.tracks()) > 1
    if _MULTI:
        win._next()
        QTimer.singleShot(1500, phase4)
    else:
        print("   （曲库只有 1 首，跳过切歌验证）", flush=True)
        phase4()


def phase4():
    if _MULTI:
        check("切到第 2 首", win.engine.current_index() == 1, f"idx={win.engine.current_index()}")
    check("切歌后仍在播放", win.engine.state == "playing", win.engine.state)
    # 4) 暂停 / 继续
    win.toggle_play()
    p1 = win.engine.position()
    QTimer.singleShot(600, lambda: phase5(p1))


def phase5(p1):
    check("暂停生效", win.engine.state == "paused", win.engine.state)
    check("暂停时进度冻结", abs(win.engine.position() - p1) < 0.05,
          f"{p1:.2f} vs {win.engine.position():.2f}")
    win.toggle_play()
    QTimer.singleShot(800, phase6)


def phase6():
    check("恢复播放", win.engine.state == "playing", win.engine.state)
    # 5) 循环模式
    start = win.engine.loop
    win._cycle_loop()
    check("循环切换", win.engine.loop != start, f"{start} -> {win.engine.loop}")
    win._cycle_loop()
    win._cycle_loop()
    check("循环回到 off", win.engine.loop == "off", win.engine.loop)
    # 6) 随机
    win._toggle_shuffle()
    check("随机开启", win._shuffle and win.btn_shuffle.is_checked())
    win._toggle_shuffle()
    check("随机关闭", not win._shuffle)
    # 7) 音量
    win.vol.set_value(0.33)
    win._on_volume(0.33)
    check("音量同步引擎", abs(win.engine.volume - 0.33) < 0.01, f"{win.engine.volume}")
    # 8) 静音
    win._toggle_mute()
    check("静音开启", win.engine.muted)
    win._toggle_mute()
    check("静音关闭", not win.engine.muted)
    # 9) seek
    win._on_seek(5.0)
    QTimer.singleShot(900, phase7)


def phase7():
    check("seek 到 5s 左右", 4.6 < win.engine.position() < 6.5, f"{win.engine.position():.2f}")
    # 10) 搜索：用当前曲目标题里的一个词，保证能命中
    probe = win.library.tracks[0].display_title[:2] if win.library.tracks else "x"
    win.search.setText(probe)
    hit = len(win.list.tracks())
    total_after = len(win.library.tracks)
    check("搜索过滤", 1 <= hit <= total_after, f"'{probe}' -> {hit}/{total_after}")
    win.search.clear()
    check("清空搜索", len(win.list.tracks()) == total_after)
    # 11) 持久化
    win.library.save()
    lib_file = os.path.join(APPDATA, "library.json")
    check("曲库已保存", os.path.exists(lib_file), lib_file)
    # 12) 队列视图
    win._set_view("queue")
    check("队列视图", win._view == "queue")
    win._set_view("library")
    # 13) 关闭并验证重启后恢复
    win._quitting = True
    win.close()
    phase8()


def phase8():
    import json
    raw = json.load(open(os.path.join(APPDATA, "library.json"), encoding="utf-8"))
    check(f"保存了 {N} 首", len(raw.get("tracks", [])) == N, str(len(raw.get("tracks", []))))
    check("保存了音量", "volume" in raw.get("settings", {}), str(raw.get("settings", {}).get("volume")))
    print("\n==== 汇总 ====")
    bad = [r for r in results if not r[1]]
    print(f"{len(results) - len(bad)}/{len(results)} 通过")
    for name, ok, extra in bad:
        print("  失败:", name, extra)


QTimer.singleShot(300, run)
QTimer.singleShot(40000, app.quit)
app.exec()

