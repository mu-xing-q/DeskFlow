from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QSize, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QScrollArea,
    QSizePolicy, QStackedWidget, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from app.core.settings import PAGES, Settings
from app.modules.workspace_data import WorkspaceData
from app.ui.components import button, label
from app.ui.icons import icon
from app.ui.pages.dashboard import Dashboard
from app.ui.pages.vault import VaultPage
from app.ui.pages.notes import NotesPage
from app.ui.pages.tasks import TasksPage
from app.ui.pages.launcher import LauncherPage
from app.ui.pages.monitor import MonitorPage
from app.ui.pages.processes import ProcessPage
from app.ui.pages.settings import SettingsPage
from app.ui.theme import Theme


class MainWindow(QMainWindow):
    exiting = Signal()
    view_changed = Signal()
    geometry_changed = Signal()
    search_requested = Signal()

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

        right = QWidget(root)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(30, 24, 30, 20)
        right_layout.setSpacing(17)
        self.title = label("", "title", parent=right)
        right_layout.addWidget(self.title)
        self.stack = QStackedWidget(right)
        self.dashboard = Dashboard(self.stack)
        self.dashboard.navigate.connect(self.navigate)
        self.settings_page = SettingsPage(settings, data_root, self.stack)
        self.monitor_page = MonitorPage(self.stack)
        self.process_page = ProcessPage(self.stack)
        self.notes_page = NotesPage(workspace, self.stack)
        self.tasks_page = TasksPage(workspace, self.stack)
        self.launcher_page = LauncherPage(workspace, self.stack)
        self.vault_page = VaultPage(self.stack)
        self.notes_page.todos_requested.connect(lambda: self.navigate("tasks"))
        self.pages = {
            "home": self.dashboard, "settings": self.settings_page,
            "monitor": self.monitor_page, "processes": self.process_page,
            "notes": self.notes_page, "tasks": self.tasks_page, "launcher": self.launcher_page,
            "vault": self.vault_page,
        }
        for key in PAGES:
            page = self.pages[key]
            # Give each page its own scroll position when the window is short.
            area = QScrollArea(self.stack)
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            page.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)
            area.setWidget(page)
            self.stack.addWidget(area)
        right_layout.addWidget(self.stack, 1)
        layout.addWidget(right, 1)
        self.navigate(self.active_page)

    def _make_sidebar(self) -> QFrame:
        sidebar = QFrame(self, objectName="Sidebar")
        sidebar.setFixedWidth(203)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(15, 23, 15, 20)
        layout.setSpacing(5)
        brand = QHBoxLayout()
        brand.setContentsMargins(5, 1, 0, 0)
        brand.setSpacing(10)
        self.brand = QLabel(sidebar)
        self.brand.setFixedSize(33, 33)
        brand.addWidget(self.brand)
        brand.addWidget(label("DeskFlow", "brand"))
        brand.addStretch()
        layout.addLayout(brand)
        layout.addSpacing(23)
        self.navigation = QButtonGroup(self)
        self.nav_buttons = {}
        for key, title in PAGES.items():
            if key == "settings":
                layout.addStretch()
                self.search_button = button("全局搜索", "nav", sidebar)
                self.search_button.setIconSize(QSize(19, 19))
                self.search_button.clicked.connect(self.search_requested.emit)
                layout.addWidget(self.search_button)
            nav = button(title, "nav", sidebar)
            nav.setCheckable(True)
            nav.setIconSize(QSize(19, 19))
            nav.clicked.connect(lambda _checked=False, target=key: self.navigate(target))
            self.navigation.addButton(nav)
            self.nav_buttons[key] = nav
            layout.addWidget(nav)
        return sidebar

    def navigate(self, key: str) -> bool:
        if self.active_page == "notes" and key != "notes" and not self.notes_page.flush():
            self.nav_buttons['notes'].setChecked(True)
            return False
        self.active_page = key
        self.stack.setCurrentIndex(list(PAGES).index(key))
        self.title.setText(PAGES[key])
        self.nav_buttons[key].setChecked(True)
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
        self.brand.setPixmap(self.windowIcon().pixmap(QSize(33, 33), self.brand.devicePixelRatioF()))
        self.dashboard.set_theme(theme)
        self.monitor_page.set_theme(theme)
        self.process_page.set_theme(theme)
        self.launcher_page.set_theme(theme)
        self.vault_page.set_theme(theme)
        self.search_button.setIcon(icon("search", theme.muted, 19))
        self._refresh_navigation_icons()

    def restore(self) -> None:
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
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
