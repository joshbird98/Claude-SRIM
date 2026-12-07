"""Small line icons drawn in code: crisp at any display scaling, no image files to ship."""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _icon(draw, color, size=18) -> QIcon:
    pm = QPixmap(size * 3, size * 3)
    pm.setDevicePixelRatio(3.0)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw(p, QColor(color), float(size))
    p.end()
    return QIcon(pm)


def _pen(c, w=1.6):
    pen = QPen(c, w)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def play(color) -> QIcon:
    def d(p, c, s):
        path = QPainterPath()
        path.moveTo(s * 0.30, s * 0.20)
        path.lineTo(s * 0.80, s * 0.50)
        path.lineTo(s * 0.30, s * 0.80)
        path.closeSubpath()
        p.setPen(_pen(c, 1.2))
        p.setBrush(c)
        p.drawPath(path)
    return _icon(d, color)


def stop(color) -> QIcon:
    def d(p, c, s):
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(QRectF(s * 0.25, s * 0.25, s * 0.5, s * 0.5), 2, 2)
    return _icon(d, color)


def gear(color) -> QIcon:
    def d(p, c, s):
        cx = cy = s / 2
        path = QPainterPath()
        teeth = 8
        for i in range(teeth * 2):
            a = math.pi * i / teeth
            r = s * (0.42 if i % 2 == 0 else 0.32)
            for da in (-0.17, 0.17):
                pt = QPointF(cx + r * math.cos(a + da), cy + r * math.sin(a + da))
                if i == 0 and da < 0:
                    path.moveTo(pt)
                else:
                    path.lineTo(pt)
        path.closeSubpath()
        p.setPen(_pen(c, 1.3))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.drawEllipse(QPointF(cx, cy), s * 0.12, s * 0.12)
    return _icon(d, color)


def folder(color) -> QIcon:
    def d(p, c, s):
        path = QPainterPath()
        path.moveTo(s * 0.12, s * 0.28)
        path.lineTo(s * 0.40, s * 0.28)
        path.lineTo(s * 0.48, s * 0.36)
        path.lineTo(s * 0.88, s * 0.36)
        path.lineTo(s * 0.88, s * 0.78)
        path.lineTo(s * 0.12, s * 0.78)
        path.closeSubpath()
        p.setPen(_pen(c, 1.4))
        p.drawPath(path)
    return _icon(d, color)


def chevron(color) -> QIcon:
    def d(p, c, s):
        p.setPen(_pen(c, 1.6))
        p.drawPolyline([QPointF(s * 0.30, s * 0.40), QPointF(s * 0.50, s * 0.60), QPointF(s * 0.70, s * 0.40)])
    return _icon(d, color, 14)


def document(color) -> QIcon:
    def d(p, c, s):
        p.setPen(_pen(c, 1.4))
        path = QPainterPath()
        path.moveTo(s * 0.25, s * 0.12)
        path.lineTo(s * 0.60, s * 0.12)
        path.lineTo(s * 0.78, s * 0.30)
        path.lineTo(s * 0.78, s * 0.88)
        path.lineTo(s * 0.25, s * 0.88)
        path.closeSubpath()
        p.drawPath(path)
        for y in (0.45, 0.60, 0.75):
            p.drawLine(QPointF(s * 0.36, s * y), QPointF(s * 0.67, s * y))
    return _icon(d, color)


def export(color) -> QIcon:
    def d(p, c, s):
        p.setPen(_pen(c, 1.5))
        p.drawLine(QPointF(s * 0.5, s * 0.62), QPointF(s * 0.5, s * 0.14))
        p.drawPolyline([QPointF(s * 0.32, s * 0.32), QPointF(s * 0.5, s * 0.14), QPointF(s * 0.68, s * 0.32)])
        p.drawPolyline([QPointF(s * 0.2, s * 0.55), QPointF(s * 0.2, s * 0.86), QPointF(s * 0.8, s * 0.86),
                        QPointF(s * 0.8, s * 0.55)])
    return _icon(d, color)


def save(color) -> QIcon:
    def d(p, c, s):
        p.setPen(_pen(c, 1.4))
        p.drawRoundedRect(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68), 2, 2)
        p.drawRect(QRectF(s * 0.32, s * 0.16, s * 0.34, s * 0.22))
        p.drawRect(QRectF(s * 0.30, s * 0.54, s * 0.40, s * 0.30))
    return _icon(d, color)


# ---------------------------------------------------------------------- page icons (two colours: off, on)
def _pixmap(draw, color, size) -> QPixmap:
    pm = QPixmap(size * 3, size * 3)
    pm.setDevicePixelRatio(3.0)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    draw(p, QColor(color), float(size))
    p.end()
    return pm


def two_state(draw, off, on, size=22) -> QIcon:
    """An icon drawn in one colour normally and another when its button is checked."""
    ic = QIcon()
    for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
        ic.addPixmap(_pixmap(draw, off, size), mode, QIcon.State.Off)
        ic.addPixmap(_pixmap(draw, on, size), mode, QIcon.State.On)
    return ic


def draw_results(p, c, s):
    """An ion distribution: axes and a peak."""
    p.setPen(_pen(c, 1.5))
    p.drawLine(QPointF(s * 0.14, s * 0.16), QPointF(s * 0.14, s * 0.84))
    p.drawLine(QPointF(s * 0.14, s * 0.84), QPointF(s * 0.88, s * 0.84))
    path = QPainterPath(QPointF(s * 0.18, s * 0.80))
    for i in range(1, 41):
        x = 0.18 + 0.68 * i / 40
        y = 0.80 - 0.56 * math.exp(-((x - 0.47) / 0.13) ** 2)
        path.lineTo(QPointF(s * x, s * y))
    p.setPen(_pen(c, 1.8))
    p.drawPath(path)


def draw_batch(p, c, s):
    """A sweep: points on a rising line."""
    p.setPen(_pen(c, 1.5))
    p.drawLine(QPointF(s * 0.14, s * 0.84), QPointF(s * 0.88, s * 0.84))
    pts = [(0.22, 0.70), (0.40, 0.58), (0.58, 0.42), (0.78, 0.22)]
    p.setPen(_pen(c, 1.4))
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        p.drawLine(QPointF(s * x0, s * y0), QPointF(s * x1, s * y1))
    p.setBrush(c)
    for x, y in pts:
        p.drawEllipse(QPointF(s * x, s * y), s * 0.07, s * 0.07)


def draw_stopping(p, c, s):
    """dE/dx against energy: up and over."""
    p.setPen(_pen(c, 1.5))
    p.drawLine(QPointF(s * 0.14, s * 0.16), QPointF(s * 0.14, s * 0.84))
    p.drawLine(QPointF(s * 0.14, s * 0.84), QPointF(s * 0.88, s * 0.84))
    path = QPainterPath(QPointF(s * 0.18, s * 0.74))
    path.cubicTo(QPointF(s * 0.36, s * 0.18), QPointF(s * 0.55, s * 0.20), QPointF(s * 0.86, s * 0.58))
    p.setPen(_pen(c, 1.8))
    p.drawPath(path)


def draw_library(p, c, s):
    """Books on a shelf."""
    p.setPen(_pen(c, 1.5))
    p.drawRoundedRect(QRectF(s * 0.16, s * 0.22, s * 0.16, s * 0.62), 1.5, 1.5)
    p.drawRoundedRect(QRectF(s * 0.36, s * 0.14, s * 0.16, s * 0.70), 1.5, 1.5)
    p.save()
    p.translate(s * 0.62, s * 0.84)
    p.rotate(-14)
    p.drawRoundedRect(QRectF(0, -s * 0.64, s * 0.16, s * 0.64), 1.5, 1.5)
    p.restore()
    p.drawLine(QPointF(s * 0.10, s * 0.86), QPointF(s * 0.90, s * 0.86))


def draw_log(p, c, s):
    """Lines of text."""
    p.setPen(_pen(c, 1.6))
    for i, w in enumerate((0.62, 0.48, 0.66, 0.40)):
        y = s * (0.24 + 0.18 * i)
        p.drawLine(QPointF(s * 0.18, y), QPointF(s * (0.18 + w), y))
