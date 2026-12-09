from datetime import date, datetime
from pathlib import Path
import logging
import sqlite3

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Slot, Signal
from PySide6.QtWidgets import QFileDialog, QSystemTrayIcon

from app.database.workspace import WorkspaceError
from app.modules.workspace_backup import transfer
from app.ui.workspace_widgets import confirm


class TransferResult(QObject):
    finished = Signal(str, bool)


class TransferJob(QRunnable):
    def __init__(self, workspace, backups, operation, path):
        super().__init__()
        self.workspace = workspace
        self.backups = backups
        self.operation = operation
        self.path = path
        self.result = TransferResult()

    def run(self):
        try:
            text = transfer(self.workspace, self.backups, self.operation, self.path)
        except WorkspaceError as error:
            self.result.finished.emit(str(error), False)
        except (OSError, sqlite3.Error, UnicodeError) as error:
            logging.getLogger(__name__).warning("Workspace transfer failed (%s)", type(error).__name__)
            self.result.finished.emit("无法完成备份操作。原工作区已保留，请检查文件、权限和磁盘空间。", False)
        else:
            self.result.finished.emit(text, True)


class WorkspaceSession(QObject):
    def __init__(self, data, paths, window, tray, pet, parent=None):
        super().__init__(parent)
        self.data = data
        self.paths = paths
        self.window = window
        self.tray = tray
        self.pet = pet
        self.last_page = None
        self.current_date = date.today()
        self.job = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.timer = QTimer(self, interval=20_000)
        self.timer.timeout.connect(self.tick)
        self.window.view_changed.connect(self.view_changed)
        self.window.settings_page.workspace_transfer_requested.connect(self.choose_transfer)
        self.window.dashboard.workspace_requested.connect(self.open_summary_entry)
        self.tray.new_note_requested.connect(self.new_note)
        self.tray.new_task_requested.connect(self.new_task)
        for page in (window.notes_page, window.tasks_page, window.launcher_page):
            page.changed.connect(self.refresh_summary)

    def start(self):
        self.refresh_summary()
        self.notify(startup=True)
        self.timer.start()

    def view_changed(self, *_):
        window = self.window
        if not window.isVisible() or window.isMinimized():
            self.last_page = None
            return
        page = window.active_page
        if page == self.last_page:
            return
        self.last_page = page
        if page == "home":
            self.refresh_summary()
        elif page == "notes":
            window.notes_page.refresh()
        elif page == "tasks":
            window.tasks_page.refresh()
        elif page == "launcher":
            window.launcher_page.refresh()

    def refresh_summary(self):
        try:
            today, count, notes, websites, apps = self.data.dashboard()
        except sqlite3.Error as error:
            logging.getLogger(__name__).warning("Workspace summary unavailable (%s)", type(error).__name__)
            self.pet.panel.today.setText("今日待办 —")
            return
        self.window.dashboard.render_workspace(today, count, notes, websites, apps)
        self.pet.panel.set_workspace(today, count, websites)

    def open_summary_entry(self, group, record):
        if group == "notes":
            if self.window.navigate("notes"):
                self.window.notes_page.open_note(record)
        elif group == "today":
            if self.window.navigate("tasks"):
                self.window.tasks_page.open_today(record)
        else:
            page = self.window.launcher_page
            if not page.open_entry(record):
                error = page.status.text()
                self.window.navigate("launcher")
                page.status.setText(error)

    def new_note(self):
        if not self.window.workspace_busy and self.window.navigate("notes"):
            self.window.restore()
            self.window.notes_page.create_note()

    def new_task(self):
        if not self.window.workspace_busy and self.window.navigate("tasks"):
            self.window.restore()
            self.window.tasks_page.quick.setFocus()

    @Slot()
    def tick(self):
        if self.job is not None:
            return
        local = date.today()
        if local != self.current_date:
            self.current_date = local
            self.refresh_summary()
        if self.last_page == "tasks":
            self.window.tasks_page.refresh()
        self.notify()

    def notify(self, *, startup=False):
        if not QSystemTrayIcon.isSystemTrayAvailable() or not QSystemTrayIcon.supportsMessages():
            return
        try:
            reminders = self.data.claim_reminders()
        except sqlite3.Error as error:
            logging.getLogger(__name__).warning("Task reminder check failed (%s)", type(error).__name__)
            return
        if not reminders:
            return
        title = "DeskFlow · 补发待办提醒" if startup else "DeskFlow · 待办提醒"
        names = "\n".join(row["title"][:70] for row in reminders[:4])
        count = len(reminders)
        if count > 4:
            names += f"\n另有 {count - 4} 项"
        self.tray.showMessage(title, names, QSystemTrayIcon.MessageIcon.Information)

    @Slot(str)
    def choose_transfer(self, operation):
        if self.job is not None or not self.window.notes_page.flush():
            return
        self.window.notes_page.flush_floaters()
        page = self.window.settings_page
        backups = self.paths.root / "backups"
        if operation == "export":
            initial = backups / f"DeskFlow-{datetime.now():%Y%m%d-%H%M%S}.json"
            selected, _ = QFileDialog.getSaveFileName(
                self.window, "导出普通工作区备份", str(initial), "DeskFlow 备份 (*.json)",
            )
        else:
            selected, _ = QFileDialog.getOpenFileName(
                self.window, "选择普通工作区备份", str(backups), "DeskFlow 备份 (*.json)",
            )
        if not selected:
            return
        if operation == "restore" and not confirm(
            self.window, "恢复普通工作区",
            "恢复会替换当前备忘录、待办和快捷导航。DeskFlow 会先把当前内容保存到备份目录。",
            "恢复备份",
        ):
            return
        filename = Path(selected)
        if operation == "export" and not filename.suffix:
            filename = filename.with_suffix(".json")
        page.show_status("正在处理普通工作区数据…")
        self.window.workspace_busy = True
        self.window.centralWidget().setEnabled(False)
        self.job = TransferJob(self.paths.workspace, backups, operation, filename)
        self.job.result.finished.connect(self.transfer_done)
        self.pool.start(self.job)

    @Slot(str, bool)
    def transfer_done(self, message, success):
        operation = self.job.operation
        self.job = None
        self.window.workspace_busy = False
        self.window.centralWidget().setEnabled(True)
        self.window.settings_page.show_status(message, error=not success)
        if success and operation != "export":
            notes = self.window.notes_page
            if operation == "restore":
                notes.close_floaters(persist=True)
                notes.load_note(None)
            notes.refresh(reload_editor=True)
            self.window.tasks_page.refresh()
            self.window.launcher_page.refresh()
            self.refresh_summary()
