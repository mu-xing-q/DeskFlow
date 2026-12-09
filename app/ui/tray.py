import sys

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app.ui.window import MainWindow


class TrayIcon(QSystemTrayIcon):
    pause_requested = Signal(bool)
    pet_requested = Signal(bool)
    new_note_requested = Signal()
    new_task_requested = Signal()
    lock_vault_requested = Signal()
    search_requested = Signal()
    def __init__(self, window: MainWindow):
        super().__init__(window.windowIcon(), window)
        self.window = window
        self.setToolTip("DeskFlow")
        self.menu = QMenu(window)
        self.menu.addAction("打开工作台", self.window.restore)
        self.menu.addAction("设置", self.open_settings)
        self.menu.addAction("全局搜索", self.search_requested.emit)
        self.pet = self.menu.addAction("显示桌宠")
        self.pet.setCheckable(True)
        self.pet.triggered.connect(self.pet_requested)
        self.menu.addAction("新建备忘录", self.new_note_requested.emit)
        self.menu.addAction("添加待办", self.new_task_requested.emit)
        self.menu.addAction("锁定保险库", self.lock_vault_requested.emit)
        self.pause = self.menu.addAction("暂停性能采集")
        self.pause.setCheckable(True)
        self.pause.triggered.connect(self.pause_requested)
        self.menu.addSeparator()
        self.menu.addAction("退出程序", self.window.quit)
        self.setContextMenu(self.menu)
        self.activated.connect(self._restore_on_click)

    def open_settings(self) -> None:
        self.window.navigate("settings")
        self.window.restore()

    def _restore_on_click(self, reason) -> None:
        # macOS 菜单栏图标单击会直接展开上下文菜单，避免同时强行弹出主窗口遮挡菜单
        if sys.platform == "darwin":
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
                self.window.restore()
            return
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.window.restore()
