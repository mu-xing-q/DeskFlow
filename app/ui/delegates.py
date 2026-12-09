"""现代高分屏自定义列表渲染委托（备忘录卡片、待办清单行、快捷入口、全局搜索）。"""

from datetime import datetime
import time

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from app.ui.icons import draw_icon, rounded_pen
from app.ui.theme import LIGHT, Theme


META_ROLE = Qt.ItemDataRole.UserRole + 10


def _draw_pill(painter: QPainter, x: float, y: float, text: str, bg: str, fg: str, font: QFont) -> float:
    """绘制圆角小胶囊标签，返回绘制后的总宽度。"""
    painter.setFont(font)
    metrics = QFontMetrics(font)
    pad_x = 7.0
    height = 19.0
    width = metrics.horizontalAdvance(text) + pad_x * 2
    rect = QRectF(x, y, width, height)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(bg))
    painter.drawRoundedRect(rect, 6, 6)
    painter.setPen(QColor(fg))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    return width


def _relative_time(ts: int | None) -> str:
    if not ts:
        return ""
    now = datetime.now()
    dt = datetime.fromtimestamp(ts)
    if dt.date() == now.date():
        return f"今天 {dt:%H:%M}"
    delta_days = (now.date() - dt.date()).days
    if delta_days == 1:
        return f"昨天 {dt:%H:%M}"
    if delta_days == -1:
        return f"明天 {dt:%H:%M}"
    if dt.year == now.year:
        return f"{dt:%m-%d %H:%M}"
    return f"{dt:%Y-%m-%d}"


def _task_due_label(ts: int | None, done: bool) -> tuple[str, str]:
    """返回 (展示文案, 状态类型 normal/today/overdue/done)。"""
    if not ts:
        return "", "normal"
    dt = datetime.fromtimestamp(ts)
    now = datetime.now()
    if done:
        return _relative_time(ts), "done"
    if ts < time.time():
        if dt.date() == now.date():
            return f"已逾期 · {dt:%H:%M}", "overdue"
        return f"已逾期 · {dt:%m-%d}", "overdue"
    if dt.date() == now.date():
        return f"今天 {dt:%H:%M}", "today"
    delta = (dt.date() - now.date()).days
    if delta == 1:
        return f"明天 {dt:%H:%M}", "normal"
    return f"{dt:%m-%d %H:%M}", "normal"


class NoteCardDelegate(QStyledItemDelegate):
    """Apple Notes / Bear 风格的备忘录左侧卡片列表行。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), 78)

    def paint(self, painter: QPainter, option, index) -> None:
        meta = index.data(META_ROLE)
        if not isinstance(meta, dict):
            super().paint(painter, option, index)
            return
        t = self.theme
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        card_rect = QRectF(option.rect.adjusted(3, 3, -3, -3))

        if selected:
            painter.setBrush(QColor(t.accent_bg))
            painter.setPen(QPen(QColor(t.accent), 1.0))
            painter.drawRoundedRect(card_rect, 11, 11)
            # 左侧品牌色强调竖条
            bar = QRectF(card_rect.left() + 4, card_rect.top() + 14, 3.0, card_rect.height() - 28)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent))
            painter.drawRoundedRect(bar, 1.5, 1.5)
        elif hovered:
            painter.setBrush(QColor(t.hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(card_rect, 11, 11)
        else:
            # 极淡底部分割线
            painter.setPen(QPen(QColor(t.divider), 1.0))
            painter.drawLine(
                QPointF(card_rect.left() + 12, card_rect.bottom() + 2.5),
                QPointF(card_rect.right() - 12, card_rect.bottom() + 2.5),
            )

        left = card_rect.left() + 14
        right = card_rect.right() - 12
        avail_w = max(40.0, right - left)

        # 右上角置顶 / 收藏微标记
        badges = ""
        if meta.get("pinned"):
            badges += "置顶 "
        if meta.get("favorite"):
            badges += "★"
        badges = badges.strip()
        badge_font = QFont(option.font)
        badge_font.setPixelSize(10)
        badge_font.setWeight(QFont.Weight.DemiBold)
        badge_w = 0.0
        if badges:
            bm = QFontMetrics(badge_font)
            badge_w = bm.horizontalAdvance(badges) + 12
            painter.setFont(badge_font)
            painter.setPen(QColor(t.warn if meta.get("favorite") else t.accent))
            painter.drawText(
                QRectF(right - badge_w, card_rect.top() + 10, badge_w, 18),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                badges,
            )

        # 标题
        title_font = QFont(option.font)
        title_font.setPixelSize(13)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(t.accent if selected else t.text))
        title_text = QFontMetrics(title_font).elidedText(
            meta.get("title") or "未命名备忘录",
            Qt.TextElideMode.ElideRight,
            int(max(30.0, avail_w - badge_w - 4)),
        )
        painter.drawText(
            QRectF(left, card_rect.top() + 9, avail_w - badge_w, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_text,
        )

        # 正文单行摘要
        excerpt = meta.get("excerpt") or "暂无正文内容"
        sub_font = QFont(option.font)
        sub_font.setPixelSize(11)
        painter.setFont(sub_font)
        painter.setPen(QColor(t.muted))
        excerpt_text = QFontMetrics(sub_font).elidedText(
            excerpt, Qt.TextElideMode.ElideRight, int(avail_w),
        )
        painter.drawText(
            QRectF(left, card_rect.top() + 31, avail_w, 17),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            excerpt_text,
        )

        # 底部元数据：时间 + 分类小胶囊
        footer_y = card_rect.bottom() - 22
        time_str = _relative_time(meta.get("updated_at"))
        category = meta.get("category") or ""
        cursor_x = left
        if category:
            pill_font = QFont(option.font)
            pill_font.setPixelSize(10)
            pill_bg = t.surface if selected else t.pill_bg
            w = _draw_pill(painter, cursor_x, footer_y - 1, category[:8], pill_bg, t.muted, pill_font)
            cursor_x += w + 7
        if time_str:
            painter.setFont(badge_font)
            painter.setPen(QColor(t.muted))
            painter.drawText(
                QRectF(cursor_x, footer_y, max(20.0, right - cursor_x), 17),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                time_str,
            )

        painter.restore()


class TaskRowDelegate(QStyledItemDelegate):
    """Things 3 / Apple Reminders 风格的现代待办清单行（支持左侧圆圈直接勾选）。"""

    CHECK_RADIUS = 9.5
    CHECK_CENTER_X = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT

    @classmethod
    def check_hit_rect(cls, row_rect: QRect) -> QRect:
        return QRect(row_rect.left() + 6, row_rect.top() + 6, 40, row_rect.height() - 12)

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), 58)

    def paint(self, painter: QPainter, option, index) -> None:
        meta = index.data(META_ROLE)
        if not isinstance(meta, dict):
            super().paint(painter, option, index)
            return
        t = self.theme
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        row_rect = QRectF(option.rect.adjusted(3, 2, -3, -2))

        if selected:
            painter.setBrush(QColor(t.accent_bg))
            painter.setPen(QPen(QColor(t.accent), 1.0))
            painter.drawRoundedRect(row_rect, 11, 11)
        elif hovered:
            painter.setBrush(QColor(t.hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(row_rect, 11, 11)
        else:
            painter.setPen(QPen(QColor(t.divider), 1.0))
            painter.drawLine(
                QPointF(row_rect.left() + 46, row_rect.bottom() + 1.5),
                QPointF(row_rect.right() - 14, row_rect.bottom() + 1.5),
            )

        done = meta.get("completed_at") is not None
        priority = meta.get("priority", 1)
        ring_color = t.danger if priority == 2 else (t.accent if priority == 1 else t.muted)

        # 左侧圆形勾选框
        cx = row_rect.left() + self.CHECK_CENTER_X
        cy = row_rect.center().y()
        r = self.CHECK_RADIUS
        circle = QRectF(cx - r, cy - r, r * 2, r * 2)
        if done:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.success))
            painter.drawEllipse(circle)
            painter.setPen(rounded_pen(QColor("#FFFFFF"), 2.0))
            check = QPainterPath(QPointF(cx - 4.0, cy + 0.3))
            check.lineTo(cx - 1.1, cy + 3.4)
            check.lineTo(cx + 4.4, cy - 3.0)
            painter.drawPath(check)
        else:
            painter.setBrush(QColor(t.danger_bg if priority == 2 else t.surface))
            painter.setPen(QPen(QColor(ring_color), 1.7))
            painter.drawEllipse(circle)

        # 文本与右侧语义胶囊
        left = row_rect.left() + 48
        right = row_rect.right() - 14

        pill_font = QFont(option.font)
        pill_font.setPixelSize(11)
        pill_font.setWeight(QFont.Weight.Medium)
        pm = QFontMetrics(pill_font)

        # 收集胶囊（从右往左排）
        pills: list[tuple[str, str, str]] = []
        if priority == 2 and not done:
            pills.append(("高优先", t.danger_bg, t.danger))
        elif priority == 0 and not done:
            pills.append(("低优先", t.pill_bg, t.muted))

        due_text, due_state = _task_due_label(meta.get("due_at"), done)
        if due_text:
            if due_state == "overdue":
                pills.append((due_text, t.danger_bg, t.danger))
            elif due_state == "today":
                pills.append((due_text, t.accent_bg, t.accent))
            else:
                pills.append((due_text, t.pill_bg, t.muted))

        remind_at = meta.get("remind_at")
        if remind_at and not done:
            pills.append((f"提醒 {datetime.fromtimestamp(remind_at):%H:%M}", t.warn_bg, t.warn))

        total_pill_w = sum(pm.horizontalAdvance(txt) + 14 + 6 for txt, _, _ in pills)
        cursor_x = right
        pill_y = row_rect.center().y() - 9.5
        for txt, bg, fg in pills:
            w = pm.horizontalAdvance(txt) + 14
            cursor_x -= w
            _draw_pill(painter, cursor_x, pill_y, txt, bg, fg, pill_font)
            cursor_x -= 6

        # 任务标题
        title_font = QFont(option.font)
        title_font.setPixelSize(14)
        title_font.setWeight(QFont.Weight.Normal if done else QFont.Weight.Medium)
        title_font.setStrikeOut(done)
        painter.setFont(title_font)
        painter.setPen(QColor(t.muted if done else t.text))
        avail_title_w = max(80.0, right - total_pill_w - left - 10)
        title_str = QFontMetrics(title_font).elidedText(
            meta.get("title") or "", Qt.TextElideMode.ElideRight, int(avail_title_w),
        )
        painter.drawText(
            QRectF(left, row_rect.top(), avail_title_w, row_rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_str,
        )

        painter.restore()


class LauncherRowDelegate(QStyledItemDelegate):
    """快捷导航卡片行：彩色圆角图标底块 + 标题徽章 + 淡灰路径/分组。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), 64)

    def paint(self, painter: QPainter, option, index) -> None:
        meta = index.data(META_ROLE)
        if not isinstance(meta, dict):
            super().paint(painter, option, index)
            return
        t = self.theme
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = QRectF(option.rect.adjusted(3, 3, -3, -3))

        if selected:
            painter.setBrush(QColor(t.accent_bg))
            painter.setPen(QPen(QColor(t.accent), 1.0))
            painter.drawRoundedRect(rect, 12, 12)
        elif hovered:
            painter.setBrush(QColor(t.hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 12, 12)
        else:
            painter.setPen(QPen(QColor(t.divider), 1.0))
            painter.drawLine(
                QPointF(rect.left() + 60, rect.bottom() + 2.5),
                QPointF(rect.right() - 14, rect.bottom() + 2.5),
            )

        kind = meta.get("kind", "website")
        kind_styles = {
            "website": ("launcher", t.accent, t.accent_bg),
            "application": ("monitor", "#7C3AED" if not t.is_dark else "#A78BFA", "#F3EEFF" if not t.is_dark else "#2B2246"),
            "file": ("notes", "#0D9488" if not t.is_dark else "#2DD4BF", "#E6FAF8" if not t.is_dark else "#153232"),
            "folder": ("folder", t.warn, t.warn_bg),
            "command": ("processes", t.success, t.success_bg),
        }
        icon_name, fg_hex, bg_hex = kind_styles.get(kind, ("launcher", t.accent, t.accent_bg))

        # 左侧 38x38 圆角图标底块
        tile = QRectF(rect.left() + 12, rect.center().y() - 19, 38, 38)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bg_hex))
        painter.drawRoundedRect(tile, 10, 10)
        painter.save()
        painter.translate(tile.left() + 9, tile.top() + 9)
        painter.scale(20 / 24, 20 / 24)
        painter.setPen(rounded_pen(QColor(fg_hex), 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        draw_icon(painter, icon_name if icon_name != "folder" else "launcher")
        painter.restore()

        left = tile.right() + 13
        right = rect.right() - 14

        # 右侧类型与标记胶囊
        pill_font = QFont(option.font)
        pill_font.setPixelSize(10.5)
        pill_font.setWeight(QFont.Weight.Medium)
        pm = QFontMetrics(pill_font)
        pills = [(meta.get("kind_label", ""), bg_hex, fg_hex)]
        if meta.get("favorite"):
            pills.append(("★ 收藏", t.warn_bg, t.warn))
        if meta.get("pinned"):
            pills.append(("置顶", t.accent_bg if not selected else t.surface, t.accent))

        total_pw = sum(pm.horizontalAdvance(lbl) + 14 + 6 for lbl, _, _ in pills if lbl)
        cx = right
        py = rect.center().y() - 9.5
        for lbl, bg, fg in pills:
            if not lbl:
                continue
            w = pm.horizontalAdvance(lbl) + 14
            cx -= w
            _draw_pill(painter, cx, py, lbl, bg, fg, pill_font)
            cx -= 6

        avail_w = max(80.0, right - total_pw - left - 10)
        title_font = QFont(option.font)
        title_font.setPixelSize(13.5)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QColor(t.text))
        title_str = QFontMetrics(title_font).elidedText(
            meta.get("title") or "", Qt.TextElideMode.ElideRight, int(avail_w),
        )
        painter.drawText(
            QRectF(left, rect.top() + 10, avail_w, 20),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_str,
        )

        sub_parts = [p for p in (meta.get("category"), meta.get("tags"), meta.get("target")) if p]
        sub_str = "  ·  ".join(sub_parts)
        sub_font = QFont(option.font)
        sub_font.setPixelSize(11.5)
        painter.setFont(sub_font)
        painter.setPen(QColor(t.muted))
        sub_elided = QFontMetrics(sub_font).elidedText(sub_str, Qt.TextElideMode.ElideMiddle, int(avail_w))
        painter.drawText(
            QRectF(left, rect.top() + 32, avail_w, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            sub_elided,
        )

        painter.restore()


class SearchRowDelegate(QStyledItemDelegate):
    """Raycast / Spotlight 风格的全局搜索结果行。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT

    def sizeHint(self, option, index) -> QSize:
        return QSize(option.rect.width(), 50)

    def paint(self, painter: QPainter, option, index) -> None:
        meta = index.data(META_ROLE)
        if not isinstance(meta, dict):
            super().paint(painter, option, index)
            return
        t = self.theme
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        rect = QRectF(option.rect.adjusted(2, 2, -2, -2))

        if selected:
            painter.setBrush(QColor(t.accent_bg))
            painter.setPen(QPen(QColor(t.accent), 1.0))
            painter.drawRoundedRect(rect, 10, 10)
        elif hovered:
            painter.setBrush(QColor(t.hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 10, 10)

        kind = meta.get("kind", "note")
        mapping = {
            "note": ("notes", t.accent, t.accent_bg),
            "quick_note": ("notes", t.accent, t.accent_bg),
            "task": ("tasks", t.success, t.success_bg),
            "quick_task": ("tasks", t.success, t.success_bg),
            "shortcut": ("launcher", t.warn, t.warn_bg),
            "process": ("processes", t.muted, t.pill_bg),
            "vault": ("vault", t.danger, t.danger_bg),
        }
        icon_name, fg_hex, bg_hex = mapping.get(kind, ("search", t.accent, t.accent_bg))

        tile = QRectF(rect.left() + 10, rect.center().y() - 15, 30, 30)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.surface if selected else bg_hex))
        painter.drawRoundedRect(tile, 8, 8)
        painter.save()
        painter.translate(tile.left() + 6.5, tile.top() + 6.5)
        painter.scale(17 / 24, 17 / 24)
        painter.setPen(rounded_pen(QColor(fg_hex), 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        draw_icon(painter, icon_name)
        painter.restore()

        left = tile.right() + 12
        right = rect.right() - 12

        badge = meta.get("badge", "")
        pill_font = QFont(option.font)
        pill_font.setPixelSize(10.5)
        pill_font.setWeight(QFont.Weight.Medium)
        badge_w = 0.0
        if badge:
            badge_w = QFontMetrics(pill_font).horizontalAdvance(badge) + 14
            _draw_pill(
                painter, right - badge_w, rect.center().y() - 9.5,
                badge, t.surface if selected else t.pill_bg, t.accent if selected else t.muted, pill_font,
            )

        avail_w = max(60.0, right - badge_w - left - 10)
        title_font = QFont(option.font)
        title_font.setPixelSize(13.5)
        title_font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Medium)
        painter.setFont(title_font)
        painter.setPen(QColor(t.accent if selected else t.text))
        title_elided = QFontMetrics(title_font).elidedText(
            meta.get("title") or "", Qt.TextElideMode.ElideRight, int(avail_w),
        )
        painter.drawText(
            QRectF(left, rect.top(), avail_w, rect.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            title_elided,
        )
        painter.restore()
