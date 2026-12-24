"""可直接在桌面打字编辑并自动保存、重启自动恢复的悬浮便利贴（Windows/macOS 通用）。"""

import json
import logging
import os
from collections import defaultdict
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QPoint, QRect, QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton,
    QSizeGrip, QSizePolicy, QVBoxLayout, QWidget,
)

from app.database.workspace import WorkspaceError
from app.ui.skin_art import make_brand_pixmap
from app.ui.theme import LIGHT, Theme


# 四套马卡龙纸色（浅色/深色护眼双套，分别对应：底色、顶栏色、边框色、文字色、淡字色、色点色）
STICKY_PALETTES = {
    "cream": {
        "name": "奶油黄",
        "dot": "#F2C94C",
        "light": ("#FFF9DD", "#FAECAE", "#E6CE7A", "#3B3116", "#877647"),
        "dark": ("#312B1A", "#3E3620", "#5F512E", "#FBF4DA", "#BDB088"),
    },
    "peach": {
        "name": "樱花粉",
        "dot": "#F29CA8",
        "light": ("#FFEEF1", "#FAD4DC", "#E6B1BC", "#3F2329", "#8E636C"),
        "dark": ("#332026", "#422830", "#663D49", "#FCEEF1", "#C59EA8"),
    },
    "mint": {
        "name": "薄荷绿",
        "dot": "#7BCB96",
        "light": ("#ECF9F0", "#CEEFD8", "#9DD1AE", "#1E3826", "#587F64"),
        "dark": ("#1D2F23", "#253D2D", "#3C6249", "#E9F8EE", "#98BFA4"),
    },
    "sky": {
        "name": "天空蓝",
        "dot": "#7CC0F2",
        "light": ("#ECF6FF", "#CBE7FC", "#99C6EA", "#1B3144", "#567895"),
        "dark": ("#1C2B37", "#233646", "#3A5A74", "#E8F4FF", "#97B8D4"),
    },
}
DEFAULT_COLOR = "cream"
EDGE_SNAP_DISTANCE = 24
BOOKMARK_WIDTH = 34
BOOKMARK_HEIGHT = 112
BOOKMARK_GAP = 4
BOOKMARK_OPACITIES = (40, 60, 80, 100)


def _screen_area(point: QPoint) -> QRect:
    screen = QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()
    return screen.availableGeometry() if screen else QRect(0, 0, 1280, 800)


def _clamp_geometry(x: int, y: int, w: int, h: int, area: QRect | None = None) -> QRect:
    """将便利贴窗口限制在可见屏幕区域内，避免外接屏断开后飞出屏幕。"""
    w = max(230, min(680, int(w)))
    h = max(190, min(680, int(h)))
    if area is None:
        area = _screen_area(QPoint(int(x) + w // 2, int(y) + h // 2))
    margin = 10
    w = max(230, min(w, area.width() - 2 * margin))
    h = max(190, min(h, area.height() - 2 * margin))
    nx = max(area.left() + margin, min(int(x), area.right() + 1 - w - margin))
    ny = max(area.top() + margin, min(int(y), area.bottom() + 1 - h - margin))
    return QRect(nx, ny, w, h)


def layout_bookmarks(windows) -> None:
    groups = defaultdict(list)
    for window in windows:
        if window.collapsed:
            area = window.bookmark_area()
            groups[(area.getRect(), window.edge)].append(window)
    for (bounds, edge), bookmarks in groups.items():
        area = QRect(*bounds)
        bookmarks.sort(key=lambda item: (item.bookmark_y(), item.note_id))
        count = len(bookmarks)
        height = max(1, area.height() - 2 * BOOKMARK_GAP)
        gap = min(BOOKMARK_GAP, max(0, height // count - 1))
        length = max(1, min(BOOKMARK_HEIGHT, (height - (count - 1) * gap) // count))
        stride = length + gap
        next_y = area.top() + BOOKMARK_GAP
        last_y = next_y + height - length
        x = area.left() if edge == "left" else area.right() + 1 - BOOKMARK_WIDTH
        for index, bookmark in enumerate(bookmarks):
            limit = last_y - (count - 1 - index) * stride
            y = max(next_y, min(bookmark.bookmark_y(), limit))
            bookmark.place_bookmark(QRect(x, y, BOOKMARK_WIDTH, length))
            next_y = y + stride


class StickyStore:
    """原子读写已打开的桌面便利贴状态（config/sticky_notes.json）。"""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> list[dict]:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, UnicodeError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        result = []
        seen = set()
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            note_id = entry.get("note_id")
            if type(note_id) is not int or note_id <= 0 or note_id in seen:
                continue
            seen.add(note_id)
            color = entry.get("color")
            if color not in STICKY_PALETTES:
                color = DEFAULT_COLOR
            edge = entry.get("edge")
            if edge not in ("left", "right"):
                edge = None
            opacity = entry.get("bookmark_opacity")
            if type(opacity) is not int or opacity not in BOOKMARK_OPACITIES:
                opacity = 100
            result.append({
                "note_id": note_id,
                "x": int(entry.get("x", 180)) if isinstance(entry.get("x"), (int, float)) else 180,
                "y": int(entry.get("y", 140)) if isinstance(entry.get("y"), (int, float)) else 140,
                "w": int(entry.get("w", 300)) if isinstance(entry.get("w"), (int, float)) else 300,
                "h": int(entry.get("h", 265)) if isinstance(entry.get("h"), (int, float)) else 265,
                "color": color,
                "pinned": bool(entry.get("pinned", True)),
                "edge": edge,
                "collapsed": edge is not None and entry.get("collapsed") is True,
                "bookmark_top": entry.get("bookmark_top") if type(entry.get("bookmark_top")) is int else None,
                "bookmark_opacity": opacity,
            })
        return result[:24]

    def save(self, entries: list[dict]) -> None:
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                dir=self.path.parent, mode="w", encoding="utf-8", delete=False
            ) as handle:
                temporary = Path(handle.name)
                json.dump(entries[:24], handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(self.path)
        except OSError:
            logging.getLogger(__name__).warning("Sticky note layout could not be saved")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


class StickyBookmark(QPushButton):
    def __init__(self, note):
        super().__init__(note)
        self.note = note
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.drag_start: QPoint | None = None
        self.start_y = 0
        self.dragging = False

    def update_title(self, title: str) -> None:
        self.setText(title)
        self.setToolTip(f"{title}\n点击展开，按住上下拖动")
        self.setAccessibleName(f"展开便利贴：{title}")

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = event.globalPosition().toPoint()
            self.start_y = self.note.y()
            self.dragging = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.drag_start is not None:
            delta_y = event.globalPosition().toPoint().y() - self.drag_start.y()
            if self.dragging or abs(delta_y) >= QApplication.startDragDistance():
                self.dragging = True
                self.setDown(False)
                self.setCursor(Qt.CursorShape.SizeVerCursor)
                self.note.move_bookmark(self.start_y + delta_y)
                event.accept()
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_start = None
            if self.dragging:
                self.dragging = False
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.note.save_bookmark_position()
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        mode = "dark" if self.note.theme.is_dark else "light"
        bg, active, border, text, _muted = STICKY_PALETTES[self.note.color][mode]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(self.note.theme.accent if self.hasFocus() else border), 1))
        painter.setBrush(QColor(active if self.underMouse() or self.isDown() else bg))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)

        painter.setPen(QPen(QColor(text), 1.6))
        cx = self.width() // 2
        cy = 14 if self.height() >= 46 else self.height() // 2
        direction = 1 if self.note.edge == "left" else -1
        painter.drawLine(cx - 2 * direction, cy - 4, cx + 2 * direction, cy)
        painter.drawLine(cx + 2 * direction, cy, cx - 2 * direction, cy + 4)

        space = self.height() - 30
        if space >= 14:
            title = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, space)
            painter.translate(self.width() / 2, 23)
            painter.rotate(90)
            painter.drawText(QRectF(0, -11, space, 22), Qt.AlignmentFlag.AlignVCenter, title)


class StickyNoteWindow(QWidget):
    """单张可编辑桌面便利贴窗口。"""

    saved = Signal(int)
    state_changed = Signal()
    open_main_requested = Signal(int)
    new_sticky_requested = Signal(object)
    dismissed = Signal(int, bool)  # (note_id, remove_from_persist)

    def __init__(
        self,
        repository,
        note_id: int,
        *,
        theme: Theme = LIGHT,
        color: str = DEFAULT_COLOR,
        pinned: bool = True,
        geometry: QRect | None = None,
        edge: str | None = None,
        collapsed: bool = False,
        bookmark_top: int | None = None,
        bookmark_opacity: int = 100,
    ):
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        if pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None, flags)
        self.data = repository
        self.note_id = note_id
        self.theme = theme
        self.color = color if color in STICKY_PALETTES else DEFAULT_COLOR
        self.pinned_top = bool(pinned)
        self.dirty = False
        self.loading = False
        self._drag_origin: QPoint | None = None
        self._window_origin = QPoint()
        self._closing_persist = True
        self.edge = edge
        self.collapsed = False
        self._bookmark_top = bookmark_top
        self.bookmark_opacity = bookmark_opacity
        self._expanded_geometry = QRect()
        self._expanded_maximum = self.maximumSize()

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.setMinimumSize(230, 190)

        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(6, 6, 6, 6)
        self.outer.setSpacing(0)
        self.shell = QFrame(self)
        self.shell.setObjectName("StickyShell")
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self.outer.addWidget(self.shell)
        self.bookmark = StickyBookmark(self)
        self.bookmark.clicked.connect(self.expand_bookmark)
        self.bookmark.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.bookmark.customContextMenuRequested.connect(self.show_bookmark_options)
        self.bookmark.hide()
        self.outer.addWidget(self.bookmark)

        # 顶部彩色胶带拖动栏
        self.header = QFrame(self.shell)
        self.header.setObjectName("StickyHeader")
        self.header.setFixedHeight(34)
        self.header.setCursor(Qt.CursorShape.OpenHandCursor)
        self.header.setToolTip("拖到屏幕左侧或右侧可收成书签")
        hbar = QHBoxLayout(self.header)
        hbar.setContentsMargins(7, 0, 6, 0)
        hbar.setSpacing(3)

        self.badge = QLabel(self.header)
        self.badge.setFixedSize(18, 18)
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        hbar.addWidget(self.badge)
        hbar.addSpacing(2)

        self.color_dots: dict[str, QPushButton] = {}
        for key, spec in STICKY_PALETTES.items():
            dot = QPushButton(self.header)
            dot.setFixedSize(14, 14)
            dot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            dot.setCursor(Qt.CursorShape.PointingHandCursor)
            dot.setToolTip(f"便签纸色：{spec['name']}")
            dot.clicked.connect(lambda _c=False, k=key: self.set_color(k))
            self.color_dots[key] = dot
            hbar.addWidget(dot)

        hbar.addStretch()

        self.pin_btn = self._tool_btn("顶", "切换始终置顶", checkable=True)
        self.pin_btn.setChecked(self.pinned_top)
        self.pin_btn.clicked.connect(self.toggle_pin)
        hbar.addWidget(self.pin_btn)

        self.add_btn = self._tool_btn("＋", "再贴一张新便利贴")
        self.add_btn.clicked.connect(lambda: self.new_sticky_requested.emit(self.pos() + QPoint(28, 28)))
        hbar.addWidget(self.add_btn)

        self.open_btn = self._tool_btn("↗", "在主窗口备忘录中打开")
        self.open_btn.clicked.connect(self._open_in_main)
        hbar.addWidget(self.open_btn)

        self.collapse_btn = self._tool_btn("‹", "收成侧边书签")
        self.collapse_btn.setAccessibleName("收成侧边书签")
        self.collapse_btn.clicked.connect(lambda: self.collapse_to_bookmark())
        hbar.addWidget(self.collapse_btn)

        self.close_btn = self._tool_btn("×", "关闭便利贴（保留原备忘录）")
        self.close_btn.clicked.connect(lambda: self.dismiss(remove_from_persist=True))
        hbar.addWidget(self.close_btn)
        shell_layout.addWidget(self.header)

        # 编辑主体
        content = QVBoxLayout()
        content.setContentsMargins(12, 8, 12, 6)
        content.setSpacing(4)
        self.title_edit = QLineEdit(self.shell)
        self.title_edit.setPlaceholderText("便利贴标题…")
        self.title_edit.setObjectName("StickyTitle")
        content.addWidget(self.title_edit)

        self.body_edit = QPlainTextEdit(self.shell)
        self.body_edit.setPlaceholderText("随手记点什么，自动保存…")
        self.body_edit.setObjectName("StickyBody")
        self.body_edit.document().setDocumentMargin(1)
        content.addWidget(self.body_edit, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        self.status_label = QLabel("自动保存", self.shell)
        self.status_label.setObjectName("StickyStatus")
        footer.addWidget(self.status_label, 1)
        self.grip = QSizeGrip(self.shell)
        self.grip.setFixedSize(14, 14)
        footer.addWidget(self.grip, 0, Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight)
        content.addLayout(footer)
        shell_layout.addLayout(content, 1)

        self.save_timer = QTimer(self, interval=400, singleShot=True)
        self.save_timer.timeout.connect(self.flush)
        self.geo_timer = QTimer(self, interval=350, singleShot=True)
        self.geo_timer.timeout.connect(self.state_changed.emit)

        self.title_edit.textChanged.connect(self._mark_dirty)
        self.body_edit.textChanged.connect(self._mark_dirty)

        if geometry is not None:
            self.setGeometry(_clamp_geometry(geometry.x(), geometry.y(), geometry.width(), geometry.height()))
        else:
            self.resize(300, 265)
        self.apply_theme(theme)
        self.reload_from_repo()
        if collapsed and self.edge is not None:
            self.collapse_to_bookmark()

    def _tool_btn(self, text: str, tip: str, *, checkable: bool = False) -> QPushButton:
        btn = QPushButton(text, self.header)
        btn.setObjectName("StickyTool")
        btn.setFixedSize(22, 22)
        btn.setCheckable(checkable)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip(tip)
        return btn

    def _apply_line_height(self) -> None:
        cursor = self.body_edit.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(145, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.mergeBlockFormat(fmt)

    def apply_theme(self, theme: Theme) -> None:
        self.theme = theme
        mode = "dark" if theme.is_dark else "light"
        bg, head_bg, border, text_c, muted_c = STICKY_PALETTES[self.color][mode]
        border_w = "2px" if theme.hero_art != "clock" else "1.2px"
        radius = "16px" if theme.hero_art != "clock" else "12px"
        self.shell.setStyleSheet(f"""
            QFrame#StickyShell {{
                background: {bg};
                border: {border_w} solid {border};
                border-radius: {radius};
            }}
            QFrame#StickyHeader {{
                background: {head_bg};
                border: 0;
                border-bottom: 1px solid {border};
                border-top-left-radius: {radius};
                border-top-right-radius: {radius};
            }}
            QLineEdit#StickyTitle {{
                background: transparent;
                border: 0;
                padding: 2px 0;
                font-size: 14.5px;
                font-weight: 700;
                color: {text_c};
            }}
            QPlainTextEdit#StickyBody {{
                background: transparent;
                border: 0;
                padding: 2px 0;
                font-size: 13px;
                color: {text_c};
            }}
            QLabel#StickyStatus {{
                background: transparent;
                font-size: 11px;
                color: {muted_c};
            }}
            QPushButton#StickyTool {{
                background: transparent;
                border: 0;
                border-radius: 6px;
                padding: 0;
                min-height: 22px;
                color: {muted_c};
                font-size: 11.5px;
                font-weight: 600;
            }}
            QPushButton#StickyTool:hover {{
                background: rgba(128, 128, 128, 38);
                color: {text_c};
            }}
            QPushButton#StickyTool:checked {{
                background: {theme.accent};
                color: #FFFFFF;
            }}
        """)
        for key, dot in self.color_dots.items():
            dot_c = STICKY_PALETTES[key]["dot"]
            ring = text_c if key == self.color else border
            bw = "1.8px" if key == self.color else "1px"
            dot.setStyleSheet(
                f"QPushButton {{ background: {dot_c}; border: {bw} solid {ring}; "
                f"border-radius: 7px; padding: 0; min-height: 14px; max-height: 14px; "
                f"min-width: 14px; max-width: 14px; }}"
            )
        dpr = max(1.0, self.devicePixelRatioF())
        pix = make_brand_pixmap(theme, 18, dpr)
        if pix is not None:
            self.badge.setPixmap(pix)
        else:
            self.badge.setPixmap(self.windowIcon().pixmap(QSize(18, 18), dpr))
        self.bookmark.update()

    def set_color(self, color: str) -> None:
        if color in STICKY_PALETTES and color != self.color:
            self.color = color
            self.apply_theme(self.theme)
            self.state_changed.emit()

    def toggle_pin(self) -> None:
        self.pinned_top = self.pin_btn.isChecked()
        was_visible = self.isVisible()
        geo = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self.pinned_top)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        if was_visible:
            self.setGeometry(geo)
            self.show()
            self.raise_()
        self.state_changed.emit()

    def reload_from_repo(self) -> bool:
        try:
            row = self.data.note(self.note_id)
        except sqlite3.Error:
            return False
        if not row or row["deleted_at"] is not None:
            return False
        self.sync_content(row["title"], row["body"])
        return True

    def sync_content(self, title: str, body: str) -> None:
        """从主窗口同步最新内容（不触发回环保存）。"""
        if self.dirty:
            return
        self.loading = True
        try:
            with QSignalBlocker(self.title_edit), QSignalBlocker(self.body_edit):
                if self.title_edit.text() != title:
                    self.title_edit.setText(title)
                if self.body_edit.toPlainText() != body:
                    self.body_edit.setPlainText(body)
                    self._apply_line_height()
            self.setWindowTitle(title or "DeskFlow 便利贴")
            self.bookmark.update_title(title or "未命名备忘录")
        finally:
            self.loading = False

    def _mark_dirty(self) -> None:
        if self.loading:
            return
        self.dirty = True
        self.status_label.setText("编辑中…")
        self.save_timer.start()

    def flush(self) -> bool:
        if not self.dirty:
            return True
        self.save_timer.stop()
        try:
            row = self.data.note(self.note_id)
            if not row or row["deleted_at"] is not None:
                self.status_label.setText("原备忘录已移至回收站")
                return False
            self.data.save_note(
                self.note_id,
                title=self.title_edit.text(),
                body=self.body_edit.toPlainText(),
                tags=row["tags"],
                category_id=row["category_id"],
                favorite=bool(row["favorite"]),
                pinned=bool(row["pinned"]),
            )
        except (sqlite3.Error, WorkspaceError):
            self.status_label.setText("保存失败，稍后重试")
            self.save_timer.start(2500)
            return False
        self.dirty = False
        title = self.title_edit.text().strip() or "未命名备忘录"
        self.setWindowTitle(title)
        self.bookmark.update_title(title)
        self.status_label.setText("已自动保存")
        self.saved.emit(self.note_id)
        return True

    def _open_in_main(self) -> None:
        self.flush()
        self.open_main_requested.emit(self.note_id)

    def bookmark_area(self) -> QRect:
        return _screen_area(self._expanded_geometry.center())

    def bookmark_y(self) -> int:
        return self._expanded_geometry.y() if self._bookmark_top is None else self._bookmark_top

    def move_bookmark(self, y: int) -> None:
        area = self.bookmark_area()
        self.move(self.x(), max(area.top(), min(y, area.bottom() + 1 - self.height())))

    def save_bookmark_position(self) -> None:
        self._bookmark_top = self.y()
        self.state_changed.emit()

    def show_bookmark_options(self, position: QPoint) -> None:
        menu = QMenu(self.bookmark)
        menu.addSection("书签不透明度")
        for value in BOOKMARK_OPACITIES:
            action = menu.addAction(f"{value}%")
            action.setCheckable(True)
            action.setChecked(value == self.bookmark_opacity)
            action.triggered.connect(lambda _checked=False, opacity=value: self.set_bookmark_opacity(opacity))
        menu.exec(self.bookmark.mapToGlobal(position))
        menu.deleteLater()

    def set_bookmark_opacity(self, value: int) -> None:
        if value != self.bookmark_opacity:
            self.bookmark_opacity = value
            if self.collapsed:
                self.setWindowOpacity(value / 100)
            self.state_changed.emit()

    def place_bookmark(self, geometry: QRect) -> None:
        self.setFixedSize(geometry.size())
        self.move(geometry.topLeft())

    def collapse_to_bookmark(self, edge: str | None = None, area: QRect | None = None) -> None:
        if self.collapsed or not self.flush():
            return
        geometry = self.geometry()
        if area is None:
            area = _screen_area(geometry.center())
        if edge is not None or self.edge is None:
            self._bookmark_top = geometry.y()
        self.edge = edge or self.edge or ("left" if geometry.center().x() < area.center().x() else "right")
        self._expanded_geometry = _clamp_geometry(*geometry.getRect(), area)
        self.collapsed = True
        self.setWindowOpacity(self.bookmark_opacity / 100)
        self.shell.hide()
        self.outer.setContentsMargins(0, 0, 0, 0)
        self.bookmark.show()
        layout_bookmarks((self,))
        self.state_changed.emit()

    def expand_bookmark(self) -> None:
        if not self.collapsed:
            return
        area = self.bookmark_area()
        width = self._expanded_geometry.width()
        x = area.left() + 10 if self.edge == "left" else area.right() + 1 - width - 10
        geometry = _clamp_geometry(x, self.y(), width, self._expanded_geometry.height(), area)
        self.collapsed = False
        self.setWindowOpacity(1.0)
        self.bookmark.hide()
        self.setMaximumSize(self._expanded_maximum)
        self.setMinimumSize(230, 190)
        self.outer.setContentsMargins(6, 6, 6, 6)
        self.shell.show()
        self.setGeometry(geometry)
        self.raise_()
        self.activateWindow()
        self.body_edit.setFocus()
        self.state_changed.emit()

    def snapshot(self) -> dict:
        geo = self._expanded_geometry if self.collapsed else self.geometry()
        return {
            "note_id": self.note_id,
            "x": geo.x(),
            "y": geo.y(),
            "w": geo.width(),
            "h": geo.height(),
            "color": self.color,
            "pinned": self.pinned_top,
            "edge": self.edge,
            "collapsed": self.collapsed,
            "bookmark_top": self._bookmark_top,
            "bookmark_opacity": self.bookmark_opacity,
        }

    def dismiss(self, *, remove_from_persist: bool = True) -> None:
        self.flush()
        self._closing_persist = remove_from_persist
        self.close()

    def closeEvent(self, event) -> None:
        self.save_timer.stop()
        self.geo_timer.stop()
        self.flush()
        self.dismissed.emit(self.note_id, self._closing_persist)
        super().closeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.isVisible() and not self.collapsed:
            self.geo_timer.start()

    def mousePressEvent(self, event) -> None:
        if not self.collapsed and event.button() == Qt.MouseButton.LeftButton and self.header.geometry().contains(
            self.shell.mapFromParent(event.position().toPoint())
        ):
            self._drag_origin = event.globalPosition().toPoint()
            self._window_origin = self.pos()
            self.header.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_origin is not None:
            delta = event.globalPosition().toPoint() - self._drag_origin
            self.move(self._window_origin + delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_origin is not None:
            position = event.globalPosition().toPoint()
            dragged = (position - self._drag_origin).manhattanLength() >= QApplication.startDragDistance()
            self._drag_origin = None
            self.header.setCursor(Qt.CursorShape.OpenHandCursor)
            if dragged:
                area = _screen_area(position)
                geometry = self.geometry()
                left = geometry.left() - area.left()
                right = area.right() - geometry.right()
                if min(left, right) <= EDGE_SNAP_DISTANCE:
                    self.collapse_to_bookmark("left" if left <= right else "right", area)
                if not self.collapsed:
                    self.edge = None
                    self._bookmark_top = None
                    self.setGeometry(_clamp_geometry(*geometry.getRect(), area))
                    self.state_changed.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)
