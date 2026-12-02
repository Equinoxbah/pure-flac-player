"""歌词功能测试：解析、本地来源、在线搜索、视图同步、桌面歌词、保存 .lrc。"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from flacplayer.library import DEFAULT_LIBRARY, data_dir
from flacplayer.lyrics import (Lyrics, parse_lrc, guess_title_artist, embedded_lyrics,
                               local_lrc, LyricsManager)
from flacplayer.mainwindow import MainWindow
from flacplayer.metadata import AUDIO_EXTS, read_track

# 可选：从命令行指定曲目路径；不指定则在项目 Default track 里自动找一首
TRACK_ARG = sys.argv[1] if len(sys.argv) > 1 else None


def find_track(stem: str | None = None) -> str | None:
    """自动探测测试曲目：命令行 → 项目内 Default track → 用户数据目录。"""
    if TRACK_ARG:
        return TRACK_ARG if os.path.isfile(TRACK_ARG) else None
    candidates = [
        os.path.join(ROOT, "Default track"),
        str(DEFAULT_LIBRARY),
        os.path.join(os.path.dirname(DEFAULT_LIBRARY), "Default track"),
    ]
    # 1) 候选目录里直接找同名 FLAC（仅在显式指定 stem 时）
    if stem:
        for d in candidates:
            p = os.path.join(str(d), stem + ".flac")
            if os.path.isfile(p):
                return p
        for d in candidates:
            if not os.path.isdir(str(d)):
                continue
            for root, _dirs, files in os.walk(str(d)):
                for f in files:
                    if os.path.splitext(f)[0] == stem and os.path.splitext(f)[1].lower() in AUDIO_EXTS:
                        return os.path.join(root, f)
    # 2) 兜底：候选目录里第一首能读的音频
    for d in candidates:
        if not os.path.isdir(str(d)):
            continue
        for root, _dirs, files in os.walk(str(d)):
            for f in sorted(files):
                if os.path.splitext(f)[1].lower() in AUDIO_EXTS:
                    return os.path.join(root, f)
    return None


TRACK_PATH = find_track()
if TRACK_PATH is None:
    print("找不到可用的测试曲目：请把任意 FLAC 放进 Default track 后再跑本测试。")
    sys.exit(2)
print("测试曲目:", TRACK_PATH, flush=True)
print("默认曲库:", DEFAULT_LIBRARY, flush=True)

# 确保测试从“没有任何歌词”的干净状态开始
for leftover in (data_dir() / "manual_lyrics.json",
                 os.path.splitext(TRACK_PATH)[0] + ".lrc"):
    try:
        if os.path.exists(leftover):
            os.remove(leftover)
    except OSError:
        pass

res = []


def check(name, cond, extra=""):
    res.append((name, bool(cond), extra))
    print(("PASS " if cond else "FAIL ") + name, extra, flush=True)


# ---------------- 纯解析测试（无 GUI）
print("=== LRC 解析 ===")
lrc = """[ti:测试歌]
[ar:测试歌手]
[offset:500]
[00:01.00]第一句
[00:03.50]第二句
[00:03.50]第二句重复
[01:05.00]第三句
[00:07]没有小数的
"""
ly = parse_lrc(lrc, "manual")
check("行数", len(ly.lines) == 4, str(len(ly.lines)))
check("offset 生效", abs(ly.lines[0].time - 0.5) < 0.01, f"{ly.lines[0].time}")
check("时间解析 1:05", abs(ly.lines[-1].time - 64.5) < 0.01, f"{ly.lines[-1].time}")
check("标题元信息", ly.title == "测试歌", ly.title)
check("index_at 0.0s", ly.index_at(0.0) == -1)
check("index_at 1.0s", ly.index_at(1.0) == 0, str(ly.index_at(1.0)))
check("index_at 4.0s", ly.index_at(4.0) == 1, str(ly.index_at(4.0)))
check("index_at 100s", ly.index_at(100) == 3, str(ly.index_at(100)))

plain = parse_lrc("第一行\n第二行\n第三行\n第四行", "manual", fallback_duration=40)
check("纯文本均分", len(plain.lines) == 4 and abs(plain.lines[1].time - 10.0) < 0.1,
      f"{plain.lines[1].time}")

track = read_track(TRACK_PATH)
t, a = guess_title_artist(track)
# 只有文件名符合「歌名 - 歌手」形式时才断言拆分结果
stem = os.path.splitext(os.path.basename(TRACK_PATH))[0]
if " - " in stem:
    check("从文件名猜歌名", bool(t), t)
    check("从文件名猜歌手", bool(a), a)
else:
    check("无歌手信息时回退为整名", bool(t), t)


# ---------------- GUI
app = QApplication(sys.argv)
win = MainWindow()
win.show()


def run(tries: int = 0):
    # 曲库可能是启动后异步扫描出来的（大文件要几秒），这里轮询等它出现
    idx = win.library.find(track.path)
    if idx < 0:
        if tries == 0:
            win._scan([os.path.dirname(track.path)])
        if tries < 40:
            QTimer.singleShot(500, lambda: run(tries + 1))
        else:
            check("曲库里有这首歌", False, "超时：曲库始终没有这首歌")
            app.quit()
        return
    check("曲库里有这首歌", idx >= 0, str(idx))
    win._play_index(idx)
    QTimer.singleShot(1500, phase2)


def phase2():
    check("正在播放", win.engine.state == "playing", win.engine.state)
    check("无内嵌歌词", embedded_lyrics(win.engine.current_track()) == "")
    check("无本地 lrc", local_lrc(win.engine.current_track()) == "")
    win._set_view("lyrics")
    check("切到歌词页", win._view == "lyrics" and win.lyrics_view.isVisible())
    # 在线搜索受网络影响，实测可能 20s+，这里给足 30s
    QTimer.singleShot(30000, phase3)


def phase3():
    ly = win._lyrics
    check("在线歌词已加载", ly is not None and len(ly.lines) > 10,
          f"lines={0 if ly is None else len(ly.lines)} src={None if ly is None else ly.source}")
    if ly:
        check("歌词来源=线上", ly.source == "online", ly.source)
        check("有时间轴", ly.is_synced)
        print("   前几句:", [l.text for l in ly.lines[:3]], flush=True)
    # 跳到第二句歌词的时间点附近再验证高亮
    if ly and len(ly.lines) > 2:
        win.engine.seek(ly.lines[1].time + 0.5)
    QTimer.singleShot(3000, phase2b)


def phase2b():
    ly = win._lyrics
    win.lyrics_view.set_position(win.engine.position())
    check("歌词当前行有高亮", win.lyrics_view._active >= 0, str(win.lyrics_view._active))
    # 桌面歌词
    win._toggle_desktop_lyrics(True)
    check("桌面歌词已显示", win._desktop_lyric is not None and win._desktop_lyric.isVisible())
    win._desktop_lyric.set_position(win.engine.position(), win.engine.duration())
    check("桌面歌词有当前句", bool(win._desktop_lyric._cur), repr(win._desktop_lyric._cur))
    # 校准
    win._shift_lyrics(0.5)
    check("歌词校准", abs(win.lyrics_view._manual_offset - 0.5) < 0.01,
          str(win.lyrics_view._manual_offset))
    # 手动歌词覆盖
    manual = "[00:00.00]手动第一句\n[00:05.00]手动第二句"
    mly = win.lyrics_mgr.set_manual(win.engine.current_track(), manual)
    check("手动歌词生效", mly.source == "manual" and len(mly.lines) == 2)
    # 保存 lrc
    p = win.lyrics_mgr.save_lrc(win.engine.current_track(), mly)
    check("保存同名 lrc", p is not None and p.exists(), str(p))
    if p and p.exists():
        txt = p.read_text("utf-8")
        check("lrc 内容正确", "手动第一句" in txt)
        p.unlink()
    win._set_view("library")
    check("切回曲库", win._view == "library" and win.list.isVisible())

    def finish():
        if win._desktop_lyric:
            win._desktop_lyric.hide()
        # 清理测试写入的手动歌词，保持环境干净
        try:
            from flacplayer.library import data_dir as _dd
            f = _dd() / "manual_lyrics.json"
            if f.exists():
                f.unlink()
        except OSError:
            pass
        win._quitting = True
        win.close()
        print("\n==== 汇总 ====")
        bad = [r for r in res if not r[1]]
        print(f"{len(res) - len(bad)}/{len(res)} 通过")
        for n, _, e in bad:
            print(" 失败:", n, e)

    QTimer.singleShot(500, finish)


QTimer.singleShot(600, run)
QTimer.singleShot(90000, app.quit)   # 兜底：在线歌词慢时也要跑完
app.exec()
