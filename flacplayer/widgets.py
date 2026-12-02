"""自绘控件：图标按钮、进度条、音量条、封面、频谱。"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRectF,
                            QSize, Qt, QTimer, Property, Signal)
from PySide6.QtGui import (QColor, QConicalGradient, QFont, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QWidget

from . import theme as T


# ------------------------------------------------------------------ 图标按钮
class IconButton(QWidget):
    clicked = Signal()

    def __init__(self, glyph: str, size: int = 34, icon_size: int = 16,
                 tooltip: str = "", parent=None, checkable: bool = False):
        super().__init__(parent)
        self._glyph = glyph
        self._icon_size = icon_size
        self._hover = False
        self._down = False
        self._checkable = checkable
        self._checked = False
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._dim = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        if tooltip:
            self.setToolTip(tooltip)

    def set_glyph(self, glyph: str) -> None:
        if glyph != self._glyph:
            self._glyph = glyph
            self.update()

    def set_accent(self, color: QColor) -> None:
        self._accent = QColor(color)
        self.update()

    def set_checked(self, on: bool) -> None:
        if self._checked != on:
            self._checked = on
            self.update()

    def is_checked(self) -> bool:
        return self._checked

    def set_dim(self, dim: bool) -> None:
        self._dim = dim
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._down = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._down = True
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._down:
            self._down = False
            self.update()
            if self.rect().contains(e.position().toPoint()):
                if self._checkable:
                    self._checked = not self._checked
                self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self._hover:
            bg = QColor(self._accent)
            bg.setAlpha(64 if self._down else 34)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawEllipse(r)
        if self._checked:
            col = QColor(self._accent)
            col.setAlpha(230)
        elif self._dim:
            col = QColor(T.TEXT_MUTE)
        elif self._hover:
            col = QColor(T.TEXT)
        else:
            col = QColor(T.TEXT_SOFT)
        T.draw_glyph(p, r, self._glyph, self._icon_size, col)


# ------------------------------------------------------------------ 主播放按钮
class PlayButton(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(66, 66)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._playing = False
        self._hover = False
        self._down = False
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._accent2 = QColor("#7CC4FF")

    def set_accent(self, a: QColor, b: QColor) -> None:
        self._accent = QColor(a)
        self._accent2 = QColor(b)
        self.update()

    def set_playing(self, playing: bool) -> None:
        if self._playing != playing:
            self._playing = playing
            self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self._down = False
        self.update()

    def mousePressEvent(self, e):
        self._down = True
        self.update()

    def mouseReleaseEvent(self, e):
        self._down = False
        self.update()
        if self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        if self._hover:
            T.make_glow(p, r.center(), r.width() * 0.78, self._accent, 70)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        c1 = QColor(self._accent)
        c2 = QColor(self._accent2)
        if self._down:
            c1 = c1.darker(112)
            c2 = c2.darker(112)
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(r)
        # 高光
        hl = QLinearGradient(r.topLeft(), QPointF(r.center().x(), r.center().y()))
        hl.setColorAt(0, QColor(255, 255, 255, 60))
        hl.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(hl)
        p.drawEllipse(r.adjusted(1, 1, -1, -1))
        glyph = T.Icons.PAUSE if self._playing else T.Icons.PLAY
        T.draw_glyph(p, r, glyph, 26, QColor("#08101C"))


# ------------------------------------------------------------------ 进度条
class SeekBar(QWidget):
    seekRequested = Signal(float)
    scrubbing = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._pos = 0.0
        self._dur = 0.0
        self._hover_x: float | None = None
        self._dragging = False
        self._drag_ratio = 0.0
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._accent2 = QColor("#7CC4FF")
        self._buffered = 1.0
        self._hover_glow = 0.0
        self._wave = None
        self._anim = QPropertyAnimation(self, b"hoverGlow", self)
        self._anim.setDuration(160)

    def set_wave(self, peaks) -> None:
        self._wave = None if peaks is None else np.asarray(peaks, dtype=np.float32)
        self.update()

    def get_hover_glow(self):
        return self._hover_glow

    def set_hover_glow(self, v):
        self._hover_glow = v
        self.update()

    hoverGlow = Property(float, get_hover_glow, set_hover_glow)

    def set_accent(self, a: QColor, b: QColor) -> None:
        self._accent = QColor(a)
        self._accent2 = QColor(b)
        self.update()

    def set_position(self, pos: float, dur: float) -> None:
        self._pos = max(0.0, pos)
        self._dur = max(0.0, dur)
        self.update()

    def _paint_wave(self, p: QPainter, track: QRectF, h: float) -> None:
        """把整曲峰值画成细波形，已播放部分用强调色。"""
        peaks = self._wave
        n = len(peaks)
        if n == 0:
            return
        max_h = 18.0
        cy = track.center().y()
        bw = track.width() / n
        p.setPen(Qt.PenStyle.NoPen)
        played_ratio = self._drag_ratio if self._dragging else (
            self._pos / self._dur if self._dur else 0.0)
        peak_max = float(np.max(peaks)) or 1.0
        for i in range(n):
            v = float(peaks[i]) / peak_max
            if v <= 0.004:
                continue
            bh = max(1.2, (v ** 0.75) * max_h)
            x = track.left() + i * bw
            col = QColor(255, 255, 255, 34)
            if i / n <= played_ratio:
                col = QColor(self._accent2)
                col.setAlpha(165)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(x, cy - bh / 2, max(1.0, bw * 0.7), bh), 0.6, 0.6)

    def _ratio_at(self, x: float) -> float:
        w = max(self.width() - 2, 1)
        return min(1.0, max(0.0, (x - 1) / w))

    def _track(self) -> QRectF:
        r = QRectF(self.rect())
        return r.adjusted(1, 0, -1, 0)

    def enterEvent(self, e):
        self._anim.stop()
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

    def leaveEvent(self, e):
        self._hover_x = None
        self._anim.stop()
        self._anim.setEndValue(0.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.start()

    def mouseMoveEvent(self, e):
        self._hover_x = e.position().x()
        if self._dragging:
            self._drag_ratio = self._ratio_at(e.position().x())
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._dur > 0:
            self._dragging = True
            self._drag_ratio = self._ratio_at(e.position().x())
            self.scrubbing.emit(True)
            self.update()

    def mouseReleaseEvent(self, e):
        if self._dragging:
            self._dragging = False
            ratio = self._ratio_at(e.position().x())
            self.scrubbing.emit(False)
            self.seekRequested.emit(ratio * self._dur)
            self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._track()
        h = 4.0 + 2.0 * self._hover_glow
        cy = r.center().y()
        track = QRectF(r.left(), cy - h / 2, r.width(), h)

        # 背景波形（有波形数据时替代底轨）
        if self._wave is not None and len(self._wave) > 4:
            self._paint_wave(p, track, h)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 28))
            p.drawRoundedRect(track, h / 2, h / 2)

        ratio = self._drag_ratio if self._dragging else (self._pos / self._dur if self._dur else 0)
        ratio = min(1.0, max(0.0, ratio))
        if ratio > 0:
            filled = QRectF(track.left(), track.top(), track.width() * ratio, h)
            g = QLinearGradient(filled.topLeft(), filled.topRight())
            g.setColorAt(0, self._accent)
            g.setColorAt(1, self._accent2)
            p.setBrush(g)
            p.drawRoundedRect(filled, h / 2, h / 2)

        # 手柄
        knob_r = 4.5 + 2.5 * self._hover_glow
        cx = track.left() + track.width() * ratio
        if self._hover_glow > 0.01 or self._dragging:
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(QPointF(cx, cy), knob_r, knob_r)

        # 悬停时间提示
        if self._hover_x is not None and self._dur > 0 and not self._dragging:
            ratio_h = self._ratio_at(self._hover_x)
            tip = _fmt_time(ratio_h * self._dur)
            p.setFont(T.num_font(11))
            fm = p.fontMetrics()
            w = fm.horizontalAdvance(tip) + 14
            bx = min(max(self._hover_x - w / 2, 0), self.width() - w)
            box = QRectF(bx, cy - 34, w, 21)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(16, 20, 28, 240))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QColor(T.TEXT))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, tip)
            p.setPen(QPen(QColor(255, 255, 255, 60), 1))
            p.drawLine(QPointF(self._hover_x, cy - 10), QPointF(self._hover_x, cy + 10))


def _fmt_time(sec: float) -> str:
    sec = max(0, int(round(sec)))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ------------------------------------------------------------------ 音量条
class VolumeBar(QWidget):
    valueChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(96, 26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        self._value = 0.8
        self._hover = False
        self._dragging = False
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._muted = False

    def set_accent(self, c: QColor) -> None:
        self._accent = QColor(c)
        self.update()

    def set_value(self, v: float) -> None:
        self._value = min(1.0, max(0.0, v))
        self.update()

    def value(self) -> float:
        return self._value

    def set_muted(self, m: bool) -> None:
        self._muted = m
        self.update()

    def _set_from_x(self, x: float) -> None:
        w = max(self.width() - 8, 1)
        self._value = min(1.0, max(0.0, (x - 4) / w))
        self.valueChanged.emit(self._value)
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        self._dragging = True
        self._set_from_x(e.position().x())

    def mouseMoveEvent(self, e):
        if self._dragging:
            self._set_from_x(e.position().x())

    def mouseReleaseEvent(self, e):
        self._dragging = False

    def wheelEvent(self, e):
        step = 0.05 if e.angleDelta().y() > 0 else -0.05
        self._value = min(1.0, max(0.0, self._value + step))
        self.valueChanged.emit(self._value)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cy = self.height() / 2
        left, right = 4.0, self.width() - 4.0
        track = QRectF(left, cy - 2, right - left, 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 28))
        p.drawRoundedRect(track, 2, 2)
        ratio = 0.0 if self._muted else self._value
        if ratio > 0:
            filled = QRectF(track.left(), track.top(), track.width() * ratio, 4)
            col = QColor(self._accent) if not self._muted else QColor(T.TEXT_MUTE)
            p.setBrush(col)
            p.drawRoundedRect(filled, 2, 2)
        if self._hover or self._dragging:
            cx = track.left() + track.width() * ratio
            p.setBrush(QColor(255, 255, 255, 240))
            p.drawEllipse(QPointF(cx, cy), 5, 5)


# ------------------------------------------------------------------ 封面
class CoverArt(QWidget):
    def __init__(self, size: int = 300, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._pm: QPixmap | None = None
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._accent2 = QColor("#7CC4FF")
        self._title = ""
        self._artist = ""
        self._radius = 14
        self._spin = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._playing = False
        self._placeholder_seed = 0

    def set_cover(self, pm: QPixmap | None) -> None:
        self._pm = pm
        self.update()

    def set_accent(self, a: QColor, b: QColor) -> None:
        self._accent = QColor(a)
        self._accent2 = QColor(b)
        self.update()

    def set_placeholder(self, title: str, artist: str) -> None:
        self._title = title
        self._artist = artist
        self._placeholder_seed = abs(hash(title)) % 1000
        self.update()

    def set_playing(self, playing: bool) -> None:
        self._playing = playing
        if playing:
            self._timer.start(50)
        else:
            self._timer.stop()

    def _tick(self):
        self._spin = (self._spin + 1.4) % 360
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = T.rounded(r, self._radius)
        p.setClipPath(path)
        if self._pm is not None and not self._pm.isNull():
            scaled = self._pm.scaled(self.width(), self.height(),
                                     Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                     Qt.TransformationMode.SmoothTransformation)
            x = (scaled.width() - self.width()) // 2
            y = (scaled.height() - self.height()) // 2
            p.drawPixmap(0, 0, scaled, x, y, self.width(), self.height())
            # 底部渐变，让文字更可读
            g = QLinearGradient(0, self.height() * 0.55, 0, self.height())
            g.setColorAt(0, QColor(0, 0, 0, 0))
            g.setColorAt(1, QColor(0, 0, 0, 90))
            p.fillRect(r, g)
        else:
            self._paint_placeholder(p, r)
        p.setClipping(False)
        # 细边框
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)

    def _paint_placeholder(self, p: QPainter, r: QRectF):
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        c1 = QColor(self._accent).darker(320)
        c2 = QColor(self._accent2).darker(420)
        g.setColorAt(0, c1)
        g.setColorAt(1, c2)
        p.fillRect(r, g)
        p.save()
        p.setClipPath(T.rounded(r, self._radius))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center = QPointF(r.center().x(), r.center().y())
        # 旋转的光弧：几段同心圆弧，按角度渐隐
        rad = r.width() * 0.40
        arc_rect = QRectF(center.x() - rad, center.y() - rad, rad * 2, rad * 2)
        for k in range(30):
            ang = self._spin + k * 6
            a = int(6 + 70 * (1 - k / 30.0) ** 1.8)
            col = QColor(self._accent2)
            col.setAlpha(a)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(col, 3.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            # Qt 角度单位 1/16 度，0 度在 3 点钟方向，逆时针为正
            p.drawArc(arc_rect, int(-ang * 16), int(-4 * 16))
        # 唱片纹理
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 9), 1))
        for i in range(14):
            rr = r.width() * (0.16 + i * 0.033)
            p.drawEllipse(center, rr, rr)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(12, 16, 22))
        p.drawEllipse(center, r.width() * 0.075, r.width() * 0.075)
        p.restore()
        # 音符
        T.draw_glyph(p, QRectF(r.center().x() - 40, r.center().y() - 40, 80, 80),
                     T.Icons.MUSIC, 44, QColor(255, 255, 255, 60))


# ------------------------------------------------------------------ 频谱
class Spectrum(QWidget):
    def __init__(self, parent=None, bars: int = 56):
        super().__init__(parent)
        self.setFixedHeight(46)
        self._data = np.zeros(bars, dtype=np.float32)
        self._smooth = np.zeros(bars, dtype=np.float32)
        self._accent = QColor(T.ACCENT_FALLBACK)
        self._accent2 = QColor("#7CC4FF")
        self._active = False

    def set_accent(self, a: QColor, b: QColor):
        self._accent = QColor(a)
        self._accent2 = QColor(b)
        self.update()

    def set_active(self, active: bool):
        self._active = active

    def push(self, data) -> None:
        arr = np.asarray(data, dtype=np.float32)
        if arr.shape != self._smooth.shape:
            self._smooth = np.resize(arr, self._smooth.shape)
        else:
            # 上升快、下降慢
            self._smooth = np.maximum(arr, self._smooth * 0.82)
        self.update()

    def decay(self):
        self._smooth *= 0.90
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = len(self._smooth)
        if n == 0:
            return
        if float(np.max(self._smooth)) < 0.012:
            # 静音/暂停：一条极淡的基线，避免出现一排小点
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 16))
            p.drawRoundedRect(QRectF(0, self.height() / 2 - 0.5, self.width(), 1), 0.5, 0.5)
            return
        w = self.width() / n
        bw = max(1.5, w * 0.56)
        h = self.height() - 2
        g = QLinearGradient(0, h, 0, 0)
        g.setColorAt(0, QColor(self._accent.red(), self._accent.green(), self._accent.blue(), 110))
        g.setColorAt(1, QColor(self._accent2.red(), self._accent2.green(), self._accent2.blue(), 235))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        for i, v in enumerate(self._smooth):
            v = float(min(1.0, max(0.0, v)))
            bh = max(2.0, v * h)
            x = i * w + (w - bw) / 2
            p.drawRoundedRect(QRectF(x, h - bh, bw, bh), bw / 2, bw / 2)
