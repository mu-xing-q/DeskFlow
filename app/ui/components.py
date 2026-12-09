from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPalette
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from app.ui.icons import rounded_pen


class ComboBox(QComboBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(rounded_pen(self.palette().color(QPalette.ColorRole.PlaceholderText), 1.4))
        x, y = self.width() - 14, self.height() / 2
        arrow = QPainterPath(QPointF(x - 3.2, y - 1.3))
        arrow.lineTo(x, y + 2.0)
        arrow.lineTo(x + 3.2, y - 1.3)
        painter.drawPath(arrow)


class SpinBox(QSpinBox):
    """与 ComboBox 风格一致的自绘圆润上下箭头数字框（Windows/macOS 零外图依赖）。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self.palette().color(QPalette.ColorRole.PlaceholderText)
        if not self.isEnabled():
            color.setAlpha(105)
        painter.setPen(rounded_pen(color, 1.35))
        cx = self.width() - 12.5
        cy_up = self.height() * 0.28 + 0.5
        cy_dn = self.height() * 0.72 - 0.5
        up = QPainterPath(QPointF(cx - 2.9, cy_up + 1.3))
        up.lineTo(cx, cy_up - 1.5)
        up.lineTo(cx + 2.9, cy_up + 1.3)
        dn = QPainterPath(QPointF(cx - 2.9, cy_dn - 1.3))
        dn.lineTo(cx, cy_dn + 1.5)
        dn.lineTo(cx + 2.9, cy_dn - 1.3)
        painter.drawPath(up)
        painter.drawPath(dn)


class SegmentedBar(QFrame):
    """现代分段胶囊切换条，可与隐藏的 QComboBox 双向同步以保持测试兼容。"""

    changed = Signal(int)

    def __init__(self, labels: tuple[str, ...], parent: QWidget | None = None):
        super().__init__(parent, objectName="SegmentedBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for index, title in enumerate(labels):
            item = button(title, "segment", self)
            item.setCheckable(True)
            item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.group.addButton(item, index)
            self.buttons.append(item)
            layout.addWidget(item)
        if self.buttons:
            self.buttons[0].setChecked(True)
        self.group.idClicked.connect(self.changed.emit)

    def set_index(self, index: int) -> None:
        if 0 <= index < len(self.buttons):
            self.buttons[index].setChecked(True)


def divider(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setProperty("role", "divider")
    line.setFixedHeight(1)
    return line


def label(text: str, role: str, *, wrap: bool = False, parent=None) -> QLabel:
    element = QLabel(text, parent)
    element.setProperty("role", role)
    element.setTextFormat(Qt.TextFormat.PlainText)
    element.setWordWrap(wrap)
    return element


def card(parent: QWidget, *, margin: int = 16, spacing: int = 6, role: str = "card"):
    frame = QFrame(parent)
    frame.setProperty("role", role)
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return frame, layout


def button(text: str, role: str, parent: QWidget) -> QPushButton:
    element = QPushButton(text, parent)
    element.setProperty("role", role)
    element.setCursor(Qt.CursorShape.PointingHandCursor)
    return element
