from dataclasses import replace
import logging
from pathlib import Path
import sqlite3
import sys

import pywintypes
from PySide6.QtCore import QObject, QThread, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from app import __version__
from app.core.autostart import set_autostart
from app.core.diagnostics import configure_logging
from app.core.hotkeys import HotkeyError
from app.core.instance import InstanceGate
from app.core.paths import AppPaths
from app.core.settings import Settings, SettingsStore
from app.core.windows_shell import clear_window_identity, set_process_identity, set_window_identity
from app.database.workspace import WorkspaceError, initialize_workspace
from app.modules.monitor_worker import MonitorWorker
from app.modules.workspace_data import WorkspaceData
from app.ui.app_icon import app_icon, write_app_icon
from app.ui.desktop_actions import DesktopActions
from app.ui.pet import DesktopPet
from app.ui.theme import DARK, LIGHT, apply_theme
from app.ui.tray import TrayIcon
from app.ui.window import MainWindow
from app.ui.workspace_session import WorkspaceSession
from app.ui.vault_session import VaultSession


class DeskFlow(QObject):
    monitor_config = Signal(object, str)
    process_request = Signal(str, object)
    def __init__(self, app: QApplication, paths: AppPaths):
        super().__init__(app)
        self.app = app
        self.paths = paths
        self.store = SettingsStore(paths.settings)
        self.settings = self.store.load()
        initialize_workspace(paths.workspace)
        self.workspace = WorkspaceData(paths.workspace)
        app.setStyle("Fusion")
        app.setWindowIcon(app_icon())
        self.window = MainWindow(self.settings, paths.root, self.workspace)
        self.window.apply_saved_geometry(self.settings.window_geometry)
        self.window.settings_page.save_requested.connect(self.save_settings)
        self.window.settings_page.open_data_requested.connect(self.open_data)
        self.tray = TrayIcon(self.window)
        self.pet = DesktopPet()
        self.pet.apply_preferences(self.settings)
        self.pet.open_workbench.connect(self.open_workbench_from_pet)
        self.pet.open_monitor.connect(self.open_monitor_from_pet)
        self.pet.hide_requested.connect(lambda: self.set_pet_visible(False))
        self.pet.position_changed.connect(self.save_pet_position)
        self.pet.size_requested.connect(self.adjust_pet_size)
        self.pet.style_requested.connect(self.change_pet_style)
        self.pet.panel.visibility_changed.connect(self.update_view)
        self.tray.pet_requested.connect(self.set_pet_visible)
        self.tray.pet.setChecked(self.settings.pet_visible)
        self.window.exiting.connect(self.pet.hide)
        self.window.exiting.connect(app.quit)
        self.tray.pause_requested.connect(self.set_paused)
        self.tray.pause.setChecked(self.settings.monitor_paused)
        self.metrics = None
        self.groups = ()
        self.images = {}
        self.sampling_failed = False
        self.last_monitor_config = None
        self.taskbar_window = None
        self.monitor_thread = QThread(self)
        self.monitor_worker = MonitorWorker(self.settings)
        self.monitor_worker.moveToThread(self.monitor_thread)
        self.monitor_thread.finished.connect(self.monitor_worker.deleteLater)
        self.monitor_config.connect(self.monitor_worker.configure)
        self.process_request.connect(self.monitor_worker.request)
        self.monitor_worker.metrics_ready.connect(self.receive_metrics)
        self.monitor_worker.processes_ready.connect(self.receive_processes)
        self.monitor_worker.unavailable.connect(self.sampling_error)
        self.monitor_worker.alert.connect(self.cpu_alert)
        self.monitor_worker.action_complete.connect(self.window.process_page.complete)
        self.monitor_worker.tree_ready.connect(self.window.process_page.confirm_tree)
        self.window.process_page.request.connect(self.process_request)
        self.window.process_page.protection_change.connect(self.change_protection)
        self.window.process_page.update_protection(self.settings.protected_paths)
        self.workspace_session = WorkspaceSession(self.workspace, paths, self.window, self.tray, self.pet, self)
        self.vault = VaultSession(app, self.window, self.tray, paths, self)
        self.desktop = DesktopActions(app, self.window, self.tray, self.pet, self.workspace_session, self.vault, self)
        self.queued_geometry = None
        self.geometry_timer = QTimer(self, singleShot=True, interval=450)
        self.geometry_timer.timeout.connect(self.save_window_geometry)
        self.window.geometry_changed.connect(self.schedule_geometry_save)
        self.window.view_changed.connect(self.update_view)
        app.aboutToQuit.connect(self.save_window_geometry)
        app.aboutToQuit.connect(self.clear_taskbar)
        app.aboutToQuit.connect(self.desktop.stop)
        app.aboutToQuit.connect(self.vault.shutdown)
        app.aboutToQuit.connect(self.stop_monitor)
        app.aboutToQuit.connect(self.tray.hide)
        app.aboutToQuit.connect(self.pet.dispose)
        app.styleHints().colorSchemeChanged.connect(self.refresh_theme)
        self.refresh_theme()

    def show(self, *, background=False) -> None:
        hwnd = int(self.window.winId())
        try:
            icon_path = Path(sys.executable)
            if not getattr(sys, "frozen", False):
                icon_path = self.paths.root / "cache" / f"deskflow-mushroom-{__version__}.ico"
                if not icon_path.is_file():
                    write_app_icon(icon_path)
            set_window_identity(hwnd, icon_path)
            self.taskbar_window = hwnd
        except (OSError, pywintypes.com_error) as error:
            logging.getLogger(__name__).warning("Taskbar identity could not be set (%s)", type(error).__name__)
        if not self.monitor_thread.isRunning():
            self.monitor_thread.start()
        self.tray.show()
        if not background or not QSystemTrayIcon.isSystemTrayAvailable():
            self.window.show()
        self.vault.start()
        self.desktop.start()
        self.update_view()
        self.pet.setVisible(self.settings.pet_visible)
        self.workspace_session.start()

    @Slot()
    def clear_taskbar(self):
        if self.taskbar_window is not None:
            clear_window_identity(self.taskbar_window)
            self.taskbar_window = None

    @Slot()
    def stop_monitor(self):
        if self.monitor_thread.isRunning():
            self.monitor_thread.quit()
            self.monitor_thread.wait()

    def _view_mode(self):
        window = self.window
        if not window.isVisible() or window.isMinimized():
            if not self.settings.hidden_sampling:
                return "off"
            return "pet" if self.pet.panel.isVisible() else "hidden"
        return window.active_page

    @Slot()
    def update_view(self):
        mode = self._view_mode()
        config = (self.settings, mode)
        if config != self.last_monitor_config and self.monitor_thread.isRunning():
            self.last_monitor_config = config
            self.monitor_config.emit(*config)
        self._render_metrics()
        if mode not in ("hidden", "off"):
            self._render_processes()

    def _status(self, empty):
        if self.settings.monitor_paused:
            return "性能采集已暂停"
        if self.sampling_failed:
            return "暂时无法获取系统数据"
        return empty

    def _render_metrics(self):
        status = self._status("实时采样" if self.metrics is not None else "正在获取实时数据…")
        sample = None if self.settings.monitor_paused or self.sampling_failed else self.metrics
        if self.pet.panel.isVisible():
            if self._view_mode() == "off" and not self.settings.monitor_paused:
                self.pet.panel.render(None, "后台性能采集已停用")
            else:
                self.pet.panel.render(sample, status)
        if self.window.dashboard.isVisible() and not self.window.isMinimized():
            self.window.dashboard.render_metrics(sample, status)
        if self.window.monitor_page.isVisible() and not self.window.isMinimized():
            self.window.monitor_page.render(sample, status)

    def _render_processes(self):
        groups = () if self.settings.monitor_paused or self.sampling_failed else self.groups
        status = self._status("等待连续两次进程采样…")
        if self.pet.panel.isVisible():
            usable = () if self._view_mode() == "off" else groups
            self.pet.panel.set_processes(usable)
        if self.window.dashboard.isVisible() and not self.window.isMinimized():
            self.window.dashboard.render_processes(groups, status)
        if self.window.process_page.isVisible() and not self.window.isMinimized():
            summary = f"{sum(len(group.members) for group in groups)} 个进程 · CPU 按全机容量计" if groups else status
            self.window.process_page.render(groups, self.images, summary)

    @Slot(object)
    def receive_metrics(self, sample):
        self.metrics = sample
        self.sampling_failed = False
        self._render_metrics()

    @Slot(object, object)
    def receive_processes(self, groups, images):
        self.groups, self.images = groups, images
        self._render_processes()

    @Slot()
    def sampling_error(self):
        self.sampling_failed = True
        self._render_metrics()
        self._render_processes()

    @Slot(float)
    def cpu_alert(self, cpu):
        if (
            self.settings.cpu_alert and not self.settings.monitor_paused
            and QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages()
        ):
            self.tray.showMessage(
                "DeskFlow · CPU 持续高占用",
                f"当前采样为 {cpu:.1f}%，已持续达到提醒阈值。",
                QSystemTrayIcon.MessageIcon.Warning,
            )

    def set_paused(self, paused):
        if self.save_settings(replace(self.settings, monitor_paused=paused)):
            self.window.settings_page.monitor_paused.setChecked(paused)
            self.window.settings_page.show_status("设置已保存")
        else:
            self.tray.pause.setChecked(self.settings.monitor_paused)

    def change_protection(self, path, add):
        paths = self.settings.protected_paths
        updated = tuple(dict.fromkeys((*paths, path))) if add else tuple(item for item in paths if item != path)
        if self.save_settings(replace(self.settings, protected_paths=updated)):
            self.window.process_page.complete("已更新进程保护名单。")
        else:
            self.window.process_page.complete("无法保存进程保护名单。")

    def set_pet_visible(self, visible):
        if self.save_settings(replace(self.settings, pet_visible=visible), quiet=True):
            self.window.settings_page.pet_visible.setChecked(visible)
        else:
            self.tray.pet.setChecked(self.settings.pet_visible)

    @Slot(str)
    def change_pet_style(self, appearance):
        if appearance == self.settings.pet_style:
            return
        if self.save_settings(replace(self.settings, pet_style=appearance), quiet=True):
            choice = self.window.settings_page.pet_style
            choice.setCurrentIndex(choice.findData(appearance))
        else:
            self.pet.set_appearance(self.settings.pet_style)

    def save_pet_position(self, position):
        self.save_settings(replace(self.settings, pet_position=(position.x(), position.y())), quiet=True)

    @Slot()
    def adjust_pet_size(self):
        size = self.pet.choose_size(self.settings.pet_size)
        if size is None or size == self.settings.pet_size:
            return
        if self.save_settings(replace(self.settings, pet_size=size)):
            self.window.settings_page.pet_size.setValue(size)
            self.window.settings_page.show_status("设置已保存")
        else:
            QMessageBox.warning(self.pet, "桌宠大小", "无法保存桌宠大小，请检查本地数据目录权限。")

    @Slot()
    def open_workbench_from_pet(self):
        self.pet.panel.hide()
        self.window.navigate("home")
        self.window.restore()

    @Slot()
    def open_monitor_from_pet(self):
        self.pet.panel.hide()
        self.window.navigate("monitor")
        self.window.restore()

    def refresh_theme(self) -> None:
        scheme = self.app.styleHints().colorScheme()
        use_dark = self.settings.theme == "dark" or (
            self.settings.theme == "system" and scheme == Qt.ColorScheme.Dark
        )
        theme = DARK if use_dark else LIGHT
        if self.window.theme == theme:
            return
        apply_theme(self.app, theme)
        self.window.set_theme(theme)
        self.pet.set_dark(use_dark)

    def schedule_geometry_save(self):
        if self.window.isVisible() and not self.window.isMinimized() and not self.window.isMaximized():
            self.queued_geometry = bytes(self.window.saveGeometry()).hex()
            self.geometry_timer.start()

    def save_window_geometry(self):
        if self.queued_geometry is None or self.queued_geometry == self.settings.window_geometry:
            return
        updated = replace(self.settings, window_geometry=self.queued_geometry)
        try:
            self.store.save(updated)
        except OSError:
            logging.getLogger(__name__).warning("Window placement could not be saved")
            return
        self.settings = updated
        self.window.settings = updated
        self.window.settings_page.saved = updated

    def save_settings(self, settings: Settings, *, quiet: bool = False) -> bool:
        if settings.pet_size != self.settings.pet_size:
            top = self.pet.resized_geometry(settings.pet_size).topLeft()
            settings = replace(settings, pet_position=(top.x(), top.y()))
        previous = self.settings
        hotkey_changed = settings.hotkeys != previous.hotkeys
        autostart_changed = settings.autostart != previous.autostart
        autostart_applied = False
        try:
            if hotkey_changed:
                self.desktop.keyboard.apply(settings.hotkeys)
            if autostart_changed:
                set_autostart(settings.autostart)
                autostart_applied = True
            self.store.save(settings)
        except HotkeyError as error:
            self.window.settings_page.hotkey_status.setText(str(error))
            self.window.settings_page.show_status(str(error), error=True)
            return False
        except OSError:
            try:
                if autostart_applied:
                    set_autostart(previous.autostart)
                if hotkey_changed:
                    self.desktop.keyboard.apply(previous.hotkeys)
            except (OSError, HotkeyError):
                logging.getLogger(__name__).warning("Runtime settings rollback failed")
            logging.getLogger(__name__).warning("Settings could not be saved")
            self.window.settings_page.show_status(
                "无法保存设置。请检查本地数据目录的权限和剩余空间。", error=True,
            )
            return False
        if settings.monitor_paused != self.settings.monitor_paused:
            self.metrics, self.groups, self.images = None, (), {}
        self.settings = settings
        self.window.settings = settings
        self.window.settings_page.saved = settings
        if hotkey_changed:
            self.window.settings_page.hotkey_status.clear()
        self.window.process_page.update_protection(settings.protected_paths)
        self.tray.pause.setChecked(settings.monitor_paused)
        self.tray.pet.setChecked(settings.pet_visible)
        self.pet.apply_preferences(settings)
        self.pet.setVisible(settings.pet_visible)
        self.refresh_theme()
        self.update_view()
        if not quiet:
            self.window.settings_page.show_status("设置已保存")
        return True

    def open_data(self) -> None:
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.paths.root))):
            self.window.settings_page.show_status("无法打开本地数据目录。", error=True)


def _show_startup_error(text: str) -> None:
    dialog = QMessageBox()
    dialog.setIcon(QMessageBox.Icon.Critical)
    dialog.setWindowTitle("DeskFlow")
    dialog.setText(text)
    dialog.addButton("关闭", QMessageBox.ButtonRole.AcceptRole)
    dialog.exec()


def run() -> int:
    try:
        set_process_identity()
    except OSError:
        logging.getLogger(__name__).warning("Process identity could not be set")
    background = "--background" in sys.argv[1:]
    app = QApplication([value for value in sys.argv if value != "--background"])
    app.setApplicationName("DeskFlow")
    app.setApplicationVersion(__version__)
    paths = AppPaths.for_current_user()
    logger = logging.getLogger("app")
    try:
        paths.prepare()
        gate = InstanceGate(paths, app)
        if not gate.claim():
            if background or gate.wake_existing():
                return 0
            _show_startup_error("DeskFlow 已在运行，但没有响应唤起请求。可从系统托盘打开。")
            return 1
        logger = configure_logging(paths.log)
        deskflow = DeskFlow(app, paths)
        gate.activated.connect(deskflow.window.restore)
    except WorkspaceError as error:
        logger.error("Workspace validation failed")
        _show_startup_error(str(error))
        return 1
    except (OSError, sqlite3.Error) as error:
        logger.error("Local startup failed (%s)", type(error).__name__)
        _show_startup_error("无法初始化本地工作区。请检查数据目录权限、磁盘空间和数据库状态。")
        return 1
    except Exception as error:
        logger.error("Application startup failed (%s)", type(error).__name__)
        _show_startup_error("应用启动失败。可在本地日志中查看错误类型。")
        return 1

    def log_unhandled(error_type, _value, _traceback):
        logger.error("Unhandled application error (%s)", error_type.__name__)

    sys.excepthook = log_unhandled
    deskflow.show(background=background)
    logger.info("DeskFlow started")
    try:
        return app.exec()
    finally:
        gate.close()
        logger.info("DeskFlow stopped")
