"""歌词显示：列表页歌词视图 + 桌面歌词窗。"""
from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF,
                            QSize, Qt, QTimer, QEvent, Property, Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QGuiApplication, QCursor)
from PySide6.QtWidgets import QWidget

from . import theme as T
from .lyrics import Lyrics


class LyricsView(QWidget):
    """歌词页：当前行居中高亮，其余行渐隐；支持滚轮微调、点击行跳转。"""

    seekRequested = Signal(float)
    requestImport = Signal()
    requestOnline = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self._lyrics: Optional[Lyrics] = None
        self._active = -1
        self._scroll = 0.0
        self._target = 0.0
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._accent2 = QColor("#7CC4FF")
        self._time = 0.0
        self._source_text = ""
        self._searching = False
        self._manual_offset = 0.0      # 用户微调（秒）
        self._user_scroll = False      # 用户手动翻过歌词（此时不再自动居中）
        self._anim = QPropertyAnimation(self, b"scrollPos", self)
        self._anim.setDuration(320)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._font_size = 16
        self._empty_hint = "暂无歌词"
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    # ------------------------------------------------------------ 属性
    def get_scroll(self):
        return self._scroll

    def set_scroll(self, v):
        self._scroll = v
        self.update()

    scrollPos = Property(float, get_scroll, set_scroll)

    def set_accent(self, a: QColor, b: QColor):
        self._accent = QColor(a)
        self._accent2 = QColor(b)
        self.update()

    def set_lyrics(self, ly: Optional[Lyrics], searching: bool = False):
        self._lyrics = ly if (ly and ly.lines) else None
        self._searching = searching
        self._active = -1
        self._user_scroll = False
        self._scroll = self._center_offset_for(0)
        self._target = self._scroll
        if self._lyrics:
            self._source_text = {
                "embedded": "内嵌歌词", "lrc": "同名歌词文件",
                "online": "在线歌词", "manual": "手动歌词",
            }.get(self._lyrics.source, "歌词")
            self._source_text += (f" · {self._lyrics.provider}"
                                  if getattr(self._lyrics, "provider", "") else "")
        else:
            self._source_text = ""
        self.update()

    def set_searching(self, searching: bool, text: str = "正在搜索歌词…"):
        self._searching = searching
        if searching:
            self._empty_hint = text
        self.update()

    def set_empty_hint(self, text: str):
        self._empty_hint = text
        self.update()

    def set_position(self, seconds: float):
        self._time = seconds
        if self._lyrics is None:
            return
        idx = self._lyrics.index_at(seconds + self._manual_offset)
        if idx != self._active:
            self._active = idx
            self._animate_to_active()
            self.update()

    def nudge(self, delta_sec: float):
        self._manual_offset += delta_sec
        if self._lyrics:
            idx = self._lyrics.index_at(self._time + self._manual_offset)
            self._active = idx
            self._user_scroll = False   # 校准歌词时间后回到自动跟随
            self._animate_to_active()
            self.update()

    # ------------------------------------------------------------ 布局
    def _line_height(self) -> float:
        return self._font_size * 2.1

    def _active_index(self) -> int:
        if self._lyrics is None:
            return -1
        if self._active < 0:
            return 0 if self._lyrics.lines else -1
        return min(self._active, len(self._lyrics.lines) - 1)

    def _center_offset_for(self, idx: int) -> float:
        """让第 idx 行落在垂直正中所需的滚动量。"""
        lh = self._line_height()
        return idx * lh + lh / 2 - self.height() / 2

    def _scroll_range(self) -> tuple[float, float]:
        """允许的滚动范围：下限＝首句居中，上限＝最后一句居中。

        首句居中时滚动量是负数（上方要留白），所以不能拿 0 当下限，
        否则一滚轮首句就被顶到最上面。
        """
        if self._lyrics is None or not self._lyrics.lines:
            return 0.0, 0.0
        lo = self._center_offset_for(0)
        hi = max(lo, self._center_offset_for(len(self._lyrics.lines) - 1))
        return lo, hi

    def _animate_to_active(self, animate: bool = True):
        """让当前行始终落在垂直正中：开头几句上方留白，结尾几句下方留白。"""
        if self._user_scroll:
            # 用户正在手动翻歌词：别抢滚动位置，等点击某句 / 校准 / 切歌再恢复跟随
            return
        idx = self._active_index()
        # 不用 max(0, ...) 钳制，否则开头几句会堆在顶部
        target = self._center_offset_for(max(idx, 0))
        self._target = target
        self._anim.stop()
        if not animate:
            self._scroll = target
            self.update()
            return
        self._anim.setStartValue(self._scroll)
        self._anim.setEndValue(target)
        self._anim.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._lyrics:
            self._animate_to_active(animate=False)

    # ------------------------------------------------------------ 交互
    def wheelEvent(self, e):
        delta = e.angleDelta().y()
        if self._lyrics is None:
            return
        self._anim.stop()
        # 范围是「首句居中 ↔ 最后一句居中」，两端都不会把歌词顶出留白区
        lo, hi = self._scroll_range()
        self._scroll = min(hi, max(lo, self._scroll - delta * 0.5))
        self._target = self._scroll
        self._user_scroll = True    # 翻动后不再自动跳回当前行
        self.update()

    def mousePressEvent(self, e):
        if self._lyrics is None or not self._lyrics.is_synced:
            return
        lh = self._line_height()
        idx = int((e.position().y() + self._scroll) // lh)
        if 0 <= idx < len(self._lyrics.lines):
            # 点了某句：先让这句回到正中，再跳过去播放
            self._user_scroll = False
            self._active = idx
            self._animate_to_active()
            self.seekRequested.emit(max(0.0, self._lyrics.lines[idx].time - self._manual_offset))

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()
        if self._lyrics is None:
            self._paint_empty(p, w, h)
            return
        lh = self._line_height()
        cy = h / 2
        # 蓝条永远跟着「正在唱的那句」走：用户往下翻时它随内容一起滚走，
        # 不会跟着滚动跳到屏幕正中。
        idx = self._active_index()
        lines = self._lyrics.lines
        not_started = self._active < 0      # 第一句还没唱到
        if self._source_text:
            p.setFont(T.num_font(9))
            p.setPen(QColor(255, 255, 255, 42))
            p.drawText(QRectF(4, 2, w - 8, 16),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop, self._source_text)
        for i, ln in enumerate(lines):
            y = i * lh + lh / 2 - self._scroll
            if y < -lh or y > h + lh:
                continue
            d = abs(y - cy) / max(h * 0.5, 1)
            d = min(1.0, d)
            is_active = i == idx
            size = int(self._font_size + (3 if is_active else 0))
            f = T.ui_font(size, 700 if is_active else 400)
            p.setFont(f)
            fm = QFontMetrics(f)
            text = fm.elidedText(ln.text or "·", Qt.TextElideMode.ElideRight, int(w - 24))
            if is_active and not_started:
                # 首句预览：居中但从容描边，唱到才点亮
                p.setPen(QColor(200, 212, 228, 120))
            elif is_active:
                c = QColor(self._accent2)
                c.setAlpha(255)
                p.setPen(c)
            else:
                # 越远越淡
                a = int(120 * (1 - d) ** 1.3 + 22)
                p.setPen(QColor(226, 234, 246, max(20, a)))
            rect = QRectF(8, y - lh / 2, w - 16, lh)
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter, text)
        # 首句前的倒计时提示（用户翻歌词时不显示，免得压在翻出来的内容上）
        if not_started and lines and not self._user_scroll:
            first = lines[0].time
            remain = first - (self._time + self._manual_offset)
            if remain > 1.5:
                p.setFont(T.num_font(10))
                p.setPen(QColor(255, 255, 255, 54))
                p.drawText(QRectF(0, cy + lh * 0.62, w, 16),
                           Qt.AlignmentFlag.AlignCenter, f"♪  {int(remain)}s")
        # 上下渐隐
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, QColor(8, 11, 16, 245))
        g.setColorAt(0.18, QColor(8, 11, 16, 0))
        g.setColorAt(0.82, QColor(8, 11, 16, 0))
        g.setColorAt(1.0, QColor(8, 11, 16, 245))
        p.fillRect(QRectF(0, 0, w, h), g)

    def _paint_empty(self, p: QPainter, w: int, h: int):
        cy = h / 2
        if self._searching:
            # 简单跳动点动画在外部 tick 里通过 update 驱动
            t = (self._time * 3.0) % 3.0
            p.setPen(Qt.PenStyle.NoPen)
            for k in range(3):
                a = 60 + int(150 * max(0.0, math.sin(t * 2.2 + k * 0.8)))
                col = QColor(self._accent2)
                col.setAlpha(a)
                p.setBrush(col)
                p.drawEllipse(QPointF(w / 2 - 22 + k * 22, cy - 18), 4, 4)
            p.setFont(T.ui_font(12))
            p.setPen(QColor(T.TEXT_MUTE))
            p.drawText(QRectF(0, cy + 4, w, 24), Qt.AlignmentFlag.AlignCenter, self._empty_hint)
            return
        p.setFont(T.ui_font(13))
        p.setPen(QColor(T.TEXT_MUTE))
        p.drawText(QRectF(0, cy - 30, w, 24), Qt.AlignmentFlag.AlignCenter, self._empty_hint)
        p.setFont(T.ui_font(11))
        p.setPen(QColor(255, 255, 255, 52))
        p.drawText(QRectF(0, cy - 4, w, 44), Qt.AlignmentFlag.AlignCenter,
                   "把同名 .lrc 放在歌曲旁边，或点下面「找歌词」\n也可以直接粘贴歌词")


class DesktopLyric(QWidget):
    """桌面歌词：置顶、无边框、可拖动、可缩放字号、可锁定穿透。"""

    def __init__(self, parent=None):
        super().__init__(None)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
                            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.resize(760, 130)
        self._lyrics: Optional[Lyrics] = None
        self._cur = ""
        self._next = ""
        self._accent = QColor("#4EA1FF")
        self._font_size = 30
        self._locked = False
        self._hover = False
        self._drag = None
        self._progress = 0.0
        self._show_progress = True

    def set_accent(self, c: QColor):
        self._accent = QColor(c)
        self.update()

    def set_lyrics(self, ly: Optional[Lyrics]):
        self._lyrics = ly if (ly and ly.lines) else None
        self._cur = ""
        self._next = ""
        self.update()

    def set_position(self, seconds: float, dur: float = 0.0):
        if dur > 0:
            self._progress = max(0.0, min(1.0, seconds / dur))
        if self._lyrics is None:
            return
        idx = self._lyrics.index_at(seconds)
        if idx >= 0:
            cur = self._lyrics.lines[idx].text
            nxt = self._lyrics.lines[idx + 1].text if idx + 1 < len(self._lyrics.lines) else ""
        else:
            cur, nxt = "", self._lyrics.lines[0].text if self._lyrics.lines else ""
        if cur != self._cur or nxt != self._next:
            self._cur, self._next = cur, nxt
            self.update()
        elif self._show_progress:
            self.update()

    def set_font_size(self, size: int):
        self._font_size = max(14, min(64, size))
        self.update()

    def set_locked(self, locked: bool):
        self._locked = locked
        self.update()

    # ------------------------------------------------------------ 交互
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not self._locked:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        self.set_font_size(self._font_size + 6 if self._font_size < 56 else 20)

    def wheelEvent(self, e):
        self.set_font_size(self._font_size + (2 if e.angleDelta().y() > 0 else -2))

    def enterEvent(self, e):
        self._hover = True
        self.setCursor(Qt.CursorShape.SizeAllCursor if not self._locked
                       else Qt.CursorShape.ArrowCursor)
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        r = self.rect().adjusted(0, 0, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 14, 14)
        self.setMask(_region_from_path(path, 14))

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = T.rounded(r, 14)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, QColor(10, 14, 20, 200))
        g.setColorAt(1, QColor(6, 9, 14, 215))
        p.fillPath(path, g)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

        if self._lyrics is None:
            p.setFont(T.ui_font(14))
            p.setPen(QColor(200, 212, 228, 150))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, "当前歌曲暂无歌词")
        else:
            f = T.ui_font(self._font_size, 700)
            p.setFont(f)
            text = self._cur or self._next or "♪"
            fm = QFontMetrics(f)
            text = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(r.width() - 40))
            # 描边提升可读性
            p.setPen(QColor(0, 0, 0, 190))
            for dx, dy in ((-1.4, 0), (1.4, 0), (0, -1.4), (0, 1.4), (1, 1), (-1, -1), (1, -1), (-1, 1)):
                p.drawText(r.translated(dx, dy).adjusted(0, 0, 0, -10),
                           Qt.AlignmentFlag.AlignCenter, text)
            p.setPen(QColor("#FFFFFF") if self._cur else QColor(210, 222, 238, 160))
            p.drawText(r.adjusted(0, 0, 0, -10), Qt.AlignmentFlag.AlignCenter, text)

            if self._next and self._show_progress:
                f2 = T.ui_font(max(11, int(self._font_size * 0.46)))
                p.setFont(f2)
                fm2 = QFontMetrics(f2)
                nx = fm2.elidedText(self._next, Qt.TextElideMode.ElideRight, int(r.width() - 48))
                p.setPen(QColor(180, 196, 216, 130))
                p.drawText(QRectF(r.left(), r.bottom() - 34, r.width(), 24),
                           Qt.AlignmentFlag.AlignCenter, nx)
        # 进度线
        if self._show_progress:
            bar = QRectF(r.left() + 18, r.bottom() - 6, (r.width() - 36) * self._progress, 2.5)
            col = QColor(self._accent)
            col.setAlpha(200)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(bar, 1.2, 1.2)
        if self._hover and not self._locked:
            p.setFont(T.num_font(9))
            p.setPen(QColor(255, 255, 255, 60))
            p.drawText(QRectF(r.left(), r.top() + 6, r.width() - 14, 14),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop,
                       "拖动移动 · 滚轮缩放")


def _region_from_path(path: QPainterPath, radius: float):
    from PySide6.QtGui import QRegion
    poly = path.toFillPolygon().toPolygon()
    return QRegion(poly)
