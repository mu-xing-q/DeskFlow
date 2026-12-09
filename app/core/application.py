from dataclasses import replace
from datetime import datetime
import logging
from pathlib import Path
import sqlite3
import sys

from PySide6.QtCore import QObject, QRunnable, QThread, QThreadPool, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QSystemTrayIcon

from app import __version__
from app.core.autostart import set_autostart
from app.core.diagnostics import configure_logging
from app.core.hotkeys import HotkeyError
from app.core.instance import InstanceGate
from app.core.paths import AppPaths
from app.core.settings import Settings, SettingsStore
from app.database.workspace import WorkspaceError, initialize_workspace
from app.modules.full_backup import export_full_backup, inspect_full_backup, restore_full_backup
from app.modules.monitor_worker import MonitorWorker
from app.modules.workspace_data import WorkspaceData
from app.security.vault_records import VaultError
from app.ui.app_icon import app_icon, write_app_icon
from app.ui.desktop_actions import DesktopActions
from app.ui.pages.vault_editor import MasterDialog
from app.ui.pet import DesktopPet
from app.ui.theme import DARK, LIGHT, apply_theme, resolve_theme
from app.ui.tray import TrayIcon
from app.ui.window import MainWindow
from app.ui.workspace_session import WorkspaceSession
from app.ui.workspace_widgets import confirm
from app.ui.vault_session import VaultSession

if sys.platform == "win32":
    import pywintypes
    from app.core.windows_shell import clear_window_identity, set_process_identity, set_window_identity


class _FullBackupResult(QObject):
    finished = Signal(str, object, str)  # (operation, result_dict_or_none, error_text)


class _FullBackupJob(QRunnable):
    def __init__(self, operation: str, paths: AppPaths, file_path: Path, vault_password: str | None = None):
        super().__init__()
        self.operation = operation
        self.paths = paths
        self.file_path = file_path
        self.vault_password = vault_password
        self.result = _FullBackupResult()

    def run(self):
        try:
            if self.operation == "export":
                info = export_full_backup(self.paths, self.file_path)
            else:
                info = restore_full_backup(self.paths, self.file_path, vault_password=self.vault_password)
        except (WorkspaceError, VaultError) as known:
            self.result.finished.emit(self.operation, None, str(known))
        except Exception as error:
            logging.getLogger(__name__).warning("Full backup failed (%s)", type(error).__name__)
            self.result.finished.emit(self.operation, None, "无法完成整包备份操作，原数据已保留，请检查文件与权限。")
        else:
            self.result.finished.emit(self.operation, info, "")
        finally:
            self.vault_password = None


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
        self.window.settings_page.skin_selected.connect(self.change_skin)
        self.window.settings_page.full_backup_requested.connect(self.handle_full_backup)
        self.window.skin_requested.connect(self.change_skin)
        self.window.settings_page.open_data_requested.connect(self.open_data)
        self.window.notes_page.set_sticky_store(paths.stickies)
        self.window.notes_page.sticky_open_main.connect(self._open_note_from_sticky)
        self.tray = TrayIcon(self.window)
        self.pet = DesktopPet()
        self.pet.apply_preferences(self.settings)
        self.pet.open_workbench.connect(self.open_workbench_from_pet)
        self.pet.open_monitor.connect(self.open_monitor_from_pet)
        self.pet.hide_requested.connect(lambda: self.set_pet_visible(False))
        self.pet.position_changed.connect(self.save_pet_position)
        self.pet.size_requested.connect(self.adjust_pet_size)
        self.pet.style_requested.connect(self.change_pet_style)
        self.pet.sticky_requested.connect(self._create_sticky_from_pet)
        self.pet.reminder_toggled.connect(self._toggle_pet_reminder)
        self.pet.notify_requested.connect(self._notify_from_pet)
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
        self.backup_pool = QThreadPool(self)
        self.backup_pool.setMaxThreadCount(1)
        self.full_backup_job = None
        self.queued_geometry = None
        self.geometry_timer = QTimer(self, singleShot=True, interval=450)
        self.geometry_timer.timeout.connect(self.save_window_geometry)
        self.window.geometry_changed.connect(self.schedule_geometry_save)
        self.window.view_changed.connect(self.update_view)
        app.aboutToQuit.connect(self.save_window_geometry)
        app.aboutToQuit.connect(self.clear_taskbar)
        app.aboutToQuit.connect(self.window.snippets_page.stop_watching)
        app.aboutToQuit.connect(lambda: self.window.notes_page.close_floaters(persist=False))
        app.aboutToQuit.connect(self.desktop.stop)
        app.aboutToQuit.connect(self.vault.shutdown)
        app.aboutToQuit.connect(self.stop_monitor)
        app.aboutToQuit.connect(self.tray.hide)
        app.aboutToQuit.connect(self.pet.dispose)
        app.styleHints().colorSchemeChanged.connect(self.refresh_theme)
        self.refresh_theme()

    def show(self, *, background=False) -> None:
        if sys.platform == "win32":
            self.configure_taskbar()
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
        self.window.snippets_page.attach_clipboard(self.app, self.vault.clipboard)
        self.window.notes_page.restore_stickies()

    def configure_taskbar(self) -> None:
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

    @Slot()
    def clear_taskbar(self):
        if self.taskbar_window is not None:
            clear_window_identity(self.taskbar_window)
            self.taskbar_window = None

    @Slot()
    def stop_monitor(self):
        self.window.snippets_page.stop_watching()
        self.window.notes_page.close_floaters(persist=False)
        if self.monitor_thread.isRunning():
            self.monitor_thread.quit()
            self.monitor_thread.wait()
        self.backup_pool.waitForDone()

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
            summary = f"共 {sum(len(group.members) for group in groups)} 个后台运行项" if groups else status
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

    @Slot(str)
    def change_skin(self, skin: str) -> None:
        if skin == self.settings.skin:
            return
        # 切换卡通主题时自动搭配对应桌宠造型（简约版保持用户当前桌宠）
        paired_pet = {"mushroom": "mushroom", "sponge": "sponge"}.get(skin, self.settings.pet_style)
        updated = replace(self.settings, skin=skin, pet_style=paired_pet)
        if self.save_settings(updated, quiet=True):
            self.window.settings_page.sync_skin_ui(skin)
            choice = self.window.settings_page.pet_style
            choice.setCurrentIndex(choice.findData(paired_pet))
            self.window.settings_page.show_status("已切换主题皮肤")
        else:
            self.window.settings_page.sync_skin_ui(self.settings.skin)

    def refresh_theme(self) -> None:
        scheme = self.app.styleHints().colorScheme()
        use_dark = self.settings.theme == "dark" or (
            self.settings.theme == "system" and scheme == Qt.ColorScheme.Dark
        )
        theme = resolve_theme(self.settings.skin, use_dark)
        if self.window.theme == theme:
            return
        apply_theme(self.app, theme)
        self.window.set_theme(theme)
        self.desktop.search.set_theme(theme)
        self.pet.set_theme(theme)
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

    @Slot(int)
    def _open_note_from_sticky(self, identifier: int) -> None:
        if self.window.workspace_busy:
            return
        if self.window.navigate("notes"):
            self.window.restore()
            self.window.notes_page.open_note(identifier)

    @Slot(object)
    def _create_sticky_from_pet(self, anchor) -> None:
        if self.window.workspace_busy:
            return
        self.window.notes_page.create_sticky(anchor=anchor)

    @Slot(str, bool)
    def _toggle_pet_reminder(self, kind: str, enabled: bool) -> None:
        if kind == "water":
            updated = replace(self.settings, water_reminder=enabled)
            label_text = f"已开启喝水提醒（每 {self.settings.water_interval} 分钟）" if enabled else "已关闭喝水提醒"
        else:
            updated = replace(self.settings, eye_reminder=enabled)
            label_text = f"已开启护眼提醒（每 {self.settings.eye_interval} 分钟）" if enabled else "已关闭护眼提醒"
        if self.save_settings(updated, quiet=True):
            self.window.settings_page.sync_reminders_ui(updated)
            self.pet.bubble.say(self.pet, label_text, duration_ms=4200)

    @Slot(str, str)
    def _notify_from_pet(self, title: str, message: str) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable() and QSystemTrayIcon.supportsMessages():
            self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information)

    @Slot(str)
    def handle_full_backup(self, operation: str) -> None:
        if self.window.workspace_busy or self.full_backup_job is not None or self.vault.job is not None:
            return
        if not self.window.notes_page.flush():
            return
        self.window.notes_page.flush_floaters()
        page = self.window.settings_page
        backups = self.paths.backups
        vault_password = None

        if operation == "export":
            initial = backups / f"DeskFlow-全量备份-{datetime.now():%Y%m%d-%H%M%S}.zip"
            selected, _ = QFileDialog.getSaveFileName(
                self.window, "一键整包备份", str(initial), "DeskFlow 整包备份 (*.zip)",
            )
            if not selected:
                return
            target = Path(selected)
            if not target.suffix:
                target = target.with_suffix(".zip")
            page.show_status("正在打包全部数据（保险库保持原加密格式）…")
        else:
            selected, _ = QFileDialog.getOpenFileName(
                self.window, "选择 DeskFlow 整包备份", str(backups), "DeskFlow 整包备份 (*.zip)",
            )
            if not selected:
                return
            target = Path(selected)
            try:
                summary = inspect_full_backup(target)
            except WorkspaceError as error:
                page.show_status(str(error), error=True)
                return
            created_tip = f"导出时间：{summary['created_at']}\n" if summary["created_at"] else ""
            if summary["has_vault"]:
                box = QMessageBox(self.window)
                box.setWindowTitle("从整包恢复")
                box.setIcon(QMessageBox.Icon.Question)
                box.setText(
                    f"{created_tip}此备份包包含普通工作区、常用语/便利贴以及加密保险库。\n"
                    "恢复前会自动把你当前数据存一份恢复点。"
                )
                btn_all = box.addButton("全部恢复（含保险库）", QMessageBox.ButtonRole.AcceptRole)
                btn_plain = box.addButton("仅恢复其他数据", QMessageBox.ButtonRole.ActionRole)
                btn_cancel = box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
                box.setDefaultButton(btn_all)
                box.exec()
                clicked = box.clickedButton()
                if clicked is btn_cancel or clicked is None:
                    return
                if clicked is btn_all:
                    dialog = MasterDialog(self.window, "restore")
                    accepted = dialog.exec()
                    values = dialog.passwords() if accepted else None
                    dialog.wipe()
                    dialog.deleteLater()
                    if not values:
                        return
                    vault_password = values[0]
            else:
                if not confirm(
                    self.window,
                    "从整包恢复",
                    f"{created_tip}将替换当前的备忘录、待办、快捷导航、常用语和便利贴（恢复前会自动备份当前数据）。",
                    "开始恢复",
                ):
                    return
            self.vault.lock()
            page.show_status("正在校验并恢复整包备份…")

        self.window.workspace_busy = True
        self.window.centralWidget().setEnabled(False)
        self.full_backup_job = _FullBackupJob(operation, self.paths, target, vault_password)
        self.full_backup_job.result.finished.connect(self._full_backup_done)
        self.backup_pool.start(self.full_backup_job)

    @Slot(str, object, str)
    def _full_backup_done(self, operation: str, info, error: str) -> None:
        self.full_backup_job = None
        self.window.workspace_busy = False
        self.window.centralWidget().setEnabled(True)
        page = self.window.settings_page
        if error:
            page.show_status(error, error=True)
            return
        if operation == "export":
            self.vault.update_status()
            items = "、".join(info["included"])
            page.show_status(f"整包备份已导出：{info['path'].name}（含 {items}）")
            return
        # 恢复完成：同步刷新设置、皮肤、桌宠、便利贴、常用语、工作区和保险库状态
        if info.get("settings_updated"):
            reloaded = self.store.load()
            self.settings = reloaded
            self.window.settings = reloaded
            page.sync_all_ui(reloaded)
            self.pet.apply_preferences(reloaded)
            self.pet.setVisible(reloaded.pet_visible)
            self.refresh_theme()
        notes = self.window.notes_page
        notes.close_floaters(persist=False, save_layout=False)
        notes.load_note(None)
        notes.refresh(reload_editor=True)
        notes.restore_stickies()
        self.window.tasks_page.refresh()
        self.window.launcher_page.refresh()
        self.window.snippets_page.reload_from_disk()
        self.workspace_session.refresh_summary()
        self.vault.update_status()
        extra = "；加密保险库已恢复，请用备份的主密码重新解锁" if info.get("vault_restored") else (
            "；当前保险库保持未动" if info.get("vault_skipped") else ""
        )
        page.show_status(f"整包恢复完成{extra}。原数据恢复点：{info['recovery'].name}")


def _show_startup_error(text: str) -> None:
    dialog = QMessageBox()
    dialog.setIcon(QMessageBox.Icon.Critical)
    dialog.setWindowTitle("DeskFlow")
    dialog.setText(text)
    dialog.addButton("关闭", QMessageBox.ButtonRole.AcceptRole)
    dialog.exec()


def run() -> int:
    if sys.platform == "win32":
        try:
            set_process_identity()
        except OSError:
            logging.getLogger(__name__).warning("Process identity could not be set")
    background = "--background" in sys.argv[1:]
    app = QApplication([value for value in sys.argv if value != "--background"])
    app.setApplicationName("DeskFlow")
    app.setApplicationVersion(__version__)
    if sys.platform == "darwin":
        app.setQuitOnLastWindowClosed(False)
    paths = AppPaths.for_current_user()
    logger = logging.getLogger("app")
    try:
        paths.prepare()
        gate = InstanceGate(paths, app)
        if not gate.claim():
            if background or gate.wake_existing():
                return 0
            tray_hint = "顶部菜单栏" if sys.platform == "darwin" else "系统托盘"
            _show_startup_error(f"DeskFlow 已在运行，但没有响应唤起请求。可从{tray_hint}打开。")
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
