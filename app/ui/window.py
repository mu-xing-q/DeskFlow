from pathlib import Path
import sys

from PySide6.QtCore import QByteArray, QEvent, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QScrollArea,
    QSizePolicy, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from app.core.paths import AppPaths
from app.core.settings import PAGES, SKIN_OPTIONS, Settings
from app.modules.snippets import SnippetStore
from app.modules.workspace_data import WorkspaceData
from app.ui.components import button, label
from app.ui.icons import icon
from app.ui.pages.dashboard import Dashboard
from app.ui.pages.vault import VaultPage
from app.ui.pages.notes import NotesPage
from app.ui.pages.tasks import TasksPage
from app.ui.pages.snippets import SnippetsPage
from app.ui.pages.launcher import LauncherPage
from app.ui.pages.monitor import MonitorPage
from app.ui.pages.processes import ProcessPage
from app.ui.pages.settings import SettingsPage
from app.ui.skin_art import PageSticker, SidebarScene, make_brand_pixmap, paint_canvas_backdrop
from app.ui.theme import LIGHT, SKINS, Theme


class ThemedCanvas(QWidget):
    """右侧主内容画布容器：在底层绘制小红菇 / 海绵海底的沉浸式卡通场景（带高分屏离屏缓存）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT
        self._cache: QPixmap | None = None
        self._cache_key: tuple | None = None

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        self._cache = None
        self._cache_key = None
        self.update()

    def paintEvent(self, _event) -> None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        dpr = max(1.0, self.devicePixelRatioF())
        key = (w, h, round(dpr, 2), self.theme.key, self.theme.is_dark)
        if self._cache is None or self._cache_key != key:
            pix = QPixmap(int(round(w * dpr)), int(round(h * dpr)))
            pix.setDevicePixelRatio(dpr)
            pix.fill(Qt.GlobalColor.transparent)
            cache_painter = QPainter(pix)
            paint_canvas_backdrop(cache_painter, QRectF(0, 0, w, h), self.theme)
            cache_painter.end()
            self._cache = pix
            self._cache_key = key
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._cache)


def activate_macos_app() -> None:
    """在 macOS 上通过 NSApplication 显式激活前台焦点（用于全局快捷键与二次启动唤起）。"""
    if sys.platform != "darwin":
        return
    try:
        import ctypes

        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = (ctypes.c_char_p,)
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = (ctypes.c_char_p,)
        msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
        msg_bool = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_bool)(("objc_msgSend", objc))
        ns_app = msg_ptr(objc.objc_getClass(b"NSApplication"), objc.sel_registerName(b"sharedApplication"))
        if ns_app:
            msg_bool(ns_app, objc.sel_registerName(b"activateIgnoringOtherApps:"), True)
    except OSError:
        pass


class MainWindow(QMainWindow):
    exiting = Signal()
    view_changed = Signal()
    geometry_changed = Signal()
    search_requested = Signal()
    skin_requested = Signal(str)

    def __init__(self, settings: Settings, data_root: Path, workspace: WorkspaceData):
        super().__init__()
        self.settings = settings
        self.exit_requested = False
        self.active_page = settings.startup_page
        self.theme = None
        self.workspace_busy = False

        self.setWindowTitle("DeskFlow")
        self.resize(1100, 720)
        self.setMinimumSize(790, 560)
        root = QWidget(self, objectName="Canvas")
        self.setCentralWidget(root)
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._make_sidebar())

        self.right_canvas = ThemedCanvas(root)
        right_layout = QVBoxLayout(self.right_canvas)
        right_layout.setContentsMargins(30, 22, 30, 20)
        right_layout.setSpacing(15)
        header_row = QHBoxLayout()
        header_row.setContentsMargins(0, 0, 0, 0)
        self.title = label("", "title", parent=self.right_canvas)
        header_row.addWidget(self.title)
        header_row.addStretch()
        self.page_sticker = PageSticker(self.right_canvas)
        header_row.addWidget(self.page_sticker)
        right_layout.addLayout(header_row)
        self.stack = QStackedWidget(self.right_canvas)
        self.stack.setObjectName("PageViewport")
        self.dashboard = Dashboard(self.stack)
        self.dashboard.navigate.connect(self.navigate)
        self.settings_page = SettingsPage(settings, data_root, self.stack)
        self.monitor_page = MonitorPage(self.stack)
        self.process_page = ProcessPage(self.stack)
        self.notes_page = NotesPage(workspace, self.stack)
        self.tasks_page = TasksPage(workspace, self.stack)
        self.snippets_page = SnippetsPage(SnippetStore(data_root / "data" / "snippets.json"), self.stack)
        self.launcher_page = LauncherPage(workspace, self.stack, browser_config=AppPaths(data_root).browsers)
        self.vault_page = VaultPage(self.stack)
        self.notes_page.todos_requested.connect(lambda: self.navigate("tasks"))
        self.pages = {
            "home": self.dashboard, "settings": self.settings_page,
            "monitor": self.monitor_page, "processes": self.process_page,
            "notes": self.notes_page, "tasks": self.tasks_page,
            "snippets": self.snippets_page, "launcher": self.launcher_page,
            "vault": self.vault_page,
        }
        for key in PAGES:
            page = self.pages[key]
            # Give each page its own scroll position when the window is short.
            area = QScrollArea(self.stack)
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.viewport().setObjectName("PageViewport")
            page.setObjectName("PageViewport")
            page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
            area.setWidget(page)
            self.stack.addWidget(area)
        right_layout.addWidget(self.stack, 1)
        layout.addWidget(self.right_canvas, 1)
        self.navigate(self.active_page)

    def _make_sidebar(self) -> QFrame:
        sidebar = QFrame(self, objectName="Sidebar")
        sidebar.setFixedWidth(214)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(14, 16, 14, 12)
        layout.setSpacing(1)

        brand = QHBoxLayout()
        brand.setContentsMargins(6, 0, 0, 0)
        brand.setSpacing(10)
        self.brand = QLabel(sidebar)
        self.brand.setFixedSize(34, 34)
        brand.addWidget(self.brand)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        brand_text.addWidget(label("DeskFlow", "brand"))
        brand_text.addWidget(label("离线桌面助手", "brandSub"))
        brand.addLayout(brand_text)
        brand.addStretch()
        layout.addLayout(brand)
        layout.addSpacing(8)

        # 侧边栏快捷搜索胶囊
        self.search_button = button("全局搜索", "searchTrigger", sidebar)
        self.search_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.search_button.setIconSize(QSize(15, 15))
        self.search_button.clicked.connect(self.search_requested.emit)
        sr_layout = QHBoxLayout(self.search_button)
        sr_layout.setContentsMargins(0, 0, 6, 0)
        sr_layout.addStretch()
        kbd = label("⌃⌥␣" if sys.platform == "darwin" else "Ctrl+Alt+␣", "kbd", parent=self.search_button)
        kbd.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        sr_layout.addWidget(kbd)
        layout.addWidget(self.search_button)
        layout.addSpacing(4)

        self.navigation = QButtonGroup(self)
        self.nav_buttons = {}
        groups = (
            ("概览", ("home",)),
            ("效率空间", ("notes", "tasks", "snippets", "launcher", "vault")),
            ("系统", ("monitor", "processes")),
        )
        for group_title, keys in groups:
            layout.addWidget(label(group_title, "navGroup", parent=sidebar))
            for key in keys:
                nav = button(PAGES[key], "nav", sidebar)
                nav.setCheckable(True)
                nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                nav.setIconSize(QSize(18, 18))
                nav.clicked.connect(lambda _checked=False, target=key: self.navigate(target))
                self.navigation.addButton(nav)
                self.nav_buttons[key] = nav
                layout.addWidget(nav)

        layout.addStretch()

        # 卡通主题下常驻侧边栏底部的迷你场景插画（简约版自动隐藏）
        self.sidebar_scene = SidebarScene(sidebar)
        layout.addWidget(self.sidebar_scene)
        layout.addSpacing(4)

        # 底部一键换肤彩色小圆点（3 套精品主题）
        swatch_row = QHBoxLayout()
        swatch_row.setContentsMargins(8, 4, 8, 6)
        swatch_row.setSpacing(8)
        swatch_row.addWidget(label("主题", "muted", parent=sidebar))
        swatch_row.addStretch()
        self.skin_dots = {}
        for skin_key, skin_name in SKIN_OPTIONS.items():
            dot = button("", "skinDot", sidebar)
            dot.setFixedSize(20, 20)
            dot.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            dot.setToolTip(f"切换主题：{skin_name}")
            dot.setAccessibleName(f"切换皮肤 {skin_name}")
            dot.clicked.connect(lambda _checked=False, selected=skin_key: self.skin_requested.emit(selected))
            self.skin_dots[skin_key] = dot
            swatch_row.addWidget(dot)
        layout.addLayout(swatch_row)

        settings_nav = button(PAGES["settings"], "nav", sidebar)
        settings_nav.setCheckable(True)
        settings_nav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        settings_nav.setIconSize(QSize(18, 18))
        settings_nav.clicked.connect(lambda _checked=False: self.navigate("settings"))
        self.navigation.addButton(settings_nav)
        self.nav_buttons["settings"] = settings_nav
        layout.addWidget(settings_nav)
        return sidebar

    def _refresh_skin_dots(self, theme: Theme) -> None:
        for skin_key, dot in self.skin_dots.items():
            color = SKINS[skin_key]["light"].swatch
            active = skin_key == theme.key
            ring = theme.text if active else theme.line
            bw = "2px" if active else "1px"
            dot.setStyleSheet(
                f"QPushButton {{ background: {color}; border: {bw} solid {ring}; "
                f"border-radius: 10px; padding: 0; min-height: 20px; min-width: 20px; }}"
                f"QPushButton:hover {{ border: 2px solid {theme.text}; }}"
            )

    def navigate(self, key: str) -> bool:
        if self.active_page == "notes" and key != "notes" and not self.notes_page.flush():
            self.nav_buttons['notes'].setChecked(True)
            return False
        self.active_page = key
        self.stack.setCurrentIndex(list(PAGES).index(key))
        self.title.setText(PAGES[key])
        self.nav_buttons[key].setChecked(True)
        if self.theme is not None:
            self.page_sticker.update_state(self.theme, key)
        self._refresh_navigation_icons()
        self.view_changed.emit()
        return True

    def _refresh_navigation_icons(self) -> None:
        if self.theme is None:
            return
        for key, nav in self.nav_buttons.items():
            color = self.theme.accent if key == self.active_page else self.theme.muted
            nav.setIcon(icon(key, color, 19))

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        dpr = self.brand.devicePixelRatioF() or 2.0
        custom_brand = make_brand_pixmap(theme, 34, dpr)
        if custom_brand is not None:
            self.brand.setPixmap(custom_brand)
        else:
            self.brand.setPixmap(self.windowIcon().pixmap(QSize(34, 34), dpr))
        self.right_canvas.set_theme(theme)
        self.sidebar_scene.set_theme(theme)
        self.page_sticker.update_state(theme, self.active_page)
        self.dashboard.set_theme(theme)
        self.monitor_page.set_theme(theme)
        self.process_page.set_theme(theme)
        self.notes_page.set_theme(theme)
        self.tasks_page.set_theme(theme)
        self.snippets_page.set_theme(theme)
        self.launcher_page.set_theme(theme)
        self.vault_page.set_theme(theme)
        self.settings_page.sync_skin_ui(theme.key)
        self.search_button.setIcon(icon("search", theme.muted, 15))
        self._refresh_skin_dots(theme)
        self._refresh_navigation_icons()

    def restore(self) -> None:
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        activate_macos_app()
        self.show()
        self.raise_()
        self.activateWindow()

    def quit(self) -> None:
        self.exit_requested = True
        if not self.close():
            self.exit_requested = False

    def apply_saved_geometry(self, geometry):
        if geometry is not None:
            self.restoreGeometry(QByteArray.fromHex(geometry.encode("ascii")))

    def moveEvent(self, event):
        super().moveEvent(event)
        self.geometry_changed.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.geometry_changed.emit()

    def showEvent(self, event):
        super().showEvent(event)
        self.geometry_changed.emit()
        self.view_changed.emit()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.view_changed.emit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.view_changed.emit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self.workspace_busy or not self.notes_page.flush():
            event.ignore()
            return
        if (
            not self.exit_requested
            and self.settings.close_to_tray
            and QSystemTrayIcon.isSystemTrayAvailable()
        ):
            self.hide()
            event.ignore()
            return
        self.notes_page.close_floaters()
        event.accept()
        self.exiting.emit()
