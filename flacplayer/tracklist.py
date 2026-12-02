"""虚拟化曲目列表：自绘行、悬停、当前播放动画、右键菜单、细滚动条。"""
from __future__ import annotations

import math
from typing import Callable, Optional

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF,
                            QSize, Qt, QTimer, Signal, Property)
from PySide6.QtGui import (QAction, QColor, QFont, QLinearGradient, QPainter, QPen,
                           QPixmap, QTextOption)
from PySide6.QtWidgets import QMenu, QWidget

from . import theme as T
from .audio import Track

ROW_H = 62
PAD_X = 16


class TrackList(QWidget):
    activated = Signal(int)          # 双击/回车：播放该索引
    contextRequested = Signal(int, QPoint)
    selectionChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tracks: list[Track] = []
        self._playing = -1
        self._current = -1
        self._hover = -1
        self._offset = 0.0
        self._target_offset = 0.0
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._accent2 = QColor("#7CC4FF")
        self._scroll_anim = QPropertyAnimation(self, b"scrollOffset", self)
        self._scroll_anim.setDuration(220)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim_t = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)
        self._is_playing = False
        self._drag_scroll = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)

    # ------------------------------------------------------------ 属性
    def get_scroll_offset(self):
        return self._offset

    def set_scroll_offset(self, v):
        self._offset = v
        self.update()

    scrollOffset = Property(float, get_scroll_offset, set_scroll_offset)

    # ------------------------------------------------------------ 数据
    def set_tracks(self, tracks: list[Track]) -> None:
        self._tracks = tracks
        self._offset = 0
        self._target_offset = 0
        self._hover = -1
        self.update()

    def tracks(self) -> list[Track]:
        return self._tracks

    def set_playing(self, index: int, playing: bool) -> None:
        self._playing = index
        self._is_playing = playing
        self.update()

    def set_current(self, index: int) -> None:
        self._current = index
        self.update()

    def set_accent(self, a: QColor, b: QColor) -> None:
        self._accent = QColor(a)
        self._accent2 = QColor(b)
        self.update()

    def current_index(self) -> int:
        return self._current

    def _tick(self):
        if self._playing >= 0 and self._is_playing:
            self._anim_t = (self._anim_t + 1) % 1000
            self.update()

    # ------------------------------------------------------------ 布局
    def _content_h(self) -> int:
        return len(self._tracks) * ROW_H

    def _max_offset(self) -> float:
        return max(0.0, self._content_h() - self.height())

    def _row_at(self, y: float) -> int:
        idx = int((y + self._offset) // ROW_H)
        return idx if 0 <= idx < len(self._tracks) else -1

    def resizeEvent(self, e):
        self._target_offset = min(self._target_offset, self._max_offset())
        self._offset = min(self._offset, self._max_offset())
        super().resizeEvent(e)

    # ------------------------------------------------------------ 交互
    def mouseMoveEvent(self, e):
        idx = self._row_at(e.position().y())
        if idx != self._hover:
            self._hover = idx
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            idx = self._row_at(e.position().y())
            if idx >= 0:
                self._current = idx
                self.selectionChanged.emit(idx)
                self.update()
            self.setFocus()
        elif e.button() == Qt.MouseButton.RightButton:
            idx = self._row_at(e.position().y())
            if idx >= 0:
                self._current = idx
                self.update()
                self.contextRequested.emit(idx, e.globalPosition().toPoint())

    def mouseDoubleClickEvent(self, e):
        idx = self._row_at(e.position().y())
        if idx >= 0:
            self.activated.emit(idx)

    def wheelEvent(self, e):
        delta = e.angleDelta().y()
        self._scroll_anim.stop()
        self._target_offset = max(0.0, min(self._max_offset(), self._offset - delta * 0.9))
        self._scroll_anim.setStartValue(self._offset)
        self._scroll_anim.setEndValue(self._target_offset)
        self._scroll_anim.start()

    def keyPressEvent(self, e):
        key = e.key()
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            step = 1 if key == Qt.Key.Key_Down else -1
            nxt = max(0, min(len(self._tracks) - 1, self._current + step))
            if nxt != self._current:
                self._current = nxt
                self.selectionChanged.emit(nxt)
                self.ensure_visible(nxt)
                self.update()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._current >= 0:
                self.activated.emit(self._current)
        elif key == Qt.Key.Key_PageDown:
            nxt = min(len(self._tracks) - 1, self._current + max(1, int(self.height() / ROW_H)))
            self._current = nxt
            self.ensure_visible(nxt)
            self.update()
        elif key == Qt.Key.Key_PageUp:
            nxt = max(0, self._current - max(1, int(self.height() / ROW_H)))
            self._current = nxt
            self.ensure_visible(nxt)
            self.update()
        else:
            super().keyPressEvent(e)

    def ensure_visible(self, index: int) -> None:
        top = index * ROW_H
        bottom = top + ROW_H
        if top < self._offset:
            self._target_offset = top
        elif bottom > self._offset + self.height():
            self._target_offset = bottom - self.height()
        self._target_offset = max(0.0, min(self._max_offset(), self._target_offset))
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(self._offset)
        self._scroll_anim.setEndValue(self._target_offset)
        self._scroll_anim.start()

    def scroll_to_playing(self) -> None:
        if 0 <= self._playing < len(self._tracks):
            self.ensure_visible(self._playing)

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()
        if not self._tracks:
            self._paint_empty(p, w, h)
            return
        first = max(0, int(self._offset // ROW_H))
        last = min(len(self._tracks), int((self._offset + h) // ROW_H) + 2)
        for i in range(first, last):
            y = i * ROW_H - self._offset
            self._paint_row(p, i, QRectF(0, y, w, ROW_H))
        # 顶部/底部渐隐
        top_g = QLinearGradient(0, 0, 0, 26)
        top_g.setColorAt(0, QColor(8, 11, 16, 235))
        top_g.setColorAt(1, QColor(8, 11, 16, 0))
        p.fillRect(QRectF(0, 0, w, 26), top_g)
        bot_g = QLinearGradient(0, h - 26, 0, h)
        bot_g.setColorAt(0, QColor(8, 11, 16, 0))
        bot_g.setColorAt(1, QColor(8, 11, 16, 235))
        p.fillRect(QRectF(0, h - 26, w, 26), bot_g)
        self._paint_scrollbar(p, w, h)

    def _paint_empty(self, p: QPainter, w: int, h: int):
        p.setPen(QColor(T.TEXT_MUTE))
        p.setFont(T.ui_font(13))
        p.drawText(QRectF(0, h / 2 - 40, w, 24), Qt.AlignmentFlag.AlignCenter, "播放列表是空的")
        p.setFont(T.ui_font(11))
        p.setPen(QColor(255, 255, 255, 55))
        p.drawText(QRectF(0, h / 2 - 12, w, 22), Qt.AlignmentFlag.AlignCenter,
                   "把 FLAC 文件拖进来，或点击上方「添加文件夹」")

    def _paint_row(self, p: QPainter, i: int, r: QRectF):
        track = self._tracks[i]
        is_playing = i == self._playing
        is_current = i == self._current
        is_hover = i == self._hover

        if is_playing:
            g = QLinearGradient(r.left(), 0, r.right(), 0)
            c1 = QColor(self._accent)
            c1.setAlpha(40)
            c2 = QColor(self._accent)
            c2.setAlpha(8)
            g.setColorAt(0, c1)
            g.setColorAt(1, c2)
            p.fillRect(r, g)
            bar = QRectF(r.left() + 2, r.top() + 14, 3, r.height() - 28)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self._accent2))
            p.drawRoundedRect(bar, 1.5, 1.5)
        elif is_current:
            p.fillRect(r, QColor(255, 255, 255, 16))
        elif is_hover:
            p.fillRect(r, QColor(255, 255, 255, 9))

        # 左侧序号 / 播放动画
        num_rect = QRectF(r.left() + 12, r.top(), 30, r.height())
        if is_playing:
            self._paint_bars(p, num_rect.center())
        else:
            p.setFont(T.num_font(11))
            p.setPen(QColor(self._accent2) if is_current else QColor(T.TEXT_MUTE))
            p.drawText(num_rect, Qt.AlignmentFlag.AlignCenter, f"{i + 1:02d}")

        # 文本区
        text_x = r.left() + 52
        right_w = 104
        text_w = r.width() - text_x - right_w - 8
        title_rect = QRectF(text_x, r.top() + 12, max(60, text_w), 22)
        sub_rect = QRectF(text_x, r.top() + 33, max(60, text_w), 18)
        p.setFont(T.ui_font(13, 500 if (is_playing or is_current) else 400))
        p.setPen(QColor(T.TEXT) if (is_playing or is_current) else QColor(T.TEXT_SOFT))
        fm = p.fontMetrics()
        p.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm.elidedText(track.display_title, Qt.TextElideMode.ElideRight, int(title_rect.width())))

        sub = track.display_artist
        if track.album:
            sub = f"{sub} · {track.album}"
        p.setFont(T.ui_font(11))
        p.setPen(QColor(self._accent2).lighter(120) if is_playing else QColor(T.TEXT_MUTE))
        fm2 = p.fontMetrics()
        p.drawText(sub_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   fm2.elidedText(sub, Qt.TextElideMode.ElideRight, int(sub_rect.width())))

        # 右侧：时长 + 品质
        p.setFont(T.num_font(11))
        broken = bool(track.extra.get("valid") is False)
        p.setPen(QColor(T.TEXT_DIM if not is_playing else TEXT_HEX(self._accent2)))
        dur_rect = QRectF(r.right() - right_w - 8, r.top() + 12, right_w - 6, 22)
        p.drawText(dur_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   "无法播放" if broken else _fmt(track.duration))
        p.setFont(T.num_font(9))
        p.setPen(QColor(255, 255, 255, 60 if not is_playing else 110))
        q_rect = QRectF(r.right() - right_w - 8, r.top() + 33, right_w - 6, 18)
        qtext = track.quality_text.replace(" · ", " ").upper()
        p.drawText(q_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, qtext)

        # 分隔线
        p.setPen(QPen(QColor(255, 255, 255, 12), 1))
        p.drawLine(QPointF(r.left() + 52, r.bottom() - 0.5), QPointF(r.right() - 14, r.bottom() - 0.5))

    def _paint_bars(self, p: QPainter, center: QPointF):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._accent2))
        t = self._anim_t * 0.35
        for k in range(3):
            ph = t + k * 1.9
            hgt = 4 + 9 * (0.5 + 0.5 * math.sin(ph)) if self._is_playing else 5
            x = center.x() - 7 + k * 5.5
            p.drawRoundedRect(QRectF(x, center.y() - hgt / 2, 2.6, hgt), 1.3, 1.3)

    def _paint_scrollbar(self, p: QPainter, w: int, h: int):
        total = self._content_h()
        if total <= h or total <= 0:
            return
        bar_h = max(28.0, h * h / total)
        max_off = total - h
        y = (h - bar_h) * (self._offset / max_off if max_off else 0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 34))
        p.drawRoundedRect(QRectF(w - 7, y + 2, 3, bar_h - 4), 1.5, 1.5)


def TEXT_HEX(c: QColor) -> QColor:
    return QColor(c).lighter(125)


def _fmt(sec: float) -> str:
    sec = max(0, int(round(sec)))
    m, s = divmod(sec, 60)
    return f"{m}:{s:02d}"
