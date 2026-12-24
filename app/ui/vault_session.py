from datetime import datetime
from pathlib import Path
import logging
import time

from PySide6.QtCore import QEvent, QObject, QRunnable, QThreadPool, QTimer, Qt, Signal, Slot
from PySide6.QtWidgets import QFileDialog, QSystemTrayIcon, QWidget

from app.database.workspace import WorkspaceError
from app.security.vault_records import VaultError, available_types, expired_unreported, new_record_id
from app.security.vault_store import OpenVault, VaultStore
from app.security.windows_guards import ProtectedClipboard, WindowsSessionGuard
from app.ui.pages.vault_editor import MasterDialog, RecordEditor, TypeEditor
from app.ui.workspace_widgets import confirm, perform, open_website


class VaultResult(QObject):
    finished = Signal(object, str)


class VaultTask(QRunnable):
    def __init__(self, method, args):
        super().__init__()
        self.method = method
        self.args = args
        self.result = VaultResult()

    def run(self):
        result = None
        error = ""
        try:
            result = self.method(*self.args)
        except VaultError as known:
            error = str(known)
        except Exception as failure:
            logging.getLogger(__name__).warning("Vault operation failed (%s)", type(failure).__name__)
            error = "无法完成保险库操作。请检查文件、访问权限和本地磁盘。"
        finally:
            self.args = ()
            self.method = None
        self.result.finished.emit(result, error)


class VaultSession(QObject):
    state_changed = Signal()
    ACTIVITY = {
        QEvent.Type.KeyPress, QEvent.Type.MouseButtonPress,
        QEvent.Type.Wheel, QEvent.Type.TouchBegin, QEvent.Type.InputMethod,
    }

    def __init__(self, app, window, tray, paths, parent=None):
        super().__init__(parent)
        self.app = app
        self.window = window
        self.page = window.vault_page
        self.tray = tray
        self.browser_config = paths.browsers
        self.store = VaultStore(paths.vault, paths.root / "backups")
        self.backup_marker = paths.root / "config" / "vault-last-backup.txt"
        self.state = None
        self.epoch = 0
        self.job = None
        self.job_epoch = -1
        self.job_kind = ""
        self.notice_count = 0
        self.last_activity = 0.0
        self.next_unlock_at = 0.0
        self.shutdown_started = False
        self.last_notice_check = 0.0

        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.clipboard = ProtectedClipboard(window, self)
        self.guard = WindowsSessionGuard(app, self.lock)
        self.idle = QTimer(self, interval=1000)
        self.idle.timeout.connect(self.tick)
        self.page.action.connect(self.handle)
        self.page.filter_changed.connect(self.refresh)
        self.window.view_changed.connect(self.visibility_changed)
        self.tray.lock_vault_requested.connect(self.lock)
        self.window.settings_page.vault_requested.connect(self.from_settings)
        self.app.installEventFilter(self)
        self.update_status()

    def start(self):
        self.guard.register(int(self.window.winId()))

    def eventFilter(self, watched, event):
        if self.state is not None and event.type() in self.ACTIVITY and isinstance(watched, QWidget):
            if watched is self.page or self.page.isAncestorOf(watched):
                self.last_activity = time.monotonic()
        return False

    def tick(self):
        if self.state is None:
            return
        now = time.monotonic()
        if now - self.last_activity >= self.window.settings.vault_lock_minutes * 60:
            self.lock()
        elif now - self.last_notice_check >= 60:
            self.check_expiry()

    def _last_backup_text(self, initialized: bool) -> str:
        if not initialized:
            return ""
        ts = None
        try:
            raw = self.backup_marker.read_text(encoding="utf-8").strip()
            if raw:
                ts = float(raw)
        except (OSError, ValueError):
            ts = None
        if ts is None and self.store.backups.is_dir():
            files = [p for p in self.store.backups.glob("*.dfvault") if not p.name.startswith("保险库恢复点-")]
            if files:
                ts = max(p.stat().st_mtime for p in files)
        if ts is None:
            return "备份状态：尚未导出过备份，建议存好记录后点「导出加密备份」留一份。"
        days = max(0, int((time.time() - ts) // 86400))
        date_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
        if days >= 30:
            return f"备份状态：上次备份在 {date_str}（已过 {days} 天），建议再备份一份。"
        return f"备份状态：上次备份于 {date_str}"

    def update_status(self):
        initialized = self.store.available()
        unlocked = self.state is not None
        self.page.set_state(initialized=initialized, unlocked=unlocked)
        self.page.indicate_pin(initialized and self.store.has_local_pin())
        self.page.indicate_touch_id(
            supported=self.store.supports_touch_id(),
            enabled=initialized and self.store.has_touch_id(),
        )
        backup_msg = self._last_backup_text(initialized)
        self.page.backup_hint.setText(backup_msg)
        if initialized:
            extra = "支持在「安全与备份」中开启 Mac 指纹解锁，换电脑恢复需用主密码。" if self.store.supports_touch_id() else "请将主密码另记在安全处，换电脑恢复需用主密码。"
            self.page.locked_backup_tip.setText(f"{backup_msg}\n{extra}")
        else:
            extra = "设置完成后可在 Mac 上开启 Touch ID 指纹一键解锁。" if self.store.supports_touch_id() else "请将主密码另记在安全处，并定期导出加密备份。"
            self.page.locked_backup_tip.setText(f"小提醒：主密码最低 4 位即可设置。{extra}")
        self.window.dashboard.vault_status.setText(
            "已解锁" if unlocked else ("已锁定" if initialized else "尚未设置主密码")
        )

    def refresh(self):
        if self.state is not None:
            self.page.render(self.state.data)

    def visibility_changed(self):
        if not self.window.isVisible() or self.window.isMinimized():
            self.lock()

    @Slot()
    def lock(self):
        # A stale worker result must never unlock the vault after a session event.
        self.epoch += 1
        was_unlocked = self.state is not None
        if was_unlocked:
            self.state.forget()
            self.state = None
        self.notice_count = 0
        self.idle.stop()
        self.page.wipe()
        self.clipboard.clear_owned()
        self.update_status()
        if was_unlocked:
            self.page.status.setText("保险库已锁定。")
            self.state_changed.emit()

    def from_settings(self, operation):
        if operation == "lock":
            self.lock()
            self.window.settings_page.show_status("保险库已锁定。")
            return
        self.window.navigate("vault")
        if operation != "open":
            self.handle(operation)

    def _dialog(self, dialog, value):
        self.page.current_dialog = dialog
        accepted = dialog.exec()
        result = value() if accepted else None
        self.page.current_dialog = None
        dialog.wipe()
        dialog.deleteLater()
        return result

    def _master(self, operation):
        dialog = MasterDialog(self.page, operation)
        return self._dialog(dialog, dialog.passwords)

    def _launch(self, kind, method, *args):
        if self.job is not None or self.shutdown_started:
            return
        self.job_kind = kind
        self.job_epoch = self.epoch
        self.page.set_busy(True)
        self.page.status.setText("正在处理…")
        self.job = VaultTask(method, args)
        self.job.result.finished.connect(self.completed)
        self.pool.start(self.job)

    @Slot(object, str)
    def completed(self, result, error):
        kind, epoch = self.job_kind, self.job_epoch
        self.job = None
        self.page.set_busy(False)
        if epoch != self.epoch or self.shutdown_started:
            if isinstance(result, OpenVault):
                result.forget()
            self.update_status()
            return
        if error:
            if kind in ("unlock", "pin_unlock", "bio_unlock"):
                self.next_unlock_at = time.monotonic() + 1
            self.page.status.setText(error)
            self.update_status()
            return
        if isinstance(result, OpenVault):
            if self.state is not None:
                self.state.forget()
            self.state = result
            if kind in ("initialize", "unlock", "pin_unlock", "bio_unlock"):
                self.last_activity = time.monotonic()
                self.idle.start()
            self.update_status()
            self.refresh()
            self.page.status.setText("保险库已解锁。" if kind in ("unlock", "pin_unlock", "bio_unlock") else "已保存。")
            if kind == "notice":
                count, self.notice_count = self.notice_count, 0
                self.tray.showMessage("DeskFlow · 保险库到期提醒",
                                      f"有 {count} 项订阅已到期，可在保险库中查看。",
                                      QSystemTrayIcon.MessageIcon.Information)
            if kind in ("initialize", "unlock", "pin_unlock", "bio_unlock"):
                self.state_changed.emit()
                self.check_expiry()
            return
        if kind in ("rotate", "restore"):
            self.lock()
            text = "已更新主密码，请重新解锁。" if kind == "rotate" else "已恢复加密备份，请使用备份的主密码解锁。"
            if kind == "restore" and result is not None:
                text += f" 原保险库已保存为 {result.name}。"
            self.page.status.setText(text)
        elif kind == "export":
            try:
                self.backup_marker.write_text(str(time.time()), encoding="utf-8")
            except OSError:
                pass
            self.update_status()
            self.page.status.setText("加密备份已导出。")
        elif kind in ("pin_setup", "pin_remove"):
            self.update_status()
            self.page.status.setText("已设置本机 PIN。" if kind == "pin_setup" else "已移除本机 PIN。")
        elif kind in ("bio_setup", "bio_remove"):
            self.update_status()
            self.page.status.setText("已开启 Touch ID 指纹解锁，下次可直接按指纹打开。" if kind == "bio_setup" else "已关闭 Touch ID 指纹解锁。")

    def _save(self, data, kind="save"):
        session = OpenVault(self.state.key, self.state.envelope, dict(self.state.data))

        def persist():
            try:
                self.store.save(session, data)
                return session
            except Exception:
                session.forget()
                raise

        self._launch(kind, persist)

    def copy_secret(self, value):
        if self.state is not None and value:
            ok = self.clipboard.copy(value, self.window.settings.vault_clip_seconds)
            text = "已复制，将自动清除仍属于保险库的剪贴板内容。" if ok else "剪贴板暂时不可用。"
            self.page.status.setText(text)
            current = self.page.current_dialog
            if isinstance(current, RecordEditor):
                current.status.setText(text)

    def check_expiry(self):
        self.last_notice_check = time.monotonic()
        if self.state is None or self.job is not None or self.app.activeModalWidget() is not None:
            return
        if not QSystemTrayIcon.isSystemTrayAvailable() or not QSystemTrayIcon.supportsMessages():
            return
        due = expired_unreported(self.state.data)
        if due:
            data = dict(self.state.data)
            data["records"] = dict(data["records"])
            for key, expiration in due:
                data["records"][key] = {**data["records"][key], "notified": expiration}
            self.notice_count = len(due)
            self._save(data, "notice")

    def handle(self, operation):
        if operation == "lock":
            self.lock()
            return
        if self.job is not None or self.shutdown_started:
            return
        if operation in ("initialize", "unlock", "pin_unlock", "bio_unlock"):
            self.authenticate(operation)
            return
        if operation == "restore":
            self.restore()
            return
        if self.state is None:
            self.page.status.setText("请先解锁保险库。")
            return
        self.last_activity = time.monotonic()
        if operation == "export":
            self.export()
        elif operation == "pin_setup":
            values = self._master("pin_setup")
            if values and self.state is not None:
                self._launch("pin_setup", self.store.set_local_pin, self.state.envelope, *values)
        elif operation == "pin_remove":
            self._launch("pin_remove", self.store.remove_local_pin)
        elif operation == "bio_setup":
            values = self._master("bio_setup")
            if values and self.state is not None:
                self._launch("bio_setup", self.store.set_touch_id, self.state.envelope, *values)
        elif operation == "bio_remove":
            self._launch("bio_remove", self.store.remove_touch_id)
        elif operation == "rotate":
            values = self._master("rotate")
            if values and self.state is not None:
                self._launch("rotate", self.store.change_password, self.state.envelope, *values)
        elif operation in ("new", "edit"):
            self.edit(operation == "new")
        elif operation == "type":
            self.add_type()
        elif operation == "delete":
            identifier = self.page.selected()
            if identifier and confirm(self.page, "删除私密记录", "删除选中的保险库记录？", "删除记录"):
                if self.state is not None and identifier in self.state.data["records"]:
                    data = dict(self.state.data)
                    data["records"] = dict(data["records"])
                    del data["records"][identifier]
                    self._save(data)
        elif operation == "website":
            self.open_website()
        elif operation in ("copy_user", "copy_secret"):
            self.quick_copy(operation == "copy_secret")

    def quick_copy(self, secret: bool):
        row = self.state.data["records"].get(self.page.selected())
        if row is None:
            return
        fields = row.get("fields") or {}
        if secret:
            keys = ("password", "secret", "pin", "code", "token", "key", "cvv", "number")
            value = next((fields.get(k) for k in keys if fields.get(k)), "")
            if not value:
                schema = available_types(self.state.data).get(row["kind"])
                if schema:
                    value = next(
                        (fields.get(f["key"]) for f in schema[1] if f.get("style") == "secret" and fields.get(f["key"])),
                        "",
                    )
            if not value:
                self.page.status.setText("这条记录里没有可复制的密码或密钥字段。")
                return
            self.copy_secret(str(value))
            return
        keys = ("user", "username", "account", "email", "phone", "id_number", "holder", "name")
        value = next((fields.get(k) for k in keys if fields.get(k)), "")
        if not value:
            self.page.status.setText("这条记录里没有可复制的账号字段。")
            return
        self.copy_secret(str(value))

    def authenticate(self, operation):
        if not self.window.isVisible() or self.window.isMinimized():
            return
        if time.monotonic() < self.next_unlock_at:
            return
        if not self.guard.register(int(self.window.winId())):
            self.page.status.setText("无法注册系统锁屏通知，保险库暂时不可用。")
            return
        if operation == "bio_unlock":
            self._launch("bio_unlock", self.store.unlock_touch_id)
            return
        values = self._master(operation)
        if values:
            method = {
                "initialize": self.store.initialize, "unlock": self.store.unlock, "pin_unlock": self.store.unlock_local,
            }[operation]
            self._launch(operation, method, *values)

    def edit(self, new):
        identifier = new_record_id() if new else self.page.selected()
        if identifier is None:
            return
        row = None if new else self.state.data["records"].get(identifier)
        if not new and row is None:
            return
        kind = self.page.kind.currentData() if new else row["kind"]
        schema = available_types(self.state.data)
        if kind not in schema:
            return
        dialog = RecordEditor(self.page, kind, schema[kind], row, browser_config=self.browser_config)
        dialog.copy_requested.connect(self.copy_secret)
        result = self._dialog(dialog, lambda: dialog.value)
        if result is not None and self.state is not None:
            data = dict(self.state.data)
            data["records"] = {**data["records"], identifier: result}
            self._save(data)

    def add_type(self):
        dialog = TypeEditor(self.page)
        result = self._dialog(dialog, lambda: dialog.value)
        if result is not None and self.state is not None:
            if any(name == result["title"] for name, _ in available_types(self.state.data).values()):
                self.page.status.setText("该类型名称已存在。")
                return
            data = dict(self.state.data)
            data["types"] = {**data["types"], new_record_id(): result}
            self._save(data)

    def search_titles(self):
        if self.state is None:
            return ()
        return tuple((key, row["title"]) for key, row in self.state.data["records"].items())

    def open_from_search(self, identifier):
        if self.state is None or identifier not in self.state.data["records"]:
            return
        self.page.search.clear()
        for selector in (self.page.types, self.page.categories, self.page.view):
            selector.setCurrentIndex(0)
        self.refresh()
        for index in range(self.page.rows.topLevelItemCount()):
            item = self.page.rows.topLevelItem(index)
            if item.data(0, Qt.ItemDataRole.UserRole) == identifier:
                self.page.rows.setCurrentItem(item)
                self.edit(False)
                break

    def open_website(self):
        if self.state is None:
            return
        row = self.state.data["records"].get(self.page.selected())
        if row is None:
            return
        target = row["fields"].get("url", "")
        if not target.strip():
            self.page.status.setText("此记录没有可打开的 HTTP 或 HTTPS 网址。")
            return
        perform(self.page.status, open_website, target, row.get("browser", ""), self.browser_config)

    def export(self):
        name = self.store.backups / "DeskFlow-保险库.dfvault"
        selected, _ = QFileDialog.getSaveFileName(
            self.page, "导出加密备份", str(name), "DeskFlow 加密保险库 (*.dfvault)"
        )
        if selected and self.state is not None:
            path = Path(selected)
            if not path.suffix:
                path = path.with_suffix(".dfvault")
            self._launch("export", self.store.export, self.state.envelope, path)

    def restore(self):
        selected, _ = QFileDialog.getOpenFileName(
            self.page, "打开加密备份", str(self.store.backups), "DeskFlow 加密保险库 (*.dfvault)"
        )
        if not selected:
            return
        if self.store.available() and not confirm(
            self.page, "恢复保险库", "验证备份后将替换当前保险库。当前加密文件会另存为恢复点。", "继续恢复",
        ):
            return
        values = self._master("restore")
        if values:
            self._launch("restore", self.store.restore, Path(selected), *values)

    @Slot()
    def shutdown(self):
        if self.shutdown_started:
            return
        self.shutdown_started = True
        self.app.removeEventFilter(self)
        self.lock()
        self.guard.unregister()
        self.pool.waitForDone()
