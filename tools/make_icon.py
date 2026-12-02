"""生成 exe 用的多尺寸 .ico。"""
import sys
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from PIL import Image, ImageDraw
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from flacplayer import theme as T

BUILD_DIR = os.path.join(ROOT, "build")


def build_pixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    rr = QRectF(pm.rect().adjusted(0, 0, -1, -1))
    g = QLinearGradient(rr.topLeft(), rr.bottomRight())
    g.setColorAt(0, QColor("#4A94FF"))
    g.setColorAt(1, QColor("#7B5CFF"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(rr, size * 0.22, size * 0.22)
    if size >= 24:
        p.setFont(T.icon_font(int(size * 0.56)))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(rr, Qt.AlignmentFlag.AlignCenter, T.Icons.MUSIC)
    p.end()
    return pm


def main():
    app = QApplication(sys.argv)
    os.makedirs(BUILD_DIR, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = []
    tmp_files = []
    for s in sizes:
        pm = build_pixmap(s)
        p = os.path.join(BUILD_DIR, f"_ico_{s}.png")
        tmp_files.append(p)
        pm.save(p)
        imgs.append(Image.open(p).convert("RGBA"))
    # 以最大尺寸为基准，其余作为多分辨率帧
    base = imgs[-1]
    base.save(os.path.join(BUILD_DIR, "app.ico"), format="ICO",
              sizes=[(im.width, im.height) for im in imgs],
              append_images=imgs[:-1])
    build_pixmap(256).save(os.path.join(BUILD_DIR, "app.png"))
    for f in tmp_files:
        try:
            os.remove(f)
        except OSError:
            pass
    print("多尺寸 ICO 完成")


if __name__ == "__main__":
    main()
