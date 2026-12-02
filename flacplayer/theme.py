"""配色、字体与绘制辅助。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontDatabase, QImage, QLinearGradient,
                           QPainter, QPainterPath, QPixmap, QRadialGradient)

# ---------------------------------------------------------------- 基础配色
BG_TOP = QColor("#0D1119")
BG_BOTTOM = QColor("#070A0F")
TEXT = QColor("#E9EFF8")
TEXT_SOFT = QColor("#C3CEDF")
TEXT_DIM = QColor("#93A1B7")
TEXT_MUTE = QColor("#63708A")
LINE = QColor(255, 255, 255, 20)
SURFACE = QColor(255, 255, 255, 10)
SURFACE_HOVER = QColor(255, 255, 255, 18)
ACCENT_FALLBACK = QColor("#4EA1FF")

UI_FAMILY = "Microsoft YaHei UI"
NUM_FAMILY = "Cascadia Mono"
ICON_FAMILY = "Segoe Fluent Icons"


def has_family(name: str) -> bool:
    try:
        return name in QFontDatabase.families()
    except Exception:
        return False


def ui_font(size: int, weight: int = 400) -> QFont:
    f = QFont(UI_FAMILY)
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    f.setStyleStrategy(QFont.StyleStrategy.PreferAntialias)
    return f


def num_font(size: int, weight: int = 400) -> QFont:
    f = QFont(NUM_FAMILY if has_family(NUM_FAMILY) else "Consolas")
    f.setPixelSize(size)
    f.setWeight(QFont.Weight(weight))
    return f


def icon_font(size: int) -> QFont:
    f = QFont(ICON_FAMILY)
    f.setPixelSize(size)
    return f


# ---------------------------------------------------------------- 图标码位
class Icons:
    PLAY = "\ue768"
    PAUSE = "\ue769"
    PREV = "\ue892"
    NEXT = "\ue893"
    VOLUME = "\ue767"
    MUTE = "\ue74f"
    REPEAT = "\ue8ee"
    REPEAT_ONE = "\ue8ed"
    SHUFFLE = "\ue8b1"
    SEARCH = "\ue721"
    ADD = "\ue710"
    FOLDER = "\ue8b7"
    MIN = "\ue921"
    MAX = "\ue922"
    RESTORE = "\ue923"
    CLOSE = "\ue8bb"
    MUSIC = "\ue8d6"
    TRASH = "\ue74d"
    INFO = "\ue946"
    SETTINGS = "\ue713"
    MORE = "\ue712"
    STAR = "\ue734"
    LIST = "\ue8fd"
    EXPAND = "\ue70d"
    LYRICS = "\ue8b9"
    EDIT = "\ue70f"
    SAVE = "\ue74e"
    SYNC = "\ue895"
    DESKTOP = "\ue7f4"


# ---------------------------------------------------------------- 绘制辅助
def rounded(rect: QRectF, radius: float) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(rect, radius, radius)
    return p


def fill_round(p: QPainter, rect: QRectF, radius: float, color: QColor) -> None:
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(rect, radius, radius)


def draw_glyph(p: QPainter, rect: QRectF, glyph: str, size: int, color: QColor) -> None:
    p.setFont(icon_font(size))
    p.setPen(color)
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, glyph)


def accent_pair(base: QColor) -> tuple[QColor, QColor]:
    """由主色派生出渐变对。"""
    a = QColor(base)
    h, s, v, _ = a.getHsvF()
    if h < 0:
        h = 0.58
    a = QColor.fromHsvF(h, min(0.85, max(0.45, s)), min(0.98, max(0.8, v)))
    b = QColor.fromHsvF((h + 0.075) % 1.0, min(0.9, max(0.5, s * 1.05)), min(0.95, max(0.72, v * 0.9)))
    return a, b


def dominant_color(pm: QPixmap | None, fallback: QColor = ACCENT_FALLBACK) -> QColor:
    """从封面里挑一个好看的强调色。"""
    if pm is None or pm.isNull():
        return QColor(fallback)
    try:
        img = pm.toImage().scaled(40, 40, Qt.AspectRatioMode.IgnoreAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
        img = img.convertToFormat(QImage.Format.Format_RGB32)
        import math

        sx = sy = 0.0
        weight = 0.0
        acc_r = acc_g = acc_b = 0.0
        for y in range(img.height()):
            for x in range(img.width()):
                c = img.pixelColor(x, y)
                h, s, v, _ = c.getHsvF()
                if h < 0:
                    continue
                w = (s ** 1.4) * (v ** 1.2)
                if w < 0.02:
                    continue
                ang = h * 2 * math.pi
                sx += math.cos(ang) * w
                sy += math.sin(ang) * w
                weight += w
                acc_r += c.redF() * w
                acc_g += c.greenF() * w
                acc_b += c.blueF() * w
        if weight < 1.0:
            return QColor(fallback)
        hue = (math.atan2(sy, sx) / (2 * math.pi)) % 1.0
        r, g, b = acc_r / weight, acc_g / weight, acc_b / weight
        probe = QColor.fromRgbF(r, g, b)
        _, s_avg, v_avg, _ = probe.getHsvF()
        if s_avg < 0.12:
            return QColor(fallback)
        sat = min(0.88, max(0.52, s_avg * 1.5))
        val = min(0.98, max(0.78, v_avg * 1.25))
        return QColor.fromHsvF(hue, sat, val)
    except Exception:
        return QColor(fallback)


def make_glow(p: QPainter, center: QPointF, radius: float, color: QColor, alpha: int = 46) -> None:
    g = QRadialGradient(center, radius)
    c0 = QColor(color)
    c0.setAlpha(alpha)
    c1 = QColor(color)
    c1.setAlpha(0)
    g.setColorAt(0.0, c0)
    g.setColorAt(0.55, QColor(color.red(), color.green(), color.blue(), int(alpha * 0.35)))
    g.setColorAt(1.0, c1)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawEllipse(center, radius, radius)


def hline(p: QPainter, x1: float, x2: float, y: float, color: QColor) -> None:
    p.setPen(color)
    p.drawLine(QPointF(x1, y), QPointF(x2, y))


def elide(p: QPainter, text: str, rect: QRectF, flags=Qt.AlignmentFlag.AlignVCenter) -> None:
    fm = p.fontMetrics()
    t = fm.elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width()))
    p.drawText(rect, flags, t)
