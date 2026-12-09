"""可直接在桌面打字编辑并自动保存、重启自动恢复的悬浮便利贴（Windows/macOS 通用）。"""

import json
import logging
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile

from PySide6.QtCore import QPoint, QRect, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSizeGrip, QVBoxLayout, QWidget,
)

from app.database.workspace import WorkspaceError
from app.ui.icons import icon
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


def _clamp_geometry(x: int, y: int, w: int, h: int) -> QRect:
    """将便利贴窗口限制在可见屏幕区域内，避免外接屏断开后飞出屏幕。"""
    w = max(230, min(680, int(w)))
    h = max(190, min(680, int(h)))
    point = QPoint(int(x), int(y))
    screen = QGuiApplication.screenAt(point + QPoint(w // 2, h // 2)) or QGuiApplication.primaryScreen()
    if screen is None:
        return QRect(point.x(), point.y(), w, h)
    area = screen.availableGeometry()
    margin = 10
    nx = max(area.left() + margin, min(point.x(), area.right() + 1 - w - margin))
    ny = max(area.top() + margin, min(point.y(), area.bottom() + 1 - h - margin))
    return QRect(nx, ny, w, h)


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
            result.append({
                "note_id": note_id,
                "x": int(entry.get("x", 180)) if isinstance(entry.get("x"), (int, float)) else 180,
                "y": int(entry.get("y", 140)) if isinstance(entry.get("y"), (int, float)) else 140,
                "w": int(entry.get("w", 300)) if isinstance(entry.get("w"), (int, float)) else 300,
                "h": int(entry.get("h", 265)) if isinstance(entry.get("h"), (int, float)) else 265,
                "color": color,
                "pinned": bool(entry.get("pinned", True)),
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

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.setMinimumSize(230, 190)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        self.shell = QFrame(self)
        self.shell.setObjectName("StickyShell")
        shell_layout = QVBoxLayout(self.shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        outer.addWidget(self.shell)

        # 顶部彩色胶带拖动栏
        self.header = QFrame(self.shell)
        self.header.setObjectName("StickyHeader")
        self.header.setFixedHeight(34)
        self.header.setCursor(Qt.CursorShape.OpenHandCursor)
        hbar = QHBoxLayout(self.header)
        hbar.setContentsMargins(10, 0, 8, 0)
        hbar.setSpacing(5)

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

        self.close_btn = self._tool_btn("×", "收起便利贴（不会删除原备忘录）")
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
            self.badge.setPixmap(icon("brand", "#FFFFFF", 18, theme.action).pixmap(QSize(18, 18), dpr))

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
        self.setWindowTitle(self.title_edit.text().strip() or "未命名备忘录")
        self.status_label.setText("已自动保存")
        self.saved.emit(self.note_id)
        return True

    def _open_in_main(self) -> None:
        self.flush()
        self.open_main_requested.emit(self.note_id)

    def snapshot(self) -> dict:
        geo = self.geometry()
        return {
            "note_id": self.note_id,
            "x": geo.x(),
            "y": geo.y(),
            "w": geo.width(),
            "h": geo.height(),
            "color": self.color,
            "pinned": self.pinned_top,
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
        if self.isVisible():
            self.geo_timer.start()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.header.geometry().contains(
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
            self._drag_origin = None
            self.header.setCursor(Qt.CursorShape.OpenHandCursor)
            clamped = _clamp_geometry(self.x(), self.y(), self.width(), self.height())
            self.move(clamped.topLeft())
            self.state_changed.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)
