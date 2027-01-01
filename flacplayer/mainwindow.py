"""主窗口：布局、事件绑定、快捷键、拖放、迷你模式、系统托盘。"""
from __future__ import annotations

import ctypes
import os
import random
import sys
from ctypes import wintypes
from pathlib import Path

import numpy as np
from PySide6.QtCore import (QEasingCurve, QEvent, QPoint, QPointF, QPropertyAnimation,
                            QRectF, QSize, Qt, QThreadPool, QTimer, Signal)
from PySide6.QtGui import (QAction, QColor, QCursor, QGuiApplication, QIcon,
                           QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QShortcut)
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QMenu, QMessageBox, QPushButton, QSystemTrayIcon,
                               QTextEdit, QVBoxLayout, QWidget)

from . import fileassoc
from . import theme as T
from .audio import AudioEngine, Track
from .library import DEFAULT_LIBRARY, Library, ScanJob, WaveformJob, cache_dir
from .lyrics import Lyrics, LyricsManager, local_lrc, to_lrc
from .lyricswidget import DesktopLyric, LyricsView
from .metadata import AUDIO_EXTS
from .sidebar import NavItem, SearchBox
from .tracklist import TrackList
from .widgets import CoverArt, IconButton, PlayButton, SeekBar, Spectrum, VolumeBar, _fmt_time
from .winint import MediaKeyFilter

APP_NAME = "FLAC播放器"


# ------------------------------------------------------------------ 无边框窗口
class FramelessWindow(QWidget):
    """无边框窗口。

    四周留 SHADOW 像素的透明外扩区：既做出窗口阴影，也让边缘缩放更好点中
    （Windows 在圆角透明区域不会把鼠标事件交给窗口）。
    """
    SHADOW = 12     # 透明外扩（逻辑像素）
    BORDER = 6      # 外框往内的可缩放感应带

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
                            | Qt.WindowType.WindowMinMaxButtonsHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(980 + self.SHADOW * 2, 640 + self.SHADOW * 2)
        self.resize(1200, 760)
        self._radius = 16
        self._maxed = False
        self._native_done = False
        self._resizing = False
        self._resize_edges = Qt.Edges()
        self._resize_origin_global = QPoint()
        self._resize_origin_geo = None
        self._outer = QRectF()

    # ---- 内容区（去掉四周透明外扩）
    def content_rect(self) -> QRectF:
        if self._maxed:
            return QRectF(self.rect())
        s = self.SHADOW
        return QRectF(self.rect()).adjusted(s, s, -s, -s)

    def _fit_outer(self):
        s = 0 if self._maxed else self.SHADOW
        self._outer = QRectF(s + 0.5, s + 0.5,
                             self.width() - 2 * s - 1, self.height() - 2 * s - 1)

    def showEvent(self, e):
        super().showEvent(e)
        if self._native_done:
            return
        self._native_done = True
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
            hwnd = int(self.winId())
            GWL_STYLE, GWL_EXSTYLE = -16, -20
            # 必须带 WS_SYSMENU / WS_CAPTION，否则系统不会处理非客户区的拖动与缩放
            WS_CAPTION = 0x00C00000
            WS_SYSMENU = 0x00080000
            WS_THICKFRAME = 0x00040000
            WS_MINIMIZEBOX = 0x00020000
            WS_MAXIMIZEBOX = 0x00010000
            WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x00000080, 0x00040000
            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            user32.SetWindowLongW(
                hwnd, GWL_STYLE,
                style | WS_CAPTION | WS_SYSMENU | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (ex & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW)
            pref = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
            dark = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        except Exception:
            pass

    def nativeEvent(self, eventType, message):
        # 不做 WM_NCHITTEST 劫持：窗口中透明自绘，交给系统收缩放会与 Qt 的鼠标抓取打架。
        return super().nativeEvent(eventType, message)

    # ---- 纯手动的边距缩放（最可靠：不依赖系统 NC 区、不依赖 startSystemResize）
    def _edge_at(self, pos: QPoint) -> Qt.Edges:
        if self._maxed:
            return Qt.Edges()
        s = self.SHADOW
        w, h = self.width(), self.height()
        x, y = pos.x(), pos.y()
        inner_l, inner_t = s, s
        inner_r, inner_b = w - s, h - s
        b = self.BORDER
        edges = Qt.Edge(0)
        if x <= inner_l + b:
            edges |= Qt.Edge.LeftEdge
        elif x >= inner_r - b:
            edges |= Qt.Edge.RightEdge
        if y <= inner_t + b:
            edges |= Qt.Edge.TopEdge
        elif y >= inner_b - b:
            edges |= Qt.Edge.BottomEdge
        return Qt.Edges(edges)

    @staticmethod
    def _cursor_for(edges: Qt.Edges) -> Qt.CursorShape:
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def hover_edges(self, global_pos: QPoint) -> Qt.Edges:
        if self._maxed:
            return Qt.Edges()
        return self._edge_at(self.mapFromGlobal(global_pos))

    def start_manual_resize(self, edges: Qt.Edges, global_pos: QPoint) -> bool:
        """开始手动缩放；返回是否接管了本次按下。"""
        if self._maxed or not edges:
            return False
        self._resize_edges = Qt.Edges(edges)
        self._resize_origin_global = QPoint(global_pos)
        self._resize_origin_geo = self.geometry()
        self._resizing = True
        self.setCursor(self._cursor_for(edges))
        return True

    def manual_resize_move(self, global_pos: QPoint) -> None:
        if not getattr(self, "_resizing", False):
            return
        e = self._resize_edges
        o = self._resize_origin_global
        g = self._resize_origin_geo
        dx = global_pos.x() - o.x()
        dy = global_pos.y() - o.y()
        min_w, min_h = self.minimumWidth(), self.minimumHeight()
        left, top, right, bottom = g.left(), g.top(), g.right(), g.bottom()
        if e & Qt.Edge.LeftEdge:
            left = min(left + dx, right - min_w)
        if e & Qt.Edge.RightEdge:
            right = max(right + dx, left + min_w)
        if e & Qt.Edge.TopEdge:
            top = min(top + dy, bottom - min_h)
        if e & Qt.Edge.BottomEdge:
            bottom = max(bottom + dy, top + min_h)
        self.setGeometry(left, top, right - left, bottom - top)

    def end_manual_resize(self) -> None:
        if getattr(self, "_resizing", False):
            self._resizing = False
            self.setCursor(Qt.CursorShape.ArrowCursor)

    def mouseMoveEvent(self, e):
        if getattr(self, "_resizing", False):
            self.manual_resize_move(e.globalPosition().toPoint())
            return
        edges = self._edge_at(e.position().toPoint())
        self.setCursor(self._cursor_for(edges) if edges else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            edges = self._edge_at(e.position().toPoint())
            if edges and self.content_rect().contains(e.position()):
                self.start_manual_resize(edges, e.globalPosition().toPoint())
                return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        self.end_manual_resize()
        super().mouseReleaseEvent(e)

    def enterEvent(self, e):
        super().enterEvent(e)
        self.setMouseTracking(True)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._fit_outer()
        r = self._outer
        radius = self._radius if not self._maxed else 0
        path = T.rounded(r, radius)
        if not self._maxed:
            # 柔和外阴影：外扩区本来就是透明的，画几层递减的暗色圆角即可
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(self.SHADOW, 0, -1):
                a = int(3 + 16 * (1 - i / self.SHADOW) ** 1.6)
                p.setBrush(QColor(0, 0, 0, a))
                p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), radius + i, radius + i)
        g = QLinearGradient(r.left(), r.top(), r.right(), r.bottom())
        g.setColorAt(0.0, QColor("#0F141D"))
        g.setColorAt(0.5, QColor("#0A0E15"))
        g.setColorAt(1.0, QColor("#070A0F"))
        p.fillPath(path, g)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def changeEvent(self, e):
        if e.type() == QEvent.Type.WindowStateChange:
            self._maxed = bool(self.windowState() & Qt.WindowState.WindowMaximized)
            lay = self.layout()
            if lay is not None:
                s = 0 if self._maxed else self.SHADOW
                lay.setContentsMargins(s, s, s, s)
            self.update()
        super().changeEvent(e)


# ------------------------------------------------------------------ 顶部栏
class TitleBar(QWidget):
    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setFixedHeight(48)
        self._drag_offset: QPoint | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().x() < self.width() - 150:
            if self.win.isMaximized():
                return
            self._drag_offset = e.globalPosition().toPoint() - self.win.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag_offset is not None:
            self.win.move(e.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, e):
        self._drag_offset = None

    def mouseDoubleClickEvent(self, e):
        self.win.toggle_max()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(22, 0, 26, self.height())
        T.draw_glyph(p, r, T.Icons.MUSIC, 16, QColor(self.win.accent))
        p.setFont(T.ui_font(13, 600))
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(46, 0, 130, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "FLAC")
        p.setFont(T.ui_font(9, 500))
        p.setPen(QColor(T.TEXT_MUTE))
        p.drawText(QRectF(112, 1, 130, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, "音乐播放器")
        eng = self.win.engine
        if eng.out_rate and self.width() > 700:
            txt = f"{eng.out_rate / 1000:g} kHz"
            if eng.resampled:
                txt += " · 重采样"
            p.setFont(T.num_font(10))
            p.setPen(QColor(T.TEXT_MUTE))
            p.drawText(QRectF(self.width() - 330, 0, 200, self.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, txt)


class WindowButton(QWidget):
    def __init__(self, glyph: str, kind: str, parent=None):
        super().__init__(parent)
        self._glyph = glyph
        self._kind = kind
        self._hover = False
        self._pressed = False
        self.setFixedSize(46, 48)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        self._pressed = True
        self.update()

    def mouseReleaseEvent(self, e):
        self._pressed = False
        self.update()
        if not self.rect().contains(e.position().toPoint()):
            return
        w = self.window()
        if self._kind == "min":
            w.showMinimized()
        elif self._kind == "max":
            w.toggle_max()
        elif self._kind == "close":
            w.close()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._hover:
            col = QColor("#E81123") if self._kind == "close" else QColor(255, 255, 255, 22)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRect(self.rect())
        fg = QColor("#FFFFFF") if (self._hover and self._kind == "close") else QColor(T.TEXT_DIM)
        T.draw_glyph(p, QRectF(self.rect()), self._glyph, 12, fg)


# ------------------------------------------------------------------ 主窗口
class MainWindow(FramelessWindow):
    def __init__(self):
        super().__init__()
        self.library = Library()
        self.engine = AudioEngine()
        self.accent = QColor(T.ACCENT_FALLBACK)
        self.accent2 = QColor("#7CC4FF")

        self._filter = ""
        self._view = "library"
        self._playing_tracks: list[Track] = []
        self._seeking = False
        self._cover_cache: dict[str, QPixmap | None] = {}
        self._wave: np.ndarray | None = None
        self._wave_path = ""
        self._scan_job: ScanJob | None = None
        self._mini = False
        self._shuffle = False
        self._shuffle_history: list[int] = []
        self._media: MediaKeyFilter | None = None
        self._tray: QSystemTrayIcon | None = None
        self._quitting = False
        self._mini_restore_geo = None
        self.lyrics_mgr = LyricsManager(self)
        self._lyrics: Lyrics | None = None
        self._lyrics_path = ""
        self._desktop_lyric: DesktopLyric | None = None
        self._lyric_offset = 0.0

        self._tick = QTimer(self)
        self._tick.setInterval(50)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()

        self._ev = QTimer(self)
        self._ev.setInterval(40)
        self._ev.timeout.connect(self._drain_events)
        self._ev.start()

        eng = self.engine
        eng.set_volume(float(self.library.settings.get("volume", 0.8)))
        loop = self.library.settings.get("loop", "off")
        eng.set_loop(loop if loop in ("off", "one", "all") else "off")
        dev = self.library.settings.get("device")
        if isinstance(dev, int):
            eng.set_device(dev)

        self._build_ui()
        self._wire()
        self._setup_tray()
        self._setup_media_keys()
        self._install_shortcuts()
        self._restore_state()
        # 边缘缩放：应用级过滤器，保证子控件上方也能拖
        QApplication.instance().installEventFilter(self)

    def eventFilter(self, obj, ev):
        et = ev.type()
        if et in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress,
                  QEvent.Type.MouseButtonRelease, QEvent.Type.HoverMove):
            if not isinstance(obj, QWidget) or obj.window() is not self:
                return super().eventFilter(obj, ev)
            if getattr(self, "_resizing", False):
                if et in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                    self.manual_resize_move(ev.globalPosition().toPoint())
                    return True
                if et == QEvent.Type.MouseButtonRelease:
                    self.end_manual_resize()
                    return True
                return True
            if et == QEvent.Type.MouseButtonPress:
                if self._maxed or ev.button() != Qt.MouseButton.LeftButton:
                    return super().eventFilter(obj, ev)
                pos = ev.globalPosition().toPoint()
                # 允许 2 个逻辑像素的容差，边缘更好点中
                edges = self._edge_at(self.mapFromGlobal(pos))
                if edges:
                    return self.start_manual_resize(edges, pos)
            elif et in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
                if self._maxed:
                    return super().eventFilter(obj, ev)
                pos = ev.globalPosition().toPoint()
                edges = self._edge_at(self.mapFromGlobal(pos))
                if edges:
                    obj.setCursor(self._cursor_for(edges))
                elif obj.cursor().shape() != Qt.CursorShape.ArrowCursor and \
                        obj.cursor().shape() in (
                            Qt.CursorShape.SizeHorCursor, Qt.CursorShape.SizeVerCursor,
                            Qt.CursorShape.SizeFDiagCursor, Qt.CursorShape.SizeBDiagCursor):
                    obj.unsetCursor()
        return super().eventFilter(obj, ev)

    # ================================================================ UI
    def _build_ui(self):
        root = QVBoxLayout(self)
        s = 0 if self._maxed else self.SHADOW
        root.setContentsMargins(s, s, s, s)
        root.setSpacing(0)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(0)
        self.titlebar = TitleBar(self)
        title_row.addWidget(self.titlebar, 1)
        self.btn_min = WindowButton(T.Icons.MIN, "min", self)
        self.btn_max = WindowButton(T.Icons.MAX, "max", self)
        self.btn_close = WindowButton(T.Icons.CLOSE, "close", self)
        title_row.addWidget(self.btn_min)
        title_row.addWidget(self.btn_max)
        title_row.addWidget(self.btn_close)
        root.addLayout(title_row)

        body = QHBoxLayout()
        body.setContentsMargins(20, 2, 20, 12)
        body.setSpacing(24)
        root.addLayout(body, 1)

        # ---------------- 左：正在播放
        left = QVBoxLayout()
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(0)
        body.addLayout(left, 0)
        left.addStretch(1)

        self.cover = CoverArt(344, self)
        left.addWidget(self.cover, 0, Qt.AlignmentFlag.AlignHCenter)
        left.addSpacing(20)

        self.lbl_title = QLabel("未在播放", self)
        self.lbl_title.setFont(T.ui_font(20, 600))
        self.lbl_title.setStyleSheet("color:#EDF3FB;")
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.lbl_title.setFixedSize(344, 30)
        left.addWidget(self.lbl_title, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_artist = QLabel("把 FLAC 拖进来开始", self)
        self.lbl_artist.setFont(T.ui_font(12))
        self.lbl_artist.setStyleSheet("color:#8D9BB2;")
        self.lbl_artist.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.lbl_artist.setFixedSize(344, 20)
        left.addWidget(self.lbl_artist, 0, Qt.AlignmentFlag.AlignHCenter)

        self.lbl_meta = QLabel("", self)
        self.lbl_meta.setFont(T.num_font(10))
        self.lbl_meta.setStyleSheet("color:#5E6B82;")
        self.lbl_meta.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.lbl_meta.setFixedSize(344, 18)
        left.addWidget(self.lbl_meta, 0, Qt.AlignmentFlag.AlignHCenter)

        left.addSpacing(14)
        self.spectrum = Spectrum(self)
        self.spectrum.setFixedWidth(344)
        left.addWidget(self.spectrum, 0, Qt.AlignmentFlag.AlignHCenter)
        left.addStretch(1)

        ctrl = QHBoxLayout()
        ctrl.setContentsMargins(38, 0, 38, 0)
        ctrl.setSpacing(2)
        self.btn_shuffle = IconButton(T.Icons.SHUFFLE, 36, 15, "随机播放 (S)", self, checkable=True)
        self.btn_prev = IconButton(T.Icons.PREV, 40, 18, "上一首 (Ctrl+←)", self)
        self.btn_play = PlayButton(self)
        self.btn_next = IconButton(T.Icons.NEXT, 40, 18, "下一首 (Ctrl+→)", self)
        self.btn_loop = IconButton(T.Icons.REPEAT, 36, 15, "循环模式 (R)", self)
        ctrl.addWidget(self.btn_shuffle)
        ctrl.addStretch(1)
        ctrl.addWidget(self.btn_prev)
        ctrl.addWidget(self.btn_play)
        ctrl.addWidget(self.btn_next)
        ctrl.addStretch(1)
        ctrl.addWidget(self.btn_loop)
        left.addLayout(ctrl)

        left.addSpacing(14)
        prog = QHBoxLayout()
        prog.setContentsMargins(8, 0, 8, 0)
        prog.setSpacing(9)
        self.lbl_pos = QLabel("0:00", self)
        self.lbl_pos.setFont(T.num_font(10))
        self.lbl_pos.setStyleSheet("color:#7C8AA1;")
        self.lbl_pos.setFixedWidth(40)
        self.lbl_pos.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.seek = SeekBar(self)
        self.lbl_dur = QLabel("0:00", self)
        self.lbl_dur.setFont(T.num_font(10))
        self.lbl_dur.setStyleSheet("color:#7C8AA1;")
        self.lbl_dur.setFixedWidth(40)
        prog.addWidget(self.lbl_pos)
        prog.addWidget(self.seek, 1)
        prog.addWidget(self.lbl_dur)
        left.addLayout(prog)

        left.addSpacing(4)
        vol = QHBoxLayout()
        vol.setContentsMargins(30, 0, 30, 0)
        vol.setSpacing(2)
        self.btn_mute = IconButton(T.Icons.VOLUME, 30, 15, "静音 (M)", self)
        self.vol = VolumeBar(self)
        vol.addWidget(self.btn_mute)
        vol.addWidget(self.vol)
        vol.addStretch(1)
        self.btn_mini = IconButton(T.Icons.EXPAND, 30, 14, "迷你模式 (F11)", self)
        vol.addWidget(self.btn_mini)
        left.addLayout(vol)

        # ---------------- 右：列表
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        body.addLayout(right, 1)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 12)
        head.setSpacing(6)
        self.nav_lib = NavItem("library", T.Icons.LIST, "曲库", self)
        self.nav_queue = NavItem("queue", T.Icons.MUSIC, "队列", self)
        self.nav_lyrics = NavItem("lyrics", T.Icons.LYRICS, "歌词", self)
        head.addWidget(self.nav_lib)
        head.addWidget(self.nav_queue)
        head.addWidget(self.nav_lyrics)
        head.addStretch(1)
        self.search = SearchBox(self)
        self.search.setFixedWidth(238)
        head.addWidget(self.search)
        self.btn_add = IconButton(T.Icons.ADD, 34, 15, "添加文件夹 (Ctrl+O)", self)
        self.btn_more = IconButton(T.Icons.MORE, 34, 15, "更多", self)
        head.addWidget(self.btn_add)
        head.addWidget(self.btn_more)
        right.addLayout(head)

        # 歌词页工具条（仅歌词视图显示）
        self.lyric_bar = QWidget(self)
        lb = QHBoxLayout(self.lyric_bar)
        lb.setContentsMargins(0, 0, 0, 8)
        lb.setSpacing(6)
        self.lbl_lyric_info = QLabel("", self.lyric_bar)
        self.lbl_lyric_info.setFont(T.num_font(10))
        self.lbl_lyric_info.setStyleSheet("color:#5E6B82;")
        lb.addWidget(self.lbl_lyric_info)
        lb.addStretch(1)
        self.btn_ly_online = IconButton(T.Icons.SEARCH, 32, 14, "重新在线搜索歌词", self.lyric_bar)
        self.btn_ly_import = IconButton(T.Icons.FOLDER, 32, 14, "从 .lrc 文件导入", self.lyric_bar)
        self.btn_ly_paste = IconButton(T.Icons.EDIT, 32, 14, "粘贴 / 编辑歌词", self.lyric_bar)
        self.btn_ly_save = IconButton(T.Icons.SAVE, 32, 14, "保存为同名 .lrc", self.lyric_bar)
        self.btn_ly_desktop = IconButton(T.Icons.DESKTOP, 32, 14, "桌面歌词 (F10)", self.lyric_bar, checkable=True)
        self.btn_ly_sync = IconButton(T.Icons.SYNC, 32, 14, "歌词校准：滚轮或用 ←/→ 微调", self.lyric_bar)
        for b in (self.btn_ly_online, self.btn_ly_import, self.btn_ly_paste,
                  self.btn_ly_save, self.btn_ly_sync, self.btn_ly_desktop):
            lb.addWidget(b)
        right.addWidget(self.lyric_bar)
        self.lyric_bar.hide()

        # 内容区：列表 / 歌词 二选一
        self.stack = QWidget(self)
        stack_lay = QVBoxLayout(self.stack)
        stack_lay.setContentsMargins(0, 0, 0, 0)
        stack_lay.setSpacing(0)
        self.list = TrackList(self)
        self.lyrics_view = LyricsView(self)
        stack_lay.addWidget(self.list)
        stack_lay.addWidget(self.lyrics_view)
        self.lyrics_view.hide()
        right.addWidget(self.stack, 1)

        self.status = QLabel("", self)
        self.status.setFont(T.num_font(10))
        self.status.setStyleSheet("color:#5E6B82; padding: 9px 2px 0 2px;")
        right.addWidget(self.status)

        self._update_loop_button()
        self._apply_accent(QColor(T.ACCENT_FALLBACK), QColor("#7CC4FF"))
        self._set_view("library")

    # ================================================================ 信号
    def _wire(self):
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_prev.clicked.connect(self._prev)
        self.btn_next.clicked.connect(self._next)
        self.btn_loop.clicked.connect(self._cycle_loop)
        self.btn_shuffle.clicked.connect(self._toggle_shuffle)
        self.btn_mute.clicked.connect(self._toggle_mute)
        self.btn_mini.clicked.connect(self._toggle_mini)
        self.btn_add.clicked.connect(self._pick_folder)
        self.btn_more.clicked.connect(self._show_menu)
        self.seek.seekRequested.connect(self._on_seek)
        self.seek.scrubbing.connect(self._on_scrub)
        self.vol.valueChanged.connect(self._on_volume)
        self.search.textChanged.connect(self._on_search)
        self.nav_lib.clicked.connect(lambda: self._set_view("library"))
        self.nav_queue.clicked.connect(lambda: self._set_view("queue"))
        self.nav_lyrics.clicked.connect(lambda: self._set_view("lyrics"))
        self.list.activated.connect(self._play_index)
        self.list.contextRequested.connect(self._show_track_menu)
        # 歌词
        self.lyrics_view.seekRequested.connect(self._on_seek)
        self.lyrics_view.requestImport.connect(self._import_lrc)
        self.lyrics_view.requestOnline.connect(self._search_lyrics)
        self.btn_ly_online.clicked.connect(self._search_lyrics)
        self.btn_ly_import.clicked.connect(self._import_lrc)
        self.btn_ly_paste.clicked.connect(self._edit_lyrics)
        self.btn_ly_save.clicked.connect(self._save_lyrics)
        self.btn_ly_desktop.clicked.connect(self._toggle_desktop_lyrics)
        self.btn_ly_sync.clicked.connect(lambda: self._shift_lyrics(0.5))
        self.lyrics_mgr.loaded.connect(self._on_lyrics_loaded)
        self.lyrics_mgr.searching.connect(self._on_lyrics_searching)

    # ================================================================ 引擎事件
    def _drain_events(self):
        q = self.engine.events()
        for _ in range(20):
            try:
                kind, payload = q.get_nowait()
            except Exception:
                break
            if kind == "track":
                self._on_track_changed(int(payload))
            elif kind == "ended":
                self._on_ended()
            elif kind == "error":
                self.status.setText(str(payload))

    def _on_track_changed(self, index: int):
        tracks = self._playing_tracks
        if 0 <= index < len(tracks):
            track = tracks[index]
            self._show_track(track)
            self._sync_list_playing(index)
            self._load_waveform(track)
            self._load_lyrics_for(track)
            self.library.settings["last_path"] = track.path

    def _on_ended(self):
        self.btn_play.set_playing(False)
        self.cover.set_playing(False)
        self.list.set_playing(-1, False)
        self.seek.set_position(0, self.engine.duration())
        self.lbl_pos.setText("0:00")
        self.spectrum.decay()
        self.spectrum.decay()

    # ================================================================ 播放控制
    def toggle_play(self):
        if not self.engine.playlist():
            idx = self.list.current_index()
            self._play_index(idx if idx >= 0 else 0)
            # 首次播放上次的曲目时，回到上次的进度
            resume = float(getattr(self, "_resume_pos", 0) or 0)
            if resume > 1.0 and self.engine.state == "playing":
                self.engine.seek(resume)
            self._resume_pos = 0.0
            return
        if self.engine.state == "stopped":
            self._play_index(max(self.engine.current_index(), 0))
            return
        self.engine.toggle()
        playing = self.engine.state == "playing"
        self.btn_play.set_playing(playing)
        self.cover.set_playing(playing)
        self.list.set_playing(self.engine.current_index(), playing)

    def _play_index(self, index: int):
        tracks = self.list.tracks()
        if not (0 <= index < len(tracks)):
            return
        track = tracks[index]
        if track.extra.get("valid") is False or track.duration <= 0:
            self.status.setText(f"无法播放：{track.display_title}（文件损坏或不是有效的音频）")
            return
        self._playing_tracks = list(tracks)
        self.engine.load(self._playing_tracks, index, autoplay=True)
        self.btn_play.set_playing(True)
        self.cover.set_playing(True)
        self.list.set_playing(index, True)
        self.list.set_current(index)

    def _next(self):
        if self._shuffle and len(self._playing_tracks) > 1:
            self._shuffle_history.append(self.engine.current_index())
            nxt = random.randrange(len(self._playing_tracks))
            tries = 0
            while nxt == self.engine.current_index() and tries < 12:
                nxt = random.randrange(len(self._playing_tracks))
                tries += 1
            self.engine.play_index(nxt)
            return
        self.engine.next(auto=False)

    def _prev(self):
        if self._shuffle and self._shuffle_history:
            self.engine.play_index(self._shuffle_history.pop())
            return
        self.engine.prev()

    def _on_seek(self, seconds: float):
        self.engine.seek(seconds)
        self._load_waveform(self.engine.current_track())

    def _on_scrub(self, active: bool):
        self._seeking = active

    def _on_volume(self, v: float):
        self.engine.set_volume(v)
        self.library.settings["volume"] = round(v, 3)
        if not self.engine.muted:
            self.btn_mute.set_glyph(T.Icons.VOLUME if v > 0.02 else T.Icons.MUTE)

    def _toggle_mute(self):
        muted = self.engine.toggle_mute()
        self.btn_mute.set_glyph(T.Icons.MUTE if muted else T.Icons.VOLUME)
        self.vol.set_muted(muted)

    def _cycle_loop(self):
        order = ["off", "all", "one"]
        cur = self.engine.loop
        nxt = order[(order.index(cur) + 1) % 3] if cur in order else "off"
        self.engine.set_loop(nxt)
        self.library.settings["loop"] = nxt
        self._update_loop_button()

    def _update_loop_button(self):
        mode = self.engine.loop
        self.btn_loop.set_glyph(T.Icons.REPEAT_ONE if mode == "one" else T.Icons.REPEAT)
        self.btn_loop.set_checked(mode != "off")
        self.btn_loop.setToolTip({"off": "循环：关 (R)", "all": "循环：列表 (R)", "one": "循环：单曲 (R)"}[mode])

    def _toggle_shuffle(self):
        self._shuffle = not self._shuffle
        self.btn_shuffle.set_checked(self._shuffle)
        self.btn_shuffle.setToolTip("随机播放：开 (S)" if self._shuffle else "随机播放：关 (S)")
        if not self._shuffle:
            self._shuffle_history.clear()

    # ================================================================ 刷新
    def _on_tick(self):
        snap = self.engine.snapshot()
        if not self._seeking:
            if self.engine.playlist():
                pos, dur = snap["position"], snap["duration"]
            else:
                # 还没开始播：显示当前选中曲目的时长
                pos, dur = 0.0, self._idle_duration()
            self.seek.set_position(pos, dur)
            self.lbl_pos.setText(_fmt_time(pos))
            self.lbl_dur.setText(_fmt_time(dur))
        if snap["state"] == "playing":
            self.spectrum.push(snap["spectrum"])
        else:
            self.spectrum.decay()
        # 歌词同步
        if self._lyrics is not None or (self._view == "lyrics"):
            self.lyrics_view.set_position(snap["position"])
        if self._desktop_lyric is not None and self._desktop_lyric.isVisible():
            self._desktop_lyric.set_position(snap["position"], snap["duration"])
        playing = snap["state"] == "playing"
        if playing != self.btn_play._playing:
            self.btn_play.set_playing(playing)
            self.cover.set_playing(playing)
            self.list.set_playing(self.engine.current_index(), playing)
        if self._tray is not None:
            self._update_tray_tooltip()

    def _idle_duration(self) -> float:
        idx = self.list.current_index()
        tracks = self.list.tracks()
        if 0 <= idx < len(tracks):
            return tracks[idx].duration
        return 0.0

    def _apply_accent(self, a: QColor, b: QColor):
        self.accent = QColor(a)
        self.accent2 = QColor(b)
        self.cover.set_accent(a, b)
        self.seek.set_accent(a, b)
        self.spectrum.set_accent(a, b)
        self.list.set_accent(a, b)
        self.vol.set_accent(a)
        self.nav_lib.set_accent(a)
        self.nav_queue.set_accent(a)
        self.btn_play.set_accent(a, b)
        for btn in (self.btn_prev, self.btn_next, self.btn_loop, self.btn_shuffle,
                    self.btn_add, self.btn_more, self.btn_mute, self.btn_mini,
                    self.btn_ly_online, self.btn_ly_import, self.btn_ly_paste,
                    self.btn_ly_save, self.btn_ly_sync, self.btn_ly_desktop):
            btn.set_accent(a)
        self.lyrics_view.set_accent(a, b)
        self.titlebar.update()
        if self._desktop_lyric is not None:
            self._desktop_lyric.set_accent(b)

    def _cover_pixmap(self, path: str | None) -> QPixmap | None:
        if not path:
            return None
        if path in self._cover_cache:
            return self._cover_cache[path]
        pm = QPixmap(path)
        if pm.isNull():
            self._cover_cache[path] = None
            return None
        self._cover_cache[path] = pm
        return pm

    def _show_track(self, track: Track):
        pm = self._cover_pixmap(track.cover)
        self.cover.set_cover(pm)
        self.cover.set_placeholder(track.display_title, track.display_artist)
        self._set_elided(self.lbl_title, track.display_title)
        self._set_elided(self.lbl_artist, track.display_artist)
        meta = [track.quality_text]
        if track.bitrate:
            meta.append(f"{track.bitrate} kbps")
        if track.year:
            meta.append(track.year)
        self.lbl_meta.setText("  ·  ".join(meta))
        a, b = T.accent_pair(T.dominant_color(pm))
        self._apply_accent(a, b)
        self.setWindowTitle(f"{track.display_title} · {track.display_artist} — {APP_NAME}")

    @staticmethod
    def _set_elided(label: QLabel, text: str):
        fm = label.fontMetrics()
        label.setText(fm.elidedText(text, Qt.TextElideMode.ElideRight, label.width() - 6))

    def _load_waveform(self, track: Track | None):
        if track is None:
            return
        if track.path == self._wave_path:
            return
        self._wave_path = track.path
        self._wave = None
        self.seek.set_wave(None)
        job = WaveformJob(track.path)
        job.signals.ready.connect(self._on_wave_ready)
        QThreadPool.globalInstance().start(job)

    def _on_wave_ready(self, path: str, peaks):
        if path == self._wave_path:
            self._wave = np.asarray(peaks, dtype=np.float32)
            self.seek.set_wave(self._wave)

    # ================================================================ 列表
    def _visible_tracks(self) -> list[Track]:
        q = self._filter.strip().lower()
        if not q:
            return list(self.library.tracks)
        out = []
        for t in self.library.tracks:
            hay = f"{t.display_title} {t.display_artist} {t.album} {t.genre} {t.year}".lower()
            if q in hay:
                out.append(t)
        return out

    def _refresh_list(self):
        tracks = self._visible_tracks()
        self.list.set_tracks(tracks)
        dur = sum(t.duration for t in tracks)
        n_all = len(self.library.tracks)
        if self._filter:
            self.status.setText(f"搜索到 {len(tracks)} 首  ·  曲库共 {n_all} 首  ·  {_fmt_long(dur)}")
        else:
            self.status.setText(f"{n_all} 首  ·  {_fmt_long(dur)}  ·  无损优先")
        cur = self.engine.current_track()
        if cur is not None:
            for i, t in enumerate(tracks):
                if t.path == cur.path:
                    self.list.set_playing(i, self.engine.state == "playing")
                    self.list.set_current(i)
                    break

    def _sync_list_playing(self, index: int):
        tracks = self.list.tracks()
        cur = self.engine.current_track()
        if cur is None:
            return
        for i, t in enumerate(tracks):
            if t.path == cur.path:
                self.list.set_playing(i, self.engine.state == "playing")
                self.list.set_current(i)
                self.list.ensure_visible(i)
                return

    def _apply_view_visibility(self):
        """统一决定「曲库列表 / 歌词页 / 歌词工具条」谁可见。

        列表和歌词页在同一个布局里，必须严格二选一，否则会各占一半互相打架。
        迷你模式下整个右侧内容区都收起来，只留左栏的标题与控制。
        """
        if self._mini:
            self.stack.hide()
            self.lyric_bar.hide()
            return
        self.stack.show()
        is_lyrics = self._view == "lyrics"
        self.lyric_bar.setVisible(is_lyrics)
        self.lyrics_view.setVisible(is_lyrics)
        self.list.setVisible(not is_lyrics)

    def _set_view(self, view: str):
        self._view = view
        self.nav_lib.set_active(view == "library")
        self.nav_queue.set_active(view == "queue")
        self.nav_lyrics.set_active(view == "lyrics")
        self._apply_view_visibility()
        if view == "lyrics":
            track = self.engine.current_track() or (
                self.list.tracks()[self.list.current_index()]
                if self.list.tracks() and self.list.current_index() >= 0 else None)
            self._load_lyrics_for(track)
            self.lyrics_view.set_position(self.engine.position())
        self._refresh_list()

    # ================================================================ 歌词
    def _load_lyrics_for(self, track: Track | None):
        if track is None:
            self._lyrics = None
            self._lyrics_path = ""
            self.lyrics_view.set_lyrics(None)
            self.lbl_lyric_info.setText("")
            if self._desktop_lyric:
                self._desktop_lyric.set_lyrics(None)
            return
        if track.path == self._lyrics_path and self._lyrics is not None:
            return
        self._lyrics_path = track.path
        self._lyrics = None
        self._lyric_offset = 0.0
        self.lyrics_view._manual_offset = 0.0
        ly = self.lyrics_mgr.lookup(track)
        if ly is not None:
            self._apply_lyrics(ly)
            return
        self.lyrics_view.set_lyrics(None, searching=True)
        self.lbl_lyric_info.setText("正在查找歌词…")
        self.lyrics_view.set_searching(True, "正在搜索歌词…")
        self.lyrics_mgr.load(track, allow_online=self._online_enabled())

    def _online_enabled(self) -> bool:
        return bool(self.library.settings.get("lyrics_online", True))

    def _apply_lyrics(self, ly: Lyrics):
        self._lyrics = ly
        self.lyrics_view.set_lyrics(ly)
        src = {"embedded": "内嵌", "lrc": "本地 .lrc", "online": "在线", "manual": "手动"}.get(
            ly.source, ly.source)
        if getattr(ly, "provider", ""):
            src += f" · {ly.provider}"
        n = len(ly.lines)
        sync = "逐行时间轴" if ly.is_synced else "纯文本"
        self.lbl_lyric_info.setText(f"{src} · {n} 行 · {sync}")
        if self._desktop_lyric is not None:
            self._desktop_lyric.set_lyrics(ly)
            self._desktop_lyric.set_accent(self.accent2)

    def _on_lyrics_loaded(self, path: str, ly: Lyrics):
        if path != self._lyrics_path:
            return
        if ly and ly.lines:
            self._apply_lyrics(ly)
        elif getattr(ly, "source", "") == "neterror":
            # LRCLIB 挂了或网络不通：和「确实没有这首歌」区分开，别让人以为软件坏了
            self._lyrics = None
            self.lyrics_view.set_lyrics(None)
            self.lyrics_view.set_empty_hint(
                "歌词服务暂时不可用（网络不通或 LRCLIB 故障）\n"
                "稍后点右上角「重新在线搜索」重试，\n也可以导入 .lrc 或手动粘贴")
            self.lbl_lyric_info.setText("在线歌词服务不可用")
            if self._desktop_lyric is not None:
                self._desktop_lyric.set_lyrics(None)
        else:
            self._lyrics = None
            self.lyrics_view.set_lyrics(None)
            self.lyrics_view.set_empty_hint(
                "未收录该歌曲的歌词\n可以点右上角「导入 .lrc」或「编辑」粘贴歌词")
            self.lbl_lyric_info.setText("未收录歌词")
            if self._desktop_lyric is not None:
                self._desktop_lyric.set_lyrics(None)

    def _on_lyrics_searching(self, path: str):
        if path == self._lyrics_path:
            self.lyrics_view.set_searching(True, "正在搜索歌词…")
            self.lbl_lyric_info.setText("正在搜索歌词…")

    def _search_lyrics(self):
        track = self.engine.current_track() or (
            self.list.tracks()[self.list.current_index()]
            if self.list.tracks() and self.list.current_index() >= 0 else None)
        if track is None:
            self.status.setText("还没有选择歌曲")
            return
        self._lyrics_path = track.path
        self._lyrics = None
        self.lyrics_mgr.clear_cache(track)
        self.lyrics_view.set_lyrics(None, searching=True)
        self.lyrics_view.set_searching(True, "正在搜索歌词…")
        self.lbl_lyric_info.setText("正在搜索歌词…")
        self.library.settings["lyrics_online"] = True
        self.lyrics_mgr.load(track, allow_online=True)

    def _import_lrc(self):
        track = self.engine.current_track() or (
            self.list.tracks()[self.list.current_index()]
            if self.list.tracks() and self.list.current_index() >= 0 else None)
        if track is None:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择歌词文件", str(Path(track.path).parent), "歌词文件 (*.lrc *.txt);;所有文件 (*.*)")
        if not path:
            return
        text = ""
        for enc in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
            try:
                text = Path(path).read_text(enc)
                break
            except (UnicodeDecodeError, OSError):
                continue
        if not text.strip():
            self.status.setText("歌词文件为空或无法读取")
            return
        ly = self.lyrics_mgr.set_manual(track, text)
        self._lyrics_path = track.path
        if ly.lines:
            self._apply_lyrics(ly)
            self.status.setText(f"已载入歌词：{Path(path).name}")
        else:
            self.status.setText("歌词格式无法识别")

    def _edit_lyrics(self):
        track = self.engine.current_track() or (
            self.list.tracks()[self.list.current_index()]
            if self.list.tracks() and self.list.current_index() >= 0 else None)
        if track is None:
            return
        cur = self._lyrics.raw if self._lyrics else ""
        text = LyricEditor.get_text(self, "编辑歌词", cur)
        if text is None:
            return
        if not text.strip():
            self.status.setText("歌词为空，未保存")
            return
        ly = self.lyrics_mgr.set_manual(track, text)
        self._lyrics_path = track.path
        if ly.lines:
            self._apply_lyrics(ly)
            self.status.setText("歌词已更新")
        else:
            self.status.setText("歌词格式无法识别")

    def _save_lyrics(self):
        track = self.engine.current_track()
        if track is None or self._lyrics is None:
            self.status.setText("当前没有可保存的歌词")
            return
        p = self.lyrics_mgr.save_lrc(track, self._lyrics)
        if p is not None:
            self.status.setText(f"已保存到 {p.name}")
        else:
            self.status.setText("保存失败（可能没有写入权限）")

    def _shift_lyrics(self, delta: float):
        self.lyrics_view.nudge(delta)
        self._lyric_offset += delta
        self.lbl_lyric_info.setText(
            f"歌词校准 {self._lyric_offset:+.1f}s（滚轮或 Ctrl+[ / Ctrl+]）")

    def _toggle_desktop_lyrics(self, on: bool | None = None):
        if on is None:
            on = self._desktop_lyric is None or not self._desktop_lyric.isVisible()
        if on:
            if self._desktop_lyric is None:
                self._desktop_lyric = DesktopLyric()
                geo = QGuiApplication.primaryScreen().availableGeometry()
                self._desktop_lyric.move(geo.center().x() - 380, geo.bottom() - 220)
            self._desktop_lyric.set_lyrics(self._lyrics)
            self._desktop_lyric.set_accent(self.accent2)
            self._desktop_lyric.show()
            self._desktop_lyric.raise_()
            self.btn_ly_desktop.set_checked(True)
            self.status.setText("桌面歌词已开启：拖动移动，滚轮缩放字号")
        else:
            if self._desktop_lyric is not None:
                self._desktop_lyric.hide()
            self.btn_ly_desktop.set_checked(False)
        self.library.settings["desktop_lyric"] = bool(on)

    def _on_search(self, text: str):
        self._filter = text
        self._refresh_list()

    # ================================================================ 导入
    def _pick_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择音乐文件夹", str(Path.home()))
        if path:
            self._scan([path])

    def _pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "打开音乐文件", str(Path.home()),
            "无损音频 (*.flac *.wav *.aiff *.ape *.wv);;所有音频 (*.flac *.mp3 *.m4a *.aac *.ogg *.opus *.wav *.aiff *.ape *.wv);;所有文件 (*.*)")
        if files:
            self._scan(files)

    def _scan(self, paths: list[str], autoplay: bool = False, play_path: str | None = None):
        """扫描导入。autoplay=True 时扫完直接播放 play_path（默认第一个文件）。"""
        if self._scan_job is not None:
            self._scan_job.cancel()
        job = ScanJob(paths)
        self._scan_job = job
        self._pending_play = (autoplay, play_path)
        job.signals.progress.connect(self._on_scan_progress)
        job.signals.finished.connect(self._on_scan_done)
        job.signals.failed.connect(lambda m: self.status.setText(f"扫描失败：{m}"))
        QThreadPool.globalInstance().start(job)
        self.status.setText("正在扫描…")

    def _on_scan_progress(self, done: int, total: int, name: str):
        self.status.setText(f"扫描中 {done}/{total} · {name}")

    def _on_scan_done(self, tracks: list):
        added = self.library.add(tracks)
        for raw in getattr(self._scan_job, "paths", []):
            if os.path.isdir(raw) and raw not in self.library.folders:
                self.library.folders.append(raw)
        self._scan_job = None
        self._refresh_list()
        self.status.setText(f"已导入 {added} 首  ·  曲库共 {len(self.library.tracks)} 首")
        self.library.save()
        if self._tray is not None and added:
            self._tray.showMessage(APP_NAME, f"已导入 {added} 首曲目",
                                   QSystemTrayIcon.MessageIcon.Information, 2500)
        # 命令行 / 文件关联带进来的曲目：直接播放
        autoplay, play_path = getattr(self, "_pending_play", (False, None))
        self._pending_play = (False, None)
        if autoplay and tracks:
            target = 0
            if play_path:
                hit = [i for i, t in enumerate(self.list.tracks())
                       if os.path.normcase(t.path) == os.path.normcase(play_path)]
                target = hit[0] if hit else 0
            self._play_index(target)
            self._set_view("lyrics" if self.library.settings.get("open_lyrics", True) else "library")

    def _bootstrap_library(self):
        """启动时自动把默认曲库目录（Default track）里的曲目同步进来。"""
        if not DEFAULT_LIBRARY.exists():
            return
        known = {os.path.normcase(t.path) for t in self.library.tracks}
        need = False
        try:
            for p in DEFAULT_LIBRARY.rglob("*"):
                if p.is_file() and p.suffix.lower() in AUDIO_EXTS \
                        and os.path.normcase(str(p)) not in known:
                    need = True
                    break
        except OSError:
            need = False
        if need:
            self._scan([str(DEFAULT_LIBRARY)])

    # ================================================================ 菜单
    def _show_track_menu(self, index: int, pos: QPoint):
        tracks = self.list.tracks()
        if not (0 <= index < len(tracks)):
            return
        track = tracks[index]
        menu = QMenu(self)
        menu.setStyleSheet(MENU_QSS)
        act_play = menu.addAction("播放")
        act_next = menu.addAction("下一首播放")
        act_lyrics = menu.addAction("查看歌词")
        menu.addSeparator()
        act_copy = menu.addAction("复制文件路径")
        act_folder = menu.addAction("在资源管理器中显示")
        menu.addSeparator()
        act_remove = menu.addAction("从曲库移除")
        chosen = menu.exec(pos)
        if chosen is None:
            return
        if chosen == act_play:
            self._play_index(index)
        elif chosen == act_lyrics:
            self._play_index(index)
            self._set_view("lyrics")
        elif chosen == act_next:
            pos = self.engine.insert_next(track)
            self._playing_tracks = self.engine.playlist()
            self.list.set_tracks(self._playing_tracks)
            self.status.setText(f"下一首播放：{track.display_title}（第 {pos + 1} 位）")
        elif chosen == act_copy:
            QGuiApplication.clipboard().setText(track.path)
            self.status.setText("路径已复制")
        elif chosen == act_folder:
            try:
                os.system(f'explorer /select,"{track.path}"')
            except Exception:
                pass
        elif chosen == act_remove:
            idx = self.library.find(track.path)
            if idx >= 0:
                self.library.remove([idx])
                self._refresh_list()
                self.library.save()

    def _show_menu(self):
        menu = QMenu(self)
        menu.setStyleSheet(MENU_QSS)
        menu.addAction("添加文件夹…", self._pick_folder)
        menu.addAction("打开文件…", self._pick_files)
        menu.addAction(f"打开默认曲库目录（{DEFAULT_LIBRARY.name}）", lambda: self._open_default_dir())
        menu.addAction("清空曲库", self._clear_library)
        menu.addSeparator()
        assoc = menu.addMenu("文件关联")
        assoc.setStyleSheet(MENU_QSS)
        act_reg = assoc.addAction("注册「用 FLAC播放器 播放」")
        act_reg.triggered.connect(self._register_assoc)
        act_def = assoc.addAction("设为 .flac 默认播放器")
        act_def.triggered.connect(self._set_default_assoc)
        act_win = assoc.addAction("打开系统「默认应用」设置")
        act_win.triggered.connect(lambda: fileassoc.open_default_apps_settings())
        act_unreg = assoc.addAction("取消关联")
        act_unreg.triggered.connect(self._unregister_assoc)
        menu.addSeparator()
        dev_menu = menu.addMenu("输出设备")
        dev_menu.setStyleSheet(MENU_QSS)
        cur = self.library.settings.get("device")
        for d in self.engine.output_devices():
            label = f"{d['name']}  ·  {d['hostapi']}"
            act = dev_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(d["index"] == cur)
            act.triggered.connect(lambda checked=False, i=d["index"]: self._set_device(i))
        menu.addSeparator()
        menu.addAction("打开缓存目录", lambda: os.startfile(str(cache_dir())))
        menu.exec(self.btn_more.mapToGlobal(QPoint(0, self.btn_more.height())))

    def _set_device(self, index: int):
        self.engine.set_device(index)
        self.library.settings["device"] = index
        idx = max(self.engine.current_index(), 0)
        tracks = self.engine.playlist()
        self.engine.stop()
        if tracks:
            self.engine.load(tracks, idx, autoplay=True)
        self.status.setText("已切换输出设备")

    def _clear_library(self):
        if QMessageBox.question(self, "清空曲库", "从曲库移除全部曲目？（不会删除文件）") \
                == QMessageBox.StandardButton.Yes:
            self.library.clear()
            self._refresh_list()
            self.library.save()

    # ---- 文件关联
    def _open_default_dir(self):
        try:
            DEFAULT_LIBRARY.mkdir(parents=True, exist_ok=True)
            os.startfile(str(DEFAULT_LIBRARY))
        except OSError:
            self.status.setText("无法打开目录")

    def _register_assoc(self):
        ok, msg = fileassoc.register()
        self.status.setText(msg)

    def _set_default_assoc(self):
        ok, msg = fileassoc.set_default()
        self.status.setText(msg)
        if ok and fileassoc.user_choice_progid():
            # Windows 的用户选择优先级更高，提示用户去系统设置里改
            r = QMessageBox.question(
                self, "需要系统确认",
                "Windows 记录了之前选择的默认程序，会覆盖本程序的注册。\n\n"
                "要现在打开「默认应用」设置页，手动把 .flac 改成 FLAC播放器 吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if r == QMessageBox.StandardButton.Yes:
                fileassoc.open_default_apps_settings()

    def _unregister_assoc(self):
        ok, msg = fileassoc.unregister()
        self.status.setText(msg)

    # ================================================================ 窗口
    def toggle_max(self):
        if self.windowState() & Qt.WindowState.WindowMaximized:
            self.showNormal()
            self.btn_max._glyph = T.Icons.MAX
        else:
            self.showMaximized()
            self.btn_max._glyph = T.Icons.RESTORE
        self.btn_max.update()

    def _toggle_mini(self):
        self._mini = not self._mini
        # 迷你模式下要收起来的一整套界面元素（内容区显隐交给 _apply_view_visibility）
        chrome = (self.cover, self.spectrum, self.lbl_meta, self.status, self.search,
                  self.btn_add, self.btn_more, self.nav_lib, self.nav_queue,
                  self.nav_lyrics)
        if self._mini:
            self._mini_restore_geo = self.geometry()
            for w in chrome:
                w.hide()
            self.btn_mini.set_glyph(T.Icons.LIST)
            s = self.SHADOW
            self.setMinimumSize(420 + 2 * s, 250 + 2 * s)
            self.resize(460 + 2 * s, 268 + 2 * s)
            self.lbl_title.setFixedWidth(300)
            self.lbl_artist.setFixedWidth(300)
        else:
            for w in chrome:
                w.show()
            self.btn_mini.set_glyph(T.Icons.EXPAND)
            self.lbl_title.setFixedWidth(344)
            self.lbl_artist.setFixedWidth(344)
            s = self.SHADOW
            self.setMinimumSize(980 + 2 * s, 640 + 2 * s)
            if self._mini_restore_geo is not None:
                self.setGeometry(self._mini_restore_geo)
            else:
                self.resize(1200, 760)
        # 关键：按当前视图恢复列表/歌词，避免从迷你切回来时两个都显示
        self._apply_view_visibility()
        self.btn_mini.update()

    # ================================================================ 托盘 / 媒体键
    def _setup_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = self.windowIcon()
        if icon.isNull():
            from .icon import app_icon
            icon = app_icon()
            self.setWindowIcon(icon)
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip(APP_NAME)
        menu = QMenu(self)
        menu.setStyleSheet(MENU_QSS)
        menu.addAction("显示 / 隐藏", self._toggle_visible)
        menu.addSeparator()
        menu.addAction("播放 / 暂停", self.toggle_play)
        menu.addAction("下一首", self._next)
        menu.addAction("上一首", self._prev)
        menu.addSeparator()
        menu.addAction("退出", self._quit)
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

    def _update_tray_tooltip(self):
        track = self.engine.current_track()
        if track is None:
            return
        tip = f"{track.display_title}\n{track.display_artist}"
        if self._tray.toolTip() != tip:
            self._tray.setToolTip(tip)

    def _on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._toggle_visible()

    def _toggle_visible(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def _setup_media_keys(self):
        try:
            self._media = MediaKeyFilter(int(self.winId()))
            self._media.triggered.connect(self._on_media_key)
            QApplication.instance().installNativeEventFilter(self._media)
        except Exception:
            self._media = None

    def _on_media_key(self, action: str):
        if action == "playpause":
            self.toggle_play()
        elif action == "next":
            self._next()
        elif action == "prev":
            self._prev()
        elif action == "stop":
            self.engine.stop()
            self._on_ended()

    # ================================================================ 快捷键
    def _install_shortcuts(self):
        def sc(seq, fn):
            s = QShortcut(QKeySequence(seq), self)
            s.activated.connect(fn)

        sc("Space", self.toggle_play)
        sc("Ctrl+Right", self._next)
        sc("Ctrl+Left", self._prev)
        sc("Ctrl+O", self._pick_folder)
        sc("Ctrl+Shift+O", self._pick_files)
        sc("Alt+O", self._pick_files)
        sc("Ctrl+F", lambda: self.search.setFocus())
        sc("Ctrl+1", lambda: self._set_view("library"))
        sc("Ctrl+2", lambda: self._set_view("queue"))
        sc("M", self._toggle_mute)
        sc("S", self._toggle_shuffle)
        sc("R", self._cycle_loop)
        sc("Up", lambda: self._nudge_volume(0.05))
        sc("Down", lambda: self._nudge_volume(-0.05))
        sc("F11", self._toggle_mini)
        sc("L", lambda: self._set_view("lyrics" if self._view != "lyrics" else "library"))
        sc("F10", lambda: self._toggle_desktop_lyrics())
        sc("Ctrl+[", lambda: self._shift_lyrics(-0.5))
        sc("Ctrl+]", lambda: self._shift_lyrics(0.5))
        sc("Escape", lambda: self.search.clear())

    def _nudge_volume(self, delta: float):
        v = min(1.0, max(0.0, self.vol.value() + delta))
        self.vol.set_value(v)
        self._on_volume(v)

    # ================================================================ 拖放
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            self._scan(paths)
            e.acceptProposedAction()

    # ================================================================ 状态
    def _restore_state(self):
        self.vol.set_value(float(self.library.settings.get("volume", 0.8)))
        last = self.library.settings.get("last_path")
        if last:
            idx = self.library.find(last)
            if idx >= 0:
                self.list.set_current(idx)
                track = self.library.tracks[idx]
                self._show_track(track)
                # 恢复上次的播放位置（不自动播放）
                pos = float(self.library.settings.get("last_pos", 0) or 0)
                pos = max(0.0, min(pos, max(track.duration - 0.5, 0.0)))
                self._resume_pos = pos
                self.seek.set_position(pos, track.duration)
                self.lbl_pos.setText(_fmt_time(pos))
                self.lbl_dur.setText(_fmt_time(track.duration))
                self._wave_path = track.path
                job = WaveformJob(track.path)
                job.signals.ready.connect(self._on_wave_ready)
                QThreadPool.globalInstance().start(job)
        # 恢复窗口位置与大小
        geo = self.library.settings.get("window")
        if isinstance(geo, list) and len(geo) == 4:
            try:
                x, y, w, h = [int(v) for v in geo]
                screen = QGuiApplication.primaryScreen().availableGeometry()
                w = max(self.minimumWidth(), min(w, screen.width()))
                h = max(self.minimumHeight(), min(h, screen.height()))
                x = max(screen.left(), min(x, screen.right() - w))
                y = max(screen.top(), min(y, screen.bottom() - h))
                self.setGeometry(x, y, w, h)
            except Exception:
                pass

    def _quit(self):
        self._quitting = True
        self.close()

    def closeEvent(self, e):
        if self._tray is not None and not self._quitting:
            e.ignore()
            self.hide()
            return
        try:
            self.library.settings["volume"] = round(self.vol.value(), 3)
            g = self.geometry()
            self.library.settings["window"] = [g.x(), g.y(), g.width(), g.height()]
            cur = self.engine.current_track()
            if cur is not None:
                self.library.settings["last_path"] = cur.path
                self.library.settings["last_pos"] = round(self.engine.position(), 2)
            self.library.save()
            if self._media is not None:
                self._media.unregister()
            if self._tray is not None:
                self._tray.hide()
            self.engine.shutdown()
        except Exception:
            pass
        e.accept()
        QApplication.quit()


# ------------------------------------------------------------------ 歌词编辑器
class LyricEditor(QDialog):
    """粘贴 / 编辑歌词的小窗口。"""

    QSS = """
    QDialog { background: #10151E; }
    QTextEdit {
        background: rgba(255,255,255,0.045);
        border: 1px solid rgba(255,255,255,0.10);
        border-radius: 10px;
        color: #E4EBF5;
        font-family: "Microsoft YaHei UI";
        font-size: 13px;
        padding: 10px;
        selection-background-color: rgba(90,160,255,0.35);
    }
    QLabel { color: #8D9BB2; font-family: "Microsoft YaHei UI"; font-size: 11px; }
    QPushButton {
        background: rgba(255,255,255,0.08);
        border: 1px solid rgba(255,255,255,0.12);
        border-radius: 8px; color: #DCE5F2; padding: 7px 18px;
        font-family: "Microsoft YaHei UI"; font-size: 12px;
    }
    QPushButton:hover { background: rgba(255,255,255,0.14); }
    QPushButton#primary { background: #3D8BFF; border: none; color: #06101F; font-weight: 600; }
    QPushButton#primary:hover { background: #5A9DFF; }
    """

    def __init__(self, parent, title: str, text: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setStyleSheet(self.QSS)
        self.setMinimumSize(620, 460)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        tip = QLabel("支持 LRC 时间轴（[00:12.34]歌词）与纯文本。纯文本会按歌曲长度自动均分时间。", self)
        tip.setWordWrap(True)
        lay.addWidget(tip)
        self.edit = QTextEdit(self)
        self.edit.setPlainText(text)
        self.edit.setAcceptRichText(False)
        lay.addWidget(self.edit, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        btn_cancel = QPushButton("取消", self)
        btn_ok = QPushButton("保存", self)
        btn_ok.setObjectName("primary")
        btn_cancel.clicked.connect(self.reject)
        btn_ok.clicked.connect(self.accept)
        row.addWidget(btn_cancel)
        row.addWidget(btn_ok)
        lay.addLayout(row)

    @classmethod
    def get_text(cls, parent, title: str, text: str) -> str | None:
        dlg = cls(parent, title, text)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.edit.toPlainText()
        return None


MENU_QSS = """QMenu {
    background: #141A24;
    border: 1px solid rgba(255,255,255,0.10);
    border-radius: 8px;
    padding: 6px;
    color: #DCE5F2;
    font-family: "Microsoft YaHei UI";
    font-size: 12px;
}
QMenu::item { padding: 7px 28px 7px 14px; border-radius: 6px; }
QMenu::item:selected { background: rgba(90,160,255,0.22); }
QMenu::separator { height: 1px; background: rgba(255,255,255,0.08); margin: 5px 8px; }
"""


def _fmt_long(sec: float) -> str:
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h} 小时 {m} 分" if h else f"{m} 分 {s} 秒"
