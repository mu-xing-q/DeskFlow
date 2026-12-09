from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _lines(painter: QPainter, points: tuple) -> None:
    path = QPainterPath(QPointF(*points[0]))
    for point in points[1:]:
        path.lineTo(*point)
    painter.drawPath(path)


def draw_icon(painter: QPainter, name: str) -> None:
    if name == "home":
        for x in (3, 13):
            for y in (3, 13):
                painter.drawRoundedRect(QRectF(x, y, 8, 8), 1.5, 1.5)
    elif name in ("monitor", "processes"):
        painter.drawRoundedRect(QRectF(2.5, 4, 19, 14), 2, 2)
        painter.drawLine(8, 21, 16, 21)
        if name == "monitor":
            _lines(painter, ((5, 12), (8, 12), (10, 8), (13, 15), (15, 11), (19, 11)))
        else:
            for x, y in ((7, 11), (12, 8), (17, 10)):
                painter.drawLine(x, y, x, 15)
    elif name == "tasks":
        painter.drawRoundedRect(QRectF(4, 4, 16, 16), 3, 3)
        _lines(painter, ((8, 12), (11, 15), (16, 9)))
    elif name == "notes":
        painter.drawRoundedRect(QRectF(5, 3, 14, 18), 2, 2)
        painter.drawLine(8, 8, 16, 8)
        painter.drawLine(8, 12, 16, 12)
        painter.drawLine(8, 16, 13, 16)
    elif name == "snippets":
        painter.drawRoundedRect(QRectF(5, 5, 14, 16), 2, 2)
        painter.drawRoundedRect(QRectF(8.5, 2.5, 7, 4), 1.3, 1.3)
        painter.drawLine(8.5, 11, 15.5, 11)
        painter.drawLine(8.5, 15, 13.5, 15)
    elif name == "vault":
        painter.drawRoundedRect(QRectF(4, 10, 16, 11), 2, 2)
        painter.drawArc(QRectF(8, 3, 8, 11), 0, 180 * 16)
        painter.drawLine(8, 8, 8, 10)
        painter.drawLine(16, 8, 16, 10)
        painter.drawLine(12, 14, 12, 17)
    elif name == "launcher":
        painter.drawRoundedRect(QRectF(3, 7, 18, 14), 2, 2)
        _lines(painter, ((8, 7), (8, 3.5), (16, 3.5), (16, 7)))
        painter.drawLine(3, 12, 21, 12)
        painter.drawLine(10, 13, 14, 13)
    elif name == "settings":
        for x, y in ((5, 9), (12, 15), (19, 7)):
            painter.drawLine(x, 3, x, y - 2)
            painter.drawLine(x, y + 2, x, 21)
            painter.drawLine(x - 2, y, x + 2, y)
    elif name in ("cpu", "memory"):
        painter.drawRoundedRect(QRectF(5, 5, 14, 14), 2, 2)
        for offset in (8, 12, 16):
            painter.drawLine(offset, 2, offset, 5)
            painter.drawLine(offset, 19, offset, 22)
        if name == "cpu":
            painter.drawRoundedRect(QRectF(9, 9, 6, 6), 1, 1)
            painter.drawLine(2, 12, 5, 12)
            painter.drawLine(19, 12, 22, 12)
        else:
            for x in (9, 12, 15):
                painter.drawLine(x, 10, x, 14)
    elif name == "disk":
        painter.drawRoundedRect(QRectF(3, 5, 18, 14), 2, 2)
        painter.drawLine(3, 13, 21, 13)
        painter.drawPoint(7, 16)
        painter.drawLine(11, 16, 17, 16)
    elif name == "arrow":
        _lines(painter, ((9, 6), (15, 12), (9, 18)))
    elif name == "search":
        painter.drawEllipse(QRectF(4, 4, 11, 11))
        painter.drawLine(13, 13, 20, 20)
    elif name == "clock":
        painter.drawEllipse(QRectF(3, 3, 18, 18))
        _lines(painter, ((12, 7), (12, 12), (15, 14)))
    elif name == "brand":
        _lines(painter, ((4, 9), (9, 9), (12, 5), (20, 5)))
        _lines(painter, ((4, 15), (9, 15), (12, 11), (20, 11)))
        painter.drawLine(4, 20, 14, 20)


def rounded_pen(color: QColor, width: float) -> QPen:
    pen = QPen(color)
    pen.setWidthF(width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def icon(name: str, color: str, size: int = 24, background: str | None = None) -> QIcon:
    result = QIcon()
    for scale in (1, 2):
        pixmap = QPixmap(size * scale, size * scale)
        pixmap.setDevicePixelRatio(scale)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(size / 24, size / 24)
        if background:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(background))
            painter.drawRoundedRect(QRectF(0, 0, 24, 24), 5, 5)
            painter.translate(2.5, 2.5)
            painter.scale(19 / 24, 19 / 24)
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(rounded_pen(QColor(color), 1.7))
        draw_icon(painter, name)
        painter.end()
        result.addPixmap(pixmap)
    return result
