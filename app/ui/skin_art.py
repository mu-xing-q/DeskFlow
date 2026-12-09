"""全站沉浸式卡通主题插画库（森林小红菇 & 海绵海底，纯 QPainter 高分屏矢量/像素绘制）。"""

from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QWidget

from app.ui.icons import rounded_pen
from app.ui.pet_art import ART_HEIGHT, ART_WIDTH, paint_mushroom, paint_sponge
from app.ui.theme import LIGHT, Theme


# ── 基础可爱贴纸原语 ──────────────────────────────────────────

def draw_sparkle(painter: QPainter, cx: float, cy: float, r: float, color: QColor) -> None:
    path = QPainterPath(QPointF(cx, cy - r))
    inner = r * 0.28
    for px, py in (
        (cx + inner, cy - inner), (cx + r, cy), (cx + inner, cy + inner),
        (cx, cy + r), (cx - inner, cy + inner), (cx - r, cy), (cx - inner, cy - inner),
    ):
        path.lineTo(QPointF(px, py))
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)


def draw_sky_flower(painter: QPainter, cx: float, cy: float, r: float, color: QColor, alpha: int = 72) -> None:
    """经典海底天空花朵剪影（复古 5 瓣圆花）。"""
    painter.save()
    c = QColor(color)
    c.setAlpha(alpha)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(c)
    for i in range(5):
        ang = i * 2 * pi / 5 - pi / 2
        px = cx + cos(ang) * r * 0.62
        py = cy + sin(ang) * r * 0.62
        painter.drawEllipse(QRectF(px - r * 0.48, py - r * 0.48, r * 0.96, r * 0.96))
    hole = QColor("#FFFCE8")
    hole.setAlpha(min(200, alpha + 35))
    painter.setBrush(hole)
    painter.drawEllipse(QRectF(cx - r * 0.25, cy - r * 0.25, r * 0.5, r * 0.5))
    painter.restore()


def draw_bubble(painter: QPainter, cx: float, cy: float, r: float, dark: bool = False, alpha: int = 125) -> None:
    """半透明水彩泡泡（带白色月牙高光）。"""
    painter.save()
    fill = QColor("#A5E4FF" if not dark else "#3C87AA")
    fill.setAlpha(alpha)
    stroke = QColor("#45ADD9" if not dark else "#62BEE5")
    stroke.setAlpha(min(220, alpha + 70))
    painter.setBrush(fill)
    painter.setPen(QPen(stroke, max(0.9, r * 0.12)))
    painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
    painter.setPen(Qt.PenStyle.NoPen)
    hi = QColor(255, 255, 255, min(230, alpha + 90))
    painter.setBrush(hi)
    painter.drawEllipse(QRectF(cx - r * 0.52, cy - r * 0.52, r * 0.42, r * 0.34))
    painter.restore()


def draw_pineapple_house(painter: QPainter, x: float, y: float, size: float, dark: bool = False) -> None:
    """手绘卡通海底大菠萝屋。"""
    painter.save()
    painter.translate(x, y)
    s = size / 100.0
    painter.scale(s, s)
    outline = QColor("#6C4217" if not dark else "#45290E")

    # 顶部锯齿绿叶冠
    painter.setPen(rounded_pen(QColor("#2E6B30" if not dark else "#1F4B21"), 2.4))
    leaves = (
        ((50, 32), (30, 6), (18, 22), (38, 34)),
        ((50, 32), (70, 6), (82, 22), (62, 34)),
        ((50, 31), (36, 2), (50, 0), (64, 2)),
        ((50, 32), (24, 18), (12, 34), (36, 37)),
        ((50, 32), (76, 18), (88, 34), (64, 37)),
    )
    for idx, pts in enumerate(leaves):
        path = QPainterPath(QPointF(*pts[0]))
        path.cubicTo(QPointF(*pts[1]), QPointF(*pts[2]), QPointF(*pts[3]))
        path.closeSubpath()
        painter.setBrush(QColor("#4FB34E" if idx % 2 == 0 else "#67C95B"))
        painter.drawPath(path)

    # 烟囱
    painter.setPen(rounded_pen(outline, 2.2))
    painter.setBrush(QColor("#6E97B3"))
    chimney = QPainterPath(QPointF(74, 48))
    chimney.lineTo(QPointF(88, 48))
    chimney.lineTo(QPointF(88, 34))
    chimney.lineTo(QPointF(94, 34))
    chimney.lineTo(QPointF(94, 54))
    chimney.lineTo(QPointF(74, 54))
    chimney.closeSubpath()
    painter.drawPath(chimney)

    # 菠萝屋身
    body_rect = QRectF(21, 30, 58, 66)
    grad = QRadialGradient(QPointF(42, 48), 52)
    grad.setColorAt(0.0, QColor("#FFBA3B"))
    grad.setColorAt(0.65, QColor("#F5941D"))
    grad.setColorAt(1.0, QColor("#DB7214"))
    painter.setPen(rounded_pen(outline, 2.6))
    painter.setBrush(grad)
    painter.drawRoundedRect(body_rect, 27, 30)

    # 菱格纹理（裁剪在屋身内）
    painter.save()
    clip = QPainterPath()
    clip.addRoundedRect(body_rect.adjusted(2, 2, -2, -2), 25, 28)
    painter.setClipPath(clip)
    painter.setPen(QPen(QColor(168, 76, 14, 95), 1.6))
    for offset in range(-50, 120, 16):
        painter.drawLine(QPointF(offset, 28), QPointF(offset + 52, 98))
        painter.drawLine(QPointF(offset + 52, 28), QPointF(offset, 98))
    painter.restore()

    # 两扇圆形舷窗
    for wx, wy in ((36, 52), (64, 62)):
        painter.setPen(rounded_pen(outline, 1.9))
        painter.setBrush(QColor("#759BB5"))
        painter.drawEllipse(QRectF(wx - 7.5, wy - 7.5, 15, 15))
        painter.setBrush(QColor("#B7E8FF"))
        painter.drawEllipse(QRectF(wx - 4.7, wy - 4.7, 9.4, 9.4))

    # 拱形铁门
    door = QPainterPath(QPointF(41, 95))
    door.lineTo(QPointF(41, 77))
    door.quadTo(QPointF(50, 65), QPointF(59, 77))
    door.lineTo(QPointF(59, 95))
    door.closeSubpath()
    painter.setPen(rounded_pen(outline, 2.0))
    painter.setBrush(QColor("#6E97B3"))
    painter.drawPath(door)
    painter.setBrush(QColor("#FFE566"))
    painter.drawEllipse(QRectF(52, 82, 4, 4))
    painter.restore()


def draw_pink_starfish(painter: QPainter, x: float, y: float, size: float, dark: bool = False) -> None:
    """手绘可爱微笑粉红小海星（星星宝）。"""
    painter.save()
    painter.translate(x, y)
    s = size / 80.0
    painter.scale(s, s)
    outline = QColor("#7D3540" if not dark else "#56232B")

    # 圆润五角海星
    path = QPainterPath()
    pts = []
    for i in range(10):
        ang = i * pi / 5 - pi / 2
        rad = 34 if i % 2 == 0 else 16.5
        pts.append(QPointF(40 + cos(ang) * rad, 42 + sin(ang) * rad))
    path.moveTo((pts[-1] + pts[0]) / 2)
    for i in range(10):
        curr = pts[i]
        nxt = pts[(i + 1) % 10]
        path.quadTo(curr, (curr + nxt) / 2)
    path.closeSubpath()

    grad = QRadialGradient(QPointF(34, 34), 38)
    grad.setColorAt(0.0, QColor("#FFB5B8"))
    grad.setColorAt(0.7, QColor("#FF8E95"))
    grad.setColorAt(1.0, QColor("#EC727C"))
    painter.setPen(rounded_pen(outline, 2.4))
    painter.setBrush(grad)
    painter.drawPath(path)

    # 绿色小花短裤点缀
    painter.setPen(rounded_pen(QColor("#3E702E"), 1.6))
    painter.setBrush(QColor("#8CD957"))
    painter.drawRoundedRect(QRectF(27, 51, 26, 10), 4, 4)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#9D6BFF"))
    painter.drawEllipse(QRectF(31, 53.5, 4.5, 4.5))
    painter.drawEllipse(QRectF(44, 54, 4.2, 4.2))

    # 眼睛与憨憨笑脸
    for ex in (34, 46):
        painter.setPen(rounded_pen(outline, 1.5))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(ex - 4.2, 31, 8.4, 9.6))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2A2226"))
        painter.drawEllipse(QRectF(ex - 1.9, 34.2, 3.8, 4.2))
    smile = QPainterPath(QPointF(33, 43.5))
    smile.quadTo(QPointF(40, 49.5), QPointF(47, 43.5))
    painter.setPen(rounded_pen(outline, 1.9))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(smile)
    painter.restore()


def draw_jellyfish(painter: QPainter, x: float, y: float, size: float) -> None:
    """手绘粉紫透明小水母。"""
    painter.save()
    painter.translate(x, y)
    s = size / 48.0
    painter.scale(s, s)
    stroke = QColor("#B4477A")
    # 触须
    painter.setPen(rounded_pen(QColor("#E37AAE"), 2.0))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for tx in (15, 21, 27, 33):
        t = QPainterPath(QPointF(tx, 25))
        t.quadTo(QPointF(tx - 3, 33), QPointF(tx + 2, 42))
        painter.drawPath(t)
    # 伞盖
    dome = QPainterPath(QPointF(10, 25))
    dome.cubicTo(QPointF(8, 7), QPointF(40, 7), QPointF(38, 25))
    dome.quadTo(QPointF(31, 29), QPointF(24, 25))
    dome.quadTo(QPointF(17, 29), QPointF(10, 25))
    dome.closeSubpath()
    painter.setPen(rounded_pen(stroke, 1.9))
    painter.setBrush(QColor(255, 155, 202, 220))
    painter.drawPath(dome)
    # 斑点
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#D94C8F"))
    painter.drawEllipse(QRectF(16, 13, 5, 4.2))
    painter.drawEllipse(QRectF(27, 15, 4.2, 3.6))
    painter.drawEllipse(QRectF(21, 19, 3.2, 2.8))
    painter.restore()


def draw_mini_burger(painter: QPainter, x: float, y: float, size: float) -> None:
    """海底风味可爱小汉堡贴纸。"""
    painter.save()
    painter.translate(x, y)
    s = size / 44.0
    painter.scale(s, s)
    ol = QColor("#6A4018")
    painter.setPen(rounded_pen(ol, 1.8))
    # 下层包
    painter.setBrush(QColor("#F2B957"))
    painter.drawRoundedRect(QRectF(7, 29, 30, 8), 4, 4)
    # 肉饼
    painter.setBrush(QColor("#99522B"))
    painter.drawRoundedRect(QRectF(6, 23, 32, 7), 3.5, 3.5)
    # 生菜波浪
    painter.setBrush(QColor("#62C455"))
    painter.drawRoundedRect(QRectF(5, 19, 34, 5), 2.5, 2.5)
    # 番茄芝士
    painter.setBrush(QColor("#FFE047"))
    painter.drawRoundedRect(QRectF(8, 16, 28, 4), 2, 2)
    # 上层芝麻圆包
    top = QPainterPath(QPointF(7, 17))
    top.cubicTo(QPointF(7, 3), QPointF(37, 3), QPointF(37, 17))
    top.closeSubpath()
    painter.setBrush(QColor("#F6C364"))
    painter.drawPath(top)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#FFF6D6"))
    for sx, sy in ((15, 10), (22, 8), (28, 11), (19, 13)):
        painter.drawEllipse(QRectF(sx, sy, 2.6, 1.8))
    painter.restore()


def draw_mini_mushroom(painter: QPainter, x: float, y: float, size: float, cap_hex: str = "#DF4B52") -> None:
    """手绘 Q 萌矢量小蘑菇（搭配像素小红菇形成大小呼应）。"""
    painter.save()
    painter.translate(x, y)
    s = size / 48.0
    painter.scale(s, s)
    ol = QColor("#542C39")
    # 菌柄
    painter.setPen(rounded_pen(ol, 2.1))
    painter.setBrush(QColor("#FFE8C2"))
    painter.drawRoundedRect(QRectF(17, 24, 14, 17), 6, 6)
    # 菌盖
    cap = QPainterPath(QPointF(6, 26))
    cap.cubicTo(QPointF(5, 6), QPointF(43, 6), QPointF(42, 26))
    cap.quadTo(QPointF(24, 31), QPointF(6, 26))
    cap.closeSubpath()
    painter.setBrush(QColor(cap_hex))
    painter.drawPath(cap)
    # 白波点
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#FFF6DC"))
    painter.drawEllipse(QRectF(13, 13, 7, 6))
    painter.drawEllipse(QRectF(26, 11, 6, 5.2))
    painter.drawEllipse(QRectF(31, 19, 4.5, 4))
    # 萌萌小眼睛 + 腮红
    painter.setBrush(QColor("#4C2D2B"))
    painter.drawEllipse(QRectF(20.2, 31, 2.3, 2.8))
    painter.drawEllipse(QRectF(25.5, 31, 2.3, 2.8))
    painter.setBrush(QColor("#F39D96"))
    painter.drawEllipse(QRectF(17.6, 33.8, 3.1, 2.0))
    painter.drawEllipse(QRectF(27.3, 33.8, 3.1, 2.0))
    painter.restore()


def draw_daisy(painter: QPainter, cx: float, cy: float, r: float, alpha: int = 230) -> None:
    """森林小雏菊。"""
    painter.save()
    petal = QColor(255, 252, 242, alpha)
    painter.setPen(QPen(QColor(218, 198, 172, min(180, alpha)), 0.9))
    painter.setBrush(petal)
    for i in range(6):
        ang = i * pi / 3
        px = cx + cos(ang) * r * 0.62
        py = cy + sin(ang) * r * 0.62
        painter.drawEllipse(QRectF(px - r * 0.36, py - r * 0.36, r * 0.72, r * 0.72))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(242, 187, 74, alpha))
    painter.drawEllipse(QRectF(cx - r * 0.34, cy - r * 0.34, r * 0.68, r * 0.68))
    painter.restore()


def draw_clover(painter: QPainter, cx: float, cy: float, r: float, alpha: int = 190) -> None:
    """幸运三叶草 / 四叶草。"""
    painter.save()
    c = QColor("#74AD5F")
    c.setAlpha(alpha)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(c)
    for i in range(4):
        ang = i * pi / 2 + pi / 4
        px = cx + cos(ang) * r * 0.48
        py = cy + sin(ang) * r * 0.48
        painter.drawEllipse(QRectF(px - r * 0.42, py - r * 0.42, r * 0.84, r * 0.84))
    painter.setPen(rounded_pen(QColor(82, 128, 66, alpha), 1.6))
    painter.drawLine(QPointF(cx, cy + r * 0.3), QPointF(cx - r * 0.2, cy + r * 1.15))
    painter.restore()


def draw_acorn(painter: QPainter, x: float, y: float, size: float) -> None:
    """森林小橡果。"""
    painter.save()
    painter.translate(x, y)
    s = size / 40.0
    painter.scale(s, s)
    ol = QColor("#563522")
    painter.setPen(rounded_pen(ol, 2.0))
    painter.setBrush(QColor("#D99B58"))
    painter.drawEllipse(QRectF(10, 15, 20, 19))
    cap = QPainterPath(QPointF(7, 19))
    cap.cubicTo(QPointF(7, 7), QPointF(33, 7), QPointF(33, 19))
    cap.closeSubpath()
    painter.setBrush(QColor("#8C5432"))
    painter.drawPath(cap)
    painter.drawLine(QPointF(20, 9), QPointF(22, 4))
    painter.restore()


# ── 全站场景组件 ──────────────────────────────────────────────

def paint_canvas_backdrop(painter: QPainter, rect: QRectF, theme: Theme) -> None:
    """在主画布底层绘制低干扰、高辨识度的沉浸式主题背景。"""
    w, h = rect.width(), rect.height()
    if w <= 0 or h <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    if theme.key == "sponge":
        # 柔光海底渐变背景
        grad = QLinearGradient(0, 0, w, h)
        if not theme.is_dark:
            grad.setColorAt(0.0, QColor("#FFFCE6"))
            grad.setColorAt(0.52, QColor("#F5FCFF"))
            grad.setColorAt(1.0, QColor("#E4F6FF"))
        else:
            grad.setColorAt(0.0, QColor("#1C180E"))
            grad.setColorAt(0.6, QColor("#12212B"))
            grad.setColorAt(1.0, QColor("#102530"))
        painter.fillRect(rect, grad)

        # 经典海底天空花朵
        fa = 58 if not theme.is_dark else 30
        for fx, fy, fr, hx in (
            (w * 0.14, 72, 34, "#7ED3F7"),
            (w * 0.56, 46, 26, "#FFB3C6"),
            (w * 0.88, 110, 42, "#B9E38C"),
            (w * 0.93, h * 0.56, 36, "#C5B4FF"),
            (w * 0.06, h * 0.64, 30, "#FFE066"),
            (w * 0.72, h * 0.88, 32, "#7ED3F7"),
        ):
            draw_sky_flower(painter, fx, fy, fr, QColor(hx), alpha=fa)

        # 底部柔和沙滩波浪
        sand = QPainterPath(QPointF(0, h - 22))
        sand.quadTo(QPointF(w * 0.28, h - 54), QPointF(w * 0.56, h - 26))
        sand.quadTo(QPointF(w * 0.82, h - 4), QPointF(w, h - 34))
        sand.lineTo(QPointF(w, h))
        sand.lineTo(QPointF(0, h))
        sand.closeSubpath()
        sc = QColor("#FDE9A6" if not theme.is_dark else "#2B2514")
        sc.setAlpha(125 if not theme.is_dark else 110)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sc)
        painter.drawPath(sand)

        # 散布的漂浮透明泡泡
        ba = 82 if not theme.is_dark else 42
        for bx, by, br in (
            (36, 140, 10), (w - 42, 230, 13), (w - 26, 260, 7),
            (w * 0.42, h - 26, 9), (w - 110, h - 46, 11), (86, h - 34, 8),
        ):
            draw_bubble(painter, bx, by, br, dark=theme.is_dark, alpha=ba)

        # 右下角淡淡的海底小水母 & 菠萝屋剪影
        painter.setOpacity(0.28 if not theme.is_dark else 0.18)
        draw_jellyfish(painter, w - 74, h * 0.34, 44)
        draw_pineapple_house(painter, w - 108, h - 106, 92, dark=theme.is_dark)
        draw_pink_starfish(painter, 18, h - 68, 56, dark=theme.is_dark)

    elif theme.key == "mushroom":
        grad = QLinearGradient(0, 0, w, h)
        if not theme.is_dark:
            grad.setColorAt(0.0, QColor("#FBF4E9"))
            grad.setColorAt(0.55, QColor("#FDF6EE"))
            grad.setColorAt(1.0, QColor("#EFF6E8"))
        else:
            grad.setColorAt(0.0, QColor("#1C1416"))
            grad.setColorAt(0.6, QColor("#1F1818"))
            grad.setColorAt(1.0, QColor("#161F17"))
        painter.fillRect(rect, grad)

        # 顶部暖阳柔晕
        sun = QColor("#FFE3B8" if not theme.is_dark else "#452D29")
        sun.setAlpha(85 if not theme.is_dark else 45)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(sun)
        painter.drawEllipse(QRectF(w - 220, -90, 290, 290))

        # 底部柔和苔藓绿小山丘
        hill1 = QPainterPath(QPointF(0, h - 18))
        hill1.quadTo(QPointF(w * 0.25, h - 52), QPointF(w * 0.55, h - 24))
        hill1.quadTo(QPointF(w * 0.85, h - 2), QPointF(w, h - 36))
        hill1.lineTo(QPointF(w, h))
        hill1.lineTo(QPointF(0, h))
        hill1.closeSubpath()
        hc = QColor("#CFE5BF" if not theme.is_dark else "#233222")
        hc.setAlpha(115 if not theme.is_dark else 95)
        painter.setBrush(hc)
        painter.drawPath(hill1)

        # 四周星光与小雏菊/四叶草点缀
        sa = 120 if not theme.is_dark else 65
        for sx, sy, sr, hx in (
            (w * 0.34, 38, 7.5, "#E8A84B"), (w * 0.82, 54, 9.0, "#E36C6E"),
            (w - 28, h * 0.42, 7.0, "#7DB068"), (24, h * 0.52, 6.5, "#E8A84B"),
        ):
            c = QColor(hx)
            c.setAlpha(sa)
            draw_sparkle(painter, sx, sy, sr, c)

        painter.setOpacity(0.32 if not theme.is_dark else 0.18)
        draw_clover(painter, w - 42, 160, 18)
        draw_daisy(painter, 32, h - 34, 15)
        draw_daisy(painter, w - 122, h - 26, 13)
        draw_mini_mushroom(painter, w - 82, h - 68, 58)
        draw_mini_mushroom(painter, w - 114, h - 48, 36, cap_hex="#F08A5D")
        draw_acorn(painter, w - 44, h * 0.68, 32)
    else:
        painter.fillRect(rect, QColor(theme.canvas))

    painter.restore()


def paint_hero_scene(painter: QPainter, w: float, h: float, theme: Theme) -> None:
    """绘制工作台 Hero 大幅沉浸式卡通场景（宽度建议 330–350px）。"""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    if theme.key == "sponge":
        # 天空花朵
        draw_sky_flower(painter, 48, 34, 22, QColor("#67C8F0"), alpha=88 if not theme.is_dark else 48)
        draw_sky_flower(painter, 152, 24, 15, QColor("#FFA6BD"), alpha=92 if not theme.is_dark else 48)
        draw_sky_flower(painter, w - 40, 30, 19, QColor("#9EDB70"), alpha=88 if not theme.is_dark else 48)

        # 海浪 + 暖沙滩
        wave = QPainterPath(QPointF(0, h - 20))
        wave.quadTo(QPointF(w * 0.28, h - 42), QPointF(w * 0.58, h - 22))
        wave.quadTo(QPointF(w * 0.84, h - 4), QPointF(w + 8, h - 26))
        wave.lineTo(QPointF(w + 8, h + 10))
        wave.lineTo(QPointF(0, h + 10))
        wave.closeSubpath()
        wc = QColor("#8BD8F5" if not theme.is_dark else "#23495D")
        wc.setAlpha(125)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(wc)
        painter.drawPath(wave)

        # 背景菠萝屋
        draw_pineapple_house(painter, 18, h - 108, 86, dark=theme.is_dark)

        # 漂浮小水母
        draw_jellyfish(painter, w - 62, 42, 34)

        # 微笑粉红小海星（星星宝）
        draw_pink_starfish(painter, w - 102, h - 82, 68, dark=theme.is_dark)

        # 泡泡群
        for bx, by, br in ((108, 30, 8.5), (124, 48, 5.0), (w - 104, 28, 7.0), (w - 22, 72, 5.5), (16, 62, 5.5)):
            draw_bubble(painter, bx, by, br, dark=theme.is_dark, alpha=120)

        # 主角：阳光小海绵（泡泡宝）
        scale = 1.02
        painter.save()
        painter.translate(104, (h - ART_HEIGHT * scale) / 2 + 4)
        painter.scale(scale, scale)
        paint_sponge(painter, blinking=False, hovering=True, dark=theme.is_dark)
        painter.restore()

    elif theme.key == "mushroom":
        # 柔和暖日晕
        glow = QColor("#FFE2B2" if not theme.is_dark else "#4E3530")
        glow.setAlpha(140 if not theme.is_dark else 95)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QRectF(108, h / 2 - 68, 138, 138))

        # 两层错落嫩绿草坡
        h_back = QColor("#D6EAC4" if not theme.is_dark else "#253423")
        h_back.setAlpha(165)
        painter.setBrush(h_back)
        painter.drawEllipse(QRectF(8, h - 42, 220, 74))
        h_front = QColor("#BDDBAA" if not theme.is_dark else "#2E422C")
        h_front.setAlpha(175)
        painter.setBrush(h_front)
        painter.drawEllipse(QRectF(120, h - 38, 230, 72))

        # 四叶草、小雏菊、小橡果与星光
        draw_clover(painter, 48, h - 38, 13)
        draw_daisy(painter, 92, h - 22, 10)
        draw_daisy(painter, w - 82, h - 20, 11)
        draw_daisy(painter, w - 34, h - 34, 8)
        draw_acorn(painter, w - 58, h - 62, 28)

        draw_sparkle(painter, 38, 34, 8.5, QColor("#E9A84C"))
        draw_sparkle(painter, 104, 24, 5.5, QColor("#E26D6D"))
        draw_sparkle(painter, w - 72, 28, 7.5, QColor("#E26D6D"))
        draw_sparkle(painter, w - 28, 52, 5.5, QColor("#7FB069"))
        for dx, dy, r, hx in ((76, 54, 3.0, "#E9A84C"), (w - 48, 74, 2.8, "#E9A84C")):
            painter.setBrush(QColor(hx))
            painter.drawEllipse(QRectF(dx - r, dy - r, r * 2, r * 2))

        # 左侧 & 右侧两朵 Q 萌迷你小蘑菇
        draw_mini_mushroom(painter, 36, h - 78, 54, cap_hex="#F08A5D")
        draw_mini_mushroom(painter, w - 104, h - 72, 46, cap_hex="#DF4B52")

        # C 位主角：原版像素小红菇
        scale = 1.02
        painter.save()
        painter.translate(106, (h - ART_HEIGHT * scale) / 2 + 2)
        painter.scale(scale, scale)
        paint_mushroom(painter, blinking=False, hovering=True)
        painter.restore()

    painter.restore()


def make_brand_pixmap(theme: Theme, size: int = 34, dpr: float = 2.0) -> QPixmap | None:
    """卡通皮肤下返回专属左上角 Brand 小徽章，简约版返回 None 沿用线条 Logo。"""
    if theme.key not in ("mushroom", "sponge"):
        return None
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    if theme.key == "sponge":
        painter.setBrush(QColor("#FFE55C"))
        painter.drawRoundedRect(QRectF(0, 0, size, size), 10, 10)
        painter.setPen(QPen(QColor("#D98200"), 1.5))
        painter.drawRoundedRect(QRectF(0.8, 0.8, size - 1.6, size - 1.6), 9.5, 9.5)
        painter.translate(-2, 0)
        s = size / ART_HEIGHT * 0.92
        painter.scale(s, s)
        paint_sponge(painter, blinking=False, hovering=True, dark=False)
    else:
        painter.setBrush(QColor("#FDE7E5"))
        painter.drawRoundedRect(QRectF(0, 0, size, size), 10, 10)
        painter.setPen(QPen(QColor("#D2454B"), 1.5))
        painter.drawRoundedRect(QRectF(0.8, 0.8, size - 1.6, size - 1.6), 9.5, 9.5)
        draw_mini_mushroom(painter, 2, 1, size - 4)
    painter.end()
    return pm


class SidebarScene(QWidget):
    """侧边栏底部常驻迷你卡通场景（简约版自动隐藏）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT
        self.setFixedHeight(104)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.setVisible(theme.key in ("mushroom", "sponge"))
        self.update()

    def paintEvent(self, _event) -> None:
        if self.theme.key not in ("mushroom", "sponge"):
            return
        w, h = self.width(), self.height()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        card_rect = QRectF(2, 4, w - 4, h - 8)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor(self.theme.hero))
        grad.setColorAt(1.0, QColor(self.theme.hero_end))
        painter.setBrush(grad)
        painter.setPen(QPen(QColor(self.theme.line), 1.3))
        painter.drawRoundedRect(card_rect, 14, 14)

        clip = QPainterPath()
        clip.addRoundedRect(card_rect.adjusted(1, 1, -1, -1), 13, 13)
        painter.setClipPath(clip)

        if self.theme.key == "sponge":
            draw_sky_flower(painter, 32, 22, 14, QColor("#6BCBF2"), alpha=82 if not self.theme.is_dark else 42)
            draw_sky_flower(painter, w - 28, 20, 12, QColor("#FFA8C0"), alpha=82 if not self.theme.is_dark else 42)
            sand = QColor("#FFE899" if not self.theme.is_dark else "#352C14")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(sand)
            painter.drawEllipse(QRectF(-20, h - 24, w + 40, 40))
            draw_pineapple_house(painter, 10, h - 66, 52, dark=self.theme.is_dark)
            draw_pink_starfish(painter, w - 50, h - 50, 40, dark=self.theme.is_dark)
            draw_bubble(painter, 68, 22, 5.5, dark=self.theme.is_dark)
            draw_bubble(painter, w - 58, 26, 4.0, dark=self.theme.is_dark)
            painter.save()
            painter.translate(58, h - 78)
            painter.scale(0.62, 0.62)
            paint_sponge(painter, blinking=False, hovering=True, dark=self.theme.is_dark)
            painter.restore()
        else:
            hill = QColor("#C6E2B3" if not self.theme.is_dark else "#293B27")
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(hill)
            painter.drawEllipse(QRectF(-16, h - 26, w + 32, 42))
            draw_sparkle(painter, 24, 24, 6.0, QColor("#E9A84C"))
            draw_sparkle(painter, w - 24, 24, 5.5, QColor("#E26D6D"))
            draw_daisy(painter, 28, h - 18, 7.5)
            draw_daisy(painter, w - 26, h - 18, 7.0)
            draw_mini_mushroom(painter, 20, h - 56, 36, cap_hex="#F08A5D")
            draw_mini_mushroom(painter, w - 56, h - 52, 32, cap_hex="#DF4B52")
            painter.save()
            painter.translate(54, h - 78)
            painter.scale(0.62, 0.62)
            paint_mushroom(painter, blinking=False, hovering=True)
            painter.restore()


class PageSticker(QWidget):
    """每个页面标题栏右侧的专属卡通小贴纸，每页不重样（简约版隐藏）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT
        self.page_key: str = "home"
        self.setFixedSize(168, 42)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def update_state(self, theme: Theme, page_key: str) -> None:
        self.theme = theme
        self.page_key = page_key
        # 工作台已有大幅 Hero 插画，其余每个页面展示精致小贴纸
        self.setVisible(theme.key in ("mushroom", "sponge") and page_key != "home")
        self.update()

    def paintEvent(self, _event) -> None:
        if self.theme.key not in ("mushroom", "sponge"):
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        k = self.page_key

        if self.theme.key == "sponge":
            draw_bubble(painter, 24, 22, 6, dark=self.theme.is_dark)
            draw_bubble(painter, 42, 12, 3.8, dark=self.theme.is_dark)
            draw_sky_flower(painter, 68, 22, 12, QColor("#67C8F0"), alpha=125)
            if k == "notes":
                draw_pink_starfish(painter, 88, 2, 36, dark=self.theme.is_dark)
                draw_jellyfish(painter, 126, 4, 32)
            elif k == "tasks":
                draw_mini_burger(painter, 90, 4, 34)
                draw_pink_starfish(painter, 126, 2, 36, dark=self.theme.is_dark)
            elif k == "launcher":
                draw_pineapple_house(painter, 90, 1, 38, dark=self.theme.is_dark)
                draw_jellyfish(painter, 130, 4, 30)
            elif k == "vault":
                draw_pineapple_house(painter, 96, 1, 38, dark=self.theme.is_dark)
                draw_bubble(painter, 144, 18, 7.5, dark=self.theme.is_dark)
            else:
                draw_jellyfish(painter, 92, 4, 32)
                draw_mini_burger(painter, 126, 5, 32)
        else:
            draw_sparkle(painter, 28, 20, 6.0, QColor("#E9A84C"))
            draw_sparkle(painter, 46, 11, 4.0, QColor("#E26D6D"))
            if k == "notes":
                draw_daisy(painter, 78, 22, 10)
                draw_mini_mushroom(painter, 96, 2, 36)
                draw_clover(painter, 144, 20, 11)
            elif k == "tasks":
                draw_clover(painter, 76, 20, 11)
                draw_mini_mushroom(painter, 96, 2, 36, cap_hex="#F08A5D")
                draw_daisy(painter, 144, 22, 10)
            elif k == "launcher":
                draw_acorn(painter, 70, 7, 28)
                draw_mini_mushroom(painter, 100, 2, 36)
                draw_daisy(painter, 146, 22, 9.5)
            elif k == "vault":
                draw_mini_mushroom(painter, 92, 2, 36)
                draw_acorn(painter, 132, 6, 28)
            else:
                draw_daisy(painter, 76, 22, 9.5)
                draw_mini_mushroom(painter, 94, 4, 34, cap_hex="#F08A5D")
                draw_mini_mushroom(painter, 126, 2, 36, cap_hex="#DF4B52")


class SkinThumb(QWidget):
    """设置页皮肤选择卡片里的真实迷你场景缩略图。"""

    def __init__(self, skin_key: str, theme: Theme, parent=None):
        super().__init__(parent)
        self.skin_key = skin_key
        self.preview_theme = theme
        self.setFixedHeight(64)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _event) -> None:
        w, h = self.width(), self.height()
        t = self.preview_theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(0, 0, w, h)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor(t.hero))
        grad.setColorAt(0.55, QColor(t.hero_mid))
        grad.setColorAt(1.0, QColor(t.hero_end))
        painter.setBrush(grad)
        painter.setPen(QPen(QColor(t.line), 1.2))
        painter.drawRoundedRect(box.adjusted(0.6, 0.6, -0.6, -0.6), 10, 10)

        clip = QPainterPath()
        clip.addRoundedRect(box.adjusted(1, 1, -1, -1), 9, 9)
        painter.setClipPath(clip)

        if self.skin_key == "sponge":
            draw_sky_flower(painter, 24, 18, 12, QColor("#67C8F0"), alpha=95)
            draw_sky_flower(painter, w - 22, 16, 10, QColor("#FFA6BD"), alpha=95)
            draw_pineapple_house(painter, 10, h - 46, 42)
            draw_pink_starfish(painter, w - 42, h - 38, 34)
            painter.save()
            painter.translate(w / 2 - 34, 4)
            painter.scale(0.50, 0.50)
            paint_sponge(painter, blinking=False, hovering=True, dark=False)
            painter.restore()
            draw_bubble(painter, w / 2 + 26, 16, 4.5)
        elif self.skin_key == "mushroom":
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#C6E2B3"))
            painter.drawEllipse(QRectF(-10, h - 18, w + 20, 30))
            draw_sparkle(painter, 20, 18, 5.0, QColor("#E9A84C"))
            draw_sparkle(painter, w - 20, 18, 4.8, QColor("#E26D6D"))
            draw_mini_mushroom(painter, 14, h - 40, 30, cap_hex="#F08A5D")
            draw_daisy(painter, w - 26, h - 16, 7)
            draw_acorn(painter, w - 44, h - 34, 20)
            painter.save()
            painter.translate(w / 2 - 34, 4)
            painter.scale(0.50, 0.50)
            paint_mushroom(painter, blinking=False, hovering=True)
            painter.restore()
        else:
            # 简约手账小卡片示意
            painter.setBrush(QColor("#FFFFFF"))
            painter.setPen(QPen(QColor(t.line), 1.0))
            painter.drawRoundedRect(QRectF(14, 14, w * 0.56, 36), 7, 7)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawRoundedRect(QRectF(22, 23, 28, 5), 2.5, 2.5)
            painter.setBrush(QColor(t.line))
            painter.drawRoundedRect(QRectF(22, 33, w * 0.36, 4), 2, 2)
            painter.drawRoundedRect(QRectF(22, 41, w * 0.25, 4), 2, 2)
            # 右侧极简圆钟
            cx, cy = w - 34, h / 2
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(t.art), 1.1))
            painter.drawEllipse(QRectF(cx - 16, cy - 16, 32, 32))
            painter.drawEllipse(QRectF(cx - 10, cy - 10, 20, 20))
            painter.setPen(rounded_pen(QColor(t.accent), 1.6))
            painter.drawLine(QPointF(cx, cy), QPointF(cx, cy - 8))
            painter.drawLine(QPointF(cx, cy), QPointF(cx + 6, cy + 2))
