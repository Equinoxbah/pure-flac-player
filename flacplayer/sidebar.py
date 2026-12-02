"""侧边栏：搜索框、视图切换（曲库/队列）、操作按钮。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextOption
from PySide6.QtWidgets import QLineEdit, QWidget

from . import theme as T


class SearchBox(QLineEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPlaceholderText("搜索标题、艺术家、专辑")
        self.setFixedHeight(36)
        self.setFont(T.ui_font(12))
        self.setClearButtonEnabled(True)
        self.setStyleSheet("""
            QLineEdit {
                background: rgba(255,255,255,0.055);
                border: 1px solid rgba(255,255,255,0.09);
                border-radius: 10px;
                padding-left: 34px;
                padding-right: 8px;
                color: #E3EBF6;
                selection-background-color: rgba(90,170,255,0.35);
            }
            QLineEdit:focus {
                border: 1px solid rgba(120,190,255,0.55);
                background: rgba(255,255,255,0.085);
            }
        """)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.text():
            T.draw_glyph(p, QRectF(11, 0, 20, self.height()), T.Icons.SEARCH, 13, QColor(T.TEXT_MUTE))


class NavItem(QWidget):
    clicked = Signal(str)

    def __init__(self, key: str, glyph: str, label: str, parent=None):
        super().__init__(parent)
        self._key = key
        self._glyph = glyph
        self._label = label
        self._active = False
        self._hover = False
        self._accent = QColor(T.ACCENT_FALLBACK)
        self.setFixedSize(92, 40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_active(self, on: bool):
        self._active = on
        self.update()

    def set_accent(self, c: QColor):
        self._accent = QColor(c)
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self._key)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0, 2, 0, -2)
        if self._active:
            bg = QColor(self._accent)
            bg.setAlpha(46)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(r, 9, 9)
            p.setBrush(QColor(self._accent))
            p.drawRoundedRect(QRectF(r.left(), r.center().y() - 9, 3, 18), 1.5, 1.5)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 12))
            p.drawRoundedRect(r, 9, 9)
        col = QColor(T.TEXT) if self._active else QColor(T.TEXT_DIM)
        T.draw_glyph(p, QRectF(r.left() + 14, r.top(), 20, r.height()), self._glyph, 13, col)
        p.setFont(T.ui_font(12, 600 if self._active else 400))
        p.setPen(col)
        p.drawText(QRectF(r.left() + 38, r.top(), r.width() - 44, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._label)
