from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QRadialGradient

from app.ui.icons import rounded_pen


ART_WIDTH = 140
ART_HEIGHT = 116


def _curve(points: tuple, *, closed: bool = False) -> QPainterPath:
    path = QPainterPath(QPointF(*points[0]))
    for start, control, end in points[1:]:
        path.cubicTo(QPointF(*start), QPointF(*control), QPointF(*end))
    if closed:
        path.closeSubpath()
    return path


BODY = _curve((
    (21, 72),
    ((19, 49), (35, 29), (55, 25)),
    ((71, 21), (89, 27), (101, 44)),
    ((110, 53), (118, 62), (118, 73)),
    ((118, 92), (100, 101), (72, 101)),
    ((43, 102), (21, 94), (21, 72)),
), closed=True)
TAIL = _curve((
    (104, 69),
    ((110, 62), (121, 62), (128, 54)),
    ((132, 50), (137, 56), (134, 62)),
    ((132, 67), (128, 71), (123, 74)),
    ((132, 74), (137, 77), (134, 81)),
    ((131, 87), (115, 85), (106, 82)),
), closed=True)
LEFT_FLIPPER = _curve((
    (39, 76),
    ((32, 79), (20, 87), (14, 88)),
    ((8, 89), (8, 95), (15, 96)),
    ((29, 98), (40, 93), (45, 88)),
), closed=True)
RIGHT_FLIPPER = _curve((
    (94, 79),
    ((102, 80), (111, 87), (119, 88)),
    ((127, 89), (126, 95), (119, 96)),
    ((105, 97), (94, 91), (92, 87)),
), closed=True)
SMILE = _curve((
    (64, 70),
    ((63, 75), (59, 77), (56, 74)),
    ((59, 78), (63, 77), (64, 72)),
    ((65, 77), (69, 78), (72, 74)),
))


def paint_seal(painter: QPainter, *, blinking: bool, hovering: bool, dark: bool) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    outline = QColor("#304A64" if not dark else "#37516C")
    shadow = QColor("#192D43")
    painter.setPen(Qt.PenStyle.NoPen)
    for x, y, width, height, alpha in ((9, 95, 123, 15, 22), (21, 98, 99, 9, 24)):
        shadow.setAlpha(alpha)
        painter.setBrush(shadow)
        painter.drawEllipse(QRectF(x, y, width, height))

    painter.setPen(rounded_pen(outline, 2.4))
    painter.setBrush(QColor("#8BAFC2"))
    painter.drawPath(TAIL)
    body_color = QRadialGradient(QPointF(50, 49), 75)
    body_color.setColorAt(0, QColor("#F8FBFC"))
    body_color.setColorAt(.55, QColor("#DDEDFA"))
    body_color.setColorAt(1, QColor("#9FBDCF"))
    painter.setBrush(body_color)
    painter.drawPath(BODY)
    painter.setBrush(QColor("#D0E4ED"))
    painter.drawPath(LEFT_FLIPPER)
    painter.setBrush(QColor("#B9D5E3"))
    painter.drawPath(RIGHT_FLIPPER)

    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#F9FCFD"))
    painter.drawEllipse(QRectF(45, 61, 37, 24))
    painter.setBrush(QColor("#F2ADAF" if hovering else "#EFBDC0"))
    painter.drawEllipse(QRectF(32, 66, 13, 8))
    painter.drawEllipse(QRectF(83, 66, 13, 8))

    for x in (47, 81):
        if blinking:
            painter.setPen(rounded_pen(outline, 2.4))
            painter.drawLine(QPointF(x - 3, 60), QPointF(x + 3, 60))
            painter.setPen(Qt.PenStyle.NoPen)
        else:
            painter.setBrush(QColor("#263E55"))
            painter.drawEllipse(QRectF(x - 4, 54, 8, 11))
            painter.setBrush(QColor("#FAFDFE"))
            painter.drawEllipse(QRectF(x - 2, 55.5, 2.6, 2.7))

    painter.setBrush(QColor("#42637E"))
    painter.drawRoundedRect(QRectF(59.4, 65, 9.2, 5.5), 2.6, 2.6)
    painter.setPen(rounded_pen(outline, 1.4))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(SMILE)
    painter.setPen(Qt.PenStyle.NoPen)
    for x, y in ((94, 44), (101, 48), (96, 51), (103, 55), (109, 58)):
        painter.setBrush(QColor("#A5C3D2"))
        painter.drawEllipse(QRectF(x, y, 3.6, 2.7))


# The original sprite is drawn on a pixel grid, with transparent pixels marked by dots.
MUSHROOM_PIXELS = (
    ".................................",
    ".............kkkkkkk.............",
    "..........kkkrrrrrrrkkk..........",
    "........kkrrhoooohhrrrrkk........",
    ".......krhhoooohcwwcrrrrrk....n..",
    "......krhooohhhcwwwccrrrRRkk.nnn.",
    ".....krhoohhhhhccccccrorrRRRk.n..",
    "....krhoocchhrrrccccrrrrrrRRRk...",
    "...krhhhcwwwcrrrrrorrrrccRRRRk...",
    "...krhhhccccrrrrrrrrrrcwwcRRRRk..",
    "..krhhhhrccrrrrrrrrrrrcccccRRRRk.",
    "..krrrhrrrrrrrccrrrrrRRcccRhRRRk.",
    ".krrrrrrrrrRRRRcRRRRRRRRRRRRRRRk.",
    ".krrrRRRRRRRRRRRRRRRRRRRRRRRRRk..",
    "..kttnnnntnnntnnnntnnntntntttk...",
    "...ktttccncccnccccncccntnttk.....",
    "......ktttttttttttttttttk........",
    ".........kkkkkkkkkkkkkk..........",
    "...........kcccccccctk...........",
    "...........kccccccectk...........",
    "..........kcceccccectk...........",
    "..........kccecccccpptk..........",
    ".........kcppcceccecttk..........",
    "......G.ktcccccceeccttk......G...",
    "....GGG.ktcccccccccttttk...GGGG..",
    "..ggggggsktcwwwwwwctnntksgggggg..",
    "...sggggggskkkkkkkkkkkssgggggss..",
    ".....ssssssssssssssssssssssss....",
    ".................................",
)
MUSHROOM_PALETTE = {
    "k": "#522B3A", "r": "#D24049", "R": "#A92E42", "h": "#EF5B56",
    "o": "#FE826B", "w": "#FFF6D9", "c": "#FFE3B3", "t": "#C79570",
    "n": "#EAB579", "e": "#4C302B", "p": "#EF9F93", "g": "#557B49",
    "G": "#91AD5B", "s": "#38223127",
}


@lru_cache(maxsize=4)
def mushroom_frame(blinking: bool, hovering: bool) -> QImage:
    frame = QImage(len(MUSHROOM_PIXELS[0]), len(MUSHROOM_PIXELS), QImage.Format.Format_ARGB32)
    frame.fill(Qt.GlobalColor.transparent)
    palette = {key: QColor(value) for key, value in MUSHROOM_PALETTE.items()}
    for y, row in enumerate(MUSHROOM_PIXELS):
        for x, pixel in enumerate(row):
            if pixel != ".":
                frame.setPixelColor(x, y, palette[pixel])
    if blinking:
        frame.setPixelColor(13, 20, palette["c"])
        frame.setPixelColor(18, 19, palette["c"])
        frame.setPixelColor(14, 21, palette["e"])
        frame.setPixelColor(17, 20, palette["e"])
    if hovering:
        for x, y in ((11, 22), (12, 22), (19, 21), (20, 21)):
            frame.setPixelColor(x, y, QColor("#E78485"))
    return frame


def paint_mushroom(painter: QPainter, *, blinking: bool, hovering: bool) -> None:
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
    painter.drawImage(QRectF(12, 6, 116, 102), mushroom_frame(blinking, hovering))


def _wavy_sponge_body() -> QPainterPath:
    """绘制蓬松波浪边的小海绵主体轮廓。"""
    path = QPainterPath(QPointF(38, 17))
    # 顶边波浪
    for cx, cy, ex, ey in ((47, 11, 56, 16), (65, 11, 74, 16), (83, 11, 92, 16), (100, 12, 104, 21)):
        path.quadTo(QPointF(cx, cy), QPointF(ex, ey))
    # 右边波浪
    for cx, cy, ex, ey in ((110, 30, 104, 40), (110, 50, 103, 60), (109, 70, 102, 79)):
        path.quadTo(QPointF(cx, cy), QPointF(ex, ey))
    # 底边收口
    path.lineTo(QPointF(38, 79))
    # 左边波浪
    for cx, cy, ex, ey in ((31, 70, 37, 60), (30, 50, 36, 40), (30, 30, 36, 21)):
        path.quadTo(QPointF(cx, cy), QPointF(ex, ey))
    path.closeSubpath()
    return path


SPONGE_BODY = _wavy_sponge_body()


def paint_sponge(painter: QPainter, *, blinking: bool, hovering: bool, dark: bool) -> None:
    """绘制原创卡通风格「阳光小海绵」桌宠（泡泡宝）。"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    outline = QColor("#6A4518" if not dark else "#4D3110")

    # 柔和地面投影
    shadow = QColor("#2D4A5E" if not dark else "#0B1218")
    painter.setPen(Qt.PenStyle.NoPen)
    for x, y, w, h, alpha in ((26, 98, 88, 12, 22), (38, 101, 64, 7, 26)):
        shadow.setAlpha(alpha)
        painter.setBrush(shadow)
        painter.drawEllipse(QRectF(x, y, w, h))

    # 漂浮水蓝小泡泡
    for bx, by, br in ((20, 32, 6.0), (15, 48, 3.6), (120, 26, 5.2), (125, 42, 3.2)):
        painter.setBrush(QColor(156, 224, 255, 130))
        painter.setPen(rounded_pen(QColor("#52B3DE"), 1.2))
        painter.drawEllipse(QRectF(bx - br, by - br, br * 2, br * 2))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 210))
        painter.drawEllipse(QRectF(bx - br * 0.48, by - br * 0.52, br * 0.45, br * 0.45))

    # 小手臂（开心微抬）
    painter.setPen(rounded_pen(outline, 2.2))
    painter.setBrush(QColor("#FFE24A"))
    left_arm = QPainterPath(QPointF(34, 62))
    left_arm.quadTo(QPointF(21, 59 if hovering else 66), QPointF(19, 51 if hovering else 62))
    right_arm = QPainterPath(QPointF(106, 62))
    right_arm.quadTo(QPointF(119, 57 if hovering else 66), QPointF(121, 49 if hovering else 62))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(left_arm)
    painter.drawPath(right_arm)
    painter.setBrush(QColor("#FFE55C"))
    painter.drawEllipse(QRectF(15, 47 if hovering else 58, 7, 7))
    painter.drawEllipse(QRectF(118, 45 if hovering else 58, 7, 7))

    # 小腿与黑皮鞋
    for lx in (56, 84):
        painter.drawLine(QPointF(lx, 93), QPointF(lx, 100))
        painter.setBrush(QColor("#433022"))
        painter.drawRoundedRect(QRectF(lx - 6, 98, 12, 6), 3, 3)

    # 立体侧面阴影厚度
    side = QPainterPath(SPONGE_BODY)
    side.translate(5.5, 2.0)
    painter.setPen(rounded_pen(outline, 2.1))
    painter.setBrush(QColor("#E3B41C"))
    painter.drawPath(side)

    # 海绵暖黄渐变主体
    grad = QRadialGradient(QPointF(58, 36), 68)
    grad.setColorAt(0.0, QColor("#FFF491"))
    grad.setColorAt(0.55, QColor("#FFE14D"))
    grad.setColorAt(1.0, QColor("#F5C324"))
    painter.setBrush(grad)
    painter.drawPath(SPONGE_BODY)

    # 可爱海绵圆孔
    painter.setPen(Qt.PenStyle.NoPen)
    for px, py, pw, ph in (
        (43, 24, 7.2, 6.2), (91, 22, 6.5, 5.8), (41, 63, 5.2, 4.8),
        (93, 60, 6.4, 5.6), (49, 69, 3.8, 3.6), (86, 29, 3.6, 3.4),
    ):
        painter.setBrush(QColor("#DFB21A"))
        painter.drawEllipse(QRectF(px, py, pw, ph))

    # 白衬衫 + 棕短裤 + 小红领带
    painter.setPen(rounded_pen(outline, 2.0))
    painter.setBrush(QColor("#FFFDF8"))
    painter.drawRoundedRect(QRectF(37.5, 76, 65, 8.5), 2, 2)
    painter.setBrush(QColor("#9E6234"))
    painter.drawRoundedRect(QRectF(37.5, 83.5, 65, 10.5), 3, 3)
    # 裤带纹理
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#5C371B"))
    for bx in (44, 57, 76, 89):
        painter.drawRoundedRect(QRectF(bx, 86, 7.5, 2.6), 1.2, 1.2)
    # 小红领带
    tie = QPainterPath(QPointF(70, 77))
    tie.lineTo(QPointF(73.8, 84))
    tie.lineTo(QPointF(70, 88.5))
    tie.lineTo(QPointF(66.2, 84))
    tie.closeSubpath()
    painter.setPen(rounded_pen(outline, 1.3))
    painter.setBrush(QColor("#E34B4B"))
    painter.drawPath(tie)

    # 粉嫩小腮红
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#FF958A" if hovering else "#FFACA3"))
    painter.drawEllipse(QRectF(42, 50, 12, 7.5))
    painter.drawEllipse(QRectF(86, 50, 12, 7.5))

    # 眼睛（眨眼时弯成开心月牙）
    for ex in (58, 82):
        if blinking:
            painter.setPen(rounded_pen(outline, 2.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            arc = QPainterPath(QPointF(ex - 6.5, 44))
            arc.quadTo(QPointF(ex, 37.5), QPointF(ex + 6.5, 44))
            painter.drawPath(arc)
        else:
            # 睫毛
            painter.setPen(rounded_pen(outline, 1.5))
            for dx in (-4.5, 0, 4.5):
                painter.drawLine(QPointF(ex + dx, 31.5), QPointF(ex + dx * 1.3, 28))
            # 眼白
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QRectF(ex - 8.5, 33, 17, 17))
            # 海洋蓝虹膜
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#2EA3DB"))
            painter.drawEllipse(QRectF(ex - 4.7, 37, 9.4, 9.4))
            # 瞳孔
            painter.setBrush(QColor("#21262D"))
            painter.drawEllipse(QRectF(ex - 2.6, 39.1, 5.2, 5.2))
            # 高光
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QRectF(ex - 2.8, 37.5, 2.7, 2.7))

    # 圆圆小鼻子
    painter.setPen(rounded_pen(outline, 1.6))
    painter.setBrush(QColor("#FFE866"))
    painter.drawEllipse(QRectF(66.8, 46.5, 6.4, 5.6))

    # 开心笑嘴 + 两颗萌萌小门牙
    mouth = QPainterPath(QPointF(54, 56))
    mouth.quadTo(QPointF(70, 69 if hovering else 66), QPointF(86, 56))
    painter.setPen(rounded_pen(outline, 1.9))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(mouth)
    painter.setPen(rounded_pen(outline, 1.2))
    painter.setBrush(QColor("#FFFFFF"))
    painter.drawRoundedRect(QRectF(63.2, 59.5, 5.6, 5.8), 1.4, 1.4)
    painter.drawRoundedRect(QRectF(71.2, 59.5, 5.6, 5.8), 1.4, 1.4)

    painter.restore()
