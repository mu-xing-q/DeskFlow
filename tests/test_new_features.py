"""新增功能单元测试：桌面便利贴、常用语/安全剪贴板历史、桌宠番茄钟与提醒、整包备份、Mac Touch ID。"""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.application import DeskFlow
from app.core.paths import AppPaths
from app.core.settings import Settings, SettingsStore
from app.database.workspace import WorkspaceError, initialize_workspace
from app.modules.full_backup import export_full_backup, inspect_full_backup, restore_full_backup
from app.modules.snippets import HISTORY_LIMIT, SnippetStore
from app.modules.workspace_data import WorkspaceData
from app.security.vault_records import VaultError, new_record_id
from app.security.vault_store import VaultStore
from app.ui.pet_companion import PetCompanion
from app.ui.sticky_notes import BOOKMARK_WIDTH, StickyStore


class NewFeaturesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def _make_paths(self) -> AppPaths:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        paths = AppPaths(Path(directory.name))
        paths.prepare()
        return paths

    def test_snippet_store_dedup_limit_and_pinning(self):
        paths = self._make_paths()
        store = SnippetStore(paths.snippets)
        for i in range(HISTORY_LIMIT + 5):
            self.assertTrue(store.record_clip(f"复制内容-{i}"))
        self.assertEqual(len(store.history), HISTORY_LIMIT)
        self.assertEqual(store.history[0]["content"], f"复制内容-{HISTORY_LIMIT + 4}")
        # 重复复制旧项提到最前，不重复占位
        self.assertTrue(store.record_clip("复制内容-10"))
        self.assertEqual(store.history[0]["content"], "复制内容-10")
        self.assertEqual(len(store.history), HISTORY_LIMIT)
        # 钉选为常用语并从历史移出
        hist_id = store.history[0]["id"]
        pinned = store.pin_from_history(hist_id, "收货地址", "生活")
        self.assertIsNotNone(pinned)
        self.assertEqual(pinned["title"], "收货地址")
        self.assertEqual(len(store.history), HISTORY_LIMIT - 1)
        # 清空历史不影响已钉选常用语
        removed = store.clear_history()
        self.assertEqual(removed, HISTORY_LIMIT - 1)
        self.assertEqual(len(store.history), 0)
        self.assertEqual(len(store.pinned), 1)
        # 重新加载验证持久化
        reloaded = SnippetStore(paths.snippets)
        self.assertEqual(reloaded.pinned[0]["content"], "复制内容-10")

    def test_snippets_page_skips_sensitive_vault_clipboard(self):
        paths = self._make_paths()
        flow = DeskFlow(self.app, paths)
        self.addCleanup(lambda: (
            flow.desktop.stop(), flow.vault.shutdown(), flow.stop_monitor(),
            flow.tray.hide(), flow.pet.dispose(), flow.window.hide(),
            flow.window.deleteLater(), flow.deleteLater(), QTest.qWait(1),
        ))
        page = flow.window.snippets_page

        class FakeVaultClip:
            def current_sequence(self):
                return 99

            def is_sensitive(self, text=None):
                return text == "super-secret-pass"

        page._vault_clipboard = FakeVaultClip()
        with patch.object(QApplication.clipboard(), "text", return_value="super-secret-pass"):
            page._capture_current_clipboard()
        self.assertEqual(page.store.history, [])

        with patch.object(QApplication.clipboard(), "text", return_value="北京市朝阳区测试路 88 号"):
            page._capture_current_clipboard()
        self.assertEqual(len(page.store.history), 1)
        self.assertEqual(page.store.history[0]["content"], "北京市朝阳区测试路 88 号")

    def test_sticky_notes_edit_sync_and_restart_restore(self):
        paths = self._make_paths()
        initialize_workspace(paths.workspace)
        flow = DeskFlow(self.app, paths)
        try:
            notes = flow.window.notes_page
            sticky = notes.create_sticky()
            self.assertIsNotNone(sticky)
            note_id = sticky.note_id
            sticky.set_color("mint")
            sticky.title_edit.setText("买牛奶提醒")
            sticky.body_edit.setPlainText("下班顺路买两盒鲜奶")
            self.assertTrue(sticky.flush())
            # 数据库已同步
            saved = flow.workspace.note(note_id)
            self.assertEqual(saved["title"], "买牛奶提醒")
            self.assertEqual(saved["body"], "下班顺路买两盒鲜奶")
            # 模拟退出软件：关闭便利贴但保留布局文件
            notes.close_floaters(persist=False)
            self.assertEqual(len(notes.floaters), 0)
            persisted = StickyStore(paths.stickies).load()
            self.assertEqual(len(persisted), 1)
            self.assertEqual(persisted[0]["note_id"], note_id)
            self.assertEqual(persisted[0]["color"], "mint")
            # 模拟下次启动自动恢复
            notes.restore_stickies()
            self.assertIn(note_id, notes.floaters)
            self.assertEqual(notes.floaters[note_id].color, "mint")
            self.assertEqual(notes.floaters[note_id].body_edit.toPlainText(), "下班顺路买两盒鲜奶")
            # 主动点 × 收起会从布局移除，但不删原备忘录
            notes.floaters[note_id].dismiss(remove_from_persist=True)
            QTest.qWait(10)
            self.assertEqual(StickyStore(paths.stickies).load(), [])
            self.assertIsNotNone(flow.workspace.note(note_id))
        finally:
            flow.desktop.stop()
            flow.vault.shutdown()
            flow.stop_monitor()
            flow.tray.hide()
            flow.pet.dispose()
            flow.window.hide()
            flow.window.deleteLater()
            flow.deleteLater()
            QTest.qWait(1)

    def test_sticky_bookmarks_dock_expand_and_restore(self):
        paths = self._make_paths()
        flow = DeskFlow(self.app, paths)
        notes = flow.window.notes_page
        try:
            area = self.app.primaryScreen().availableGeometry()
            geometry = QRect(area.left() + 100, area.top() + 90, 300, 265)
            first_id = flow.workspace.create_note(title="周会事项", body="准备演示")
            first = notes.open_sticky(first_id, geometry=geometry, focus=False)
            self.app.processEvents()

            def drag_note(sticky, destination):
                start = sticky.mapToGlobal(QPoint(95, 20))
                left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
                for event_type, position, button, buttons in (
                    (QEvent.Type.MouseButtonPress, start, left, left),
                    (QEvent.Type.MouseMove, destination, none, left),
                    (QEvent.Type.MouseButtonRelease, destination, left, none),
                ):
                    event = QMouseEvent(event_type, QPointF(sticky.mapFromGlobal(position)),
                                        QPointF(position), button, buttons, Qt.KeyboardModifier.NoModifier)
                    QApplication.sendEvent(sticky, event)

            drag_note(first, QPoint(area.left() + 8, area.top() + 110))
            self.assertTrue(first.collapsed)
            self.assertEqual(first.edge, "left")
            self.assertEqual(first.x(), area.left())
            self.assertEqual(first.width(), BOOKMARK_WIDTH)
            self.app.processEvents()
            self.assertEqual(first.bookmark.size(), first.size())
            self.assertIn("周会事项", first.bookmark.accessibleName())

            second_id = flow.workspace.create_note(title="另一个书签", body="演示")
            second = notes.open_sticky(second_id, geometry=geometry, focus=False)
            second.collapse_to_bookmark("left")
            self.assertFalse(first.geometry().intersects(second.geometry()))
            old_top = first.y()
            start = first.bookmark.mapToGlobal(first.bookmark.rect().center())
            end = start + QPoint(0, BOOKMARK_WIDTH * 4)
            left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
            for kind, position, button, buttons in (
                (QEvent.Type.MouseButtonPress, start, left, left),
                (QEvent.Type.MouseMove, end, none, left),
                (QEvent.Type.MouseButtonRelease, end, left, none),
            ):
                event = QMouseEvent(kind, QPointF(first.bookmark.mapFromGlobal(position)), QPointF(position),
                                    button, buttons, Qt.KeyboardModifier.NoModifier)
                QApplication.sendEvent(first.bookmark, event)
            self.assertTrue(first.collapsed)
            self.assertGreater(first.y(), old_top)
            first.set_bookmark_opacity(60)
            self.assertAlmostEqual(first.windowOpacity(), 0.6, places=2)
            dragged_top = first.y()
            notes.close_floaters(persist=False)
            notes.close_floaters(persist=False)
            notes.restore_stickies()
            first, second = notes.floaters[first_id], notes.floaters[second_id]
            self.assertTrue(first.collapsed and second.collapsed)
            self.assertFalse(first.geometry().intersects(second.geometry()))
            self.assertEqual(first.y(), dragged_top)
            self.assertAlmostEqual(first.windowOpacity(), 0.6, places=2)

            QTest.mouseClick(first.bookmark, Qt.MouseButton.LeftButton)
            self.assertFalse(first.collapsed)
            self.assertEqual(first.windowOpacity(), 1.0)
            self.assertEqual(first.size(), geometry.size())
            self.assertEqual(first.body_edit.toPlainText(), "准备演示")
            first.collapse_btn.click()
            self.assertTrue(first.collapsed)
            QTest.mouseClick(first.bookmark, Qt.MouseButton.LeftButton)
            drag_note(first, QPoint(area.right() - 8, area.top() + 130))
            self.assertTrue(first.collapsed)
            self.assertEqual(first.edge, "right")
            self.assertEqual(first.geometry().right(), area.right())
        finally:
            notes.close_floaters(persist=False)
            flow.desktop.stop()
            flow.vault.shutdown()
            flow.stop_monitor()
            flow.tray.hide()
            flow.pet.dispose()
            flow.window.hide()
            flow.window.deleteLater()
            flow.deleteLater()
            QTest.qWait(1)

    def test_pet_companion_pomodoro_and_reminders(self):
        companion = PetCompanion()
        spoken = []
        notified = []
        companion.speak_requested.connect(lambda text, ms: spoken.append(text))
        companion.notify_requested.connect(lambda title, body: notified.append((title, body)))
        companion.start_focus(1)
        self.assertEqual(companion.phase, "focus")
        self.assertEqual(companion.remaining, 60)
        companion.toggle_pause()
        self.assertTrue(companion.paused)
        companion._tick_pomo()
        self.assertEqual(companion.remaining, 60)
        companion.toggle_pause()
        companion.remaining = 1
        companion._tick_pomo()
        self.assertEqual(companion.phase, "idle")
        self.assertEqual(companion.done_today, 1)
        self.assertTrue(any("番茄专注完成" in t for t, _ in notified))

        companion.set_appearance("sponge")
        companion._fire_water()
        self.assertTrue(any("水" in line for line in spoken))
        companion.configure_reminders(water_on=True, water_min=30, eye_on=True, eye_min=20)
        self.assertTrue(companion._water_timer.isActive())
        self.assertTrue(companion._eye_timer.isActive())
        companion.stop_all()

    def test_full_backup_export_verify_tamper_and_restore(self):
        src = self._make_paths()
        initialize_workspace(src.workspace)
        ws = WorkspaceData(src.workspace)
        note_id = ws.create_note(title="整包测试笔记", body="跨设备同步内容")
        SnippetStore(src.snippets).add_snippet("发票抬头", "测试科技有限公司", "工作")
        StickyStore(src.stickies).save([{"note_id": note_id, "x": 120, "y": 130, "w": 300, "h": 260, "color": "sky", "pinned": True}])
        SettingsStore(src.settings).save(Settings(skin="sponge", theme="dark", water_reminder=True, water_interval=35, autostart=True))
        vault = VaultStore(src.vault, src.backups)
        self.addCleanup(vault.remove_local_pin)
        self.addCleanup(vault.remove_touch_id)
        session = vault.initialize("2468")
        rid = new_record_id()
        vault.save(session, {"types": {}, "records": {rid: {
            "title": "私密样例", "kind": "account",
            "fields": {"user": "alice", "password": "secret-value-99", "url": ""},
            "category": "", "tags": [], "favorite": False, "pinned": False, "notified": "",
        }}})

        bundle = src.backups / "full-test.zip"
        exported = export_full_backup(src, bundle)
        self.assertTrue(bundle.is_file())
        self.assertTrue(exported["has_vault"])
        # 确认压缩包中不包含明文密码
        raw_zip = bundle.read_bytes()
        self.assertNotIn(b"secret-value-99", raw_zip)
        info = inspect_full_backup(bundle)
        self.assertTrue(info["has_vault"] and info["has_snippets"] and info["has_stickies"] and info["has_settings"])

        # 篡改校验必须拒绝
        tampered = src.backups / "tampered.zip"
        with zipfile.ZipFile(bundle, "r") as zin, zipfile.ZipFile(tampered, "w") as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "snippets.json":
                    data = data + b" "
                zout.writestr(item.filename, data)
        with self.assertRaisesRegex(WorkspaceError, "校验失败"):
            inspect_full_backup(tampered)

        # 恢复到新目录：错误密码应中止且不污染目标工作区
        dst = self._make_paths()
        initialize_workspace(dst.workspace)
        with self.assertRaises(VaultError):
            restore_full_backup(dst, bundle, vault_password="9999")
        self.assertEqual(WorkspaceData(dst.workspace).notes(), [])

        # 正确密码完整恢复，且不覆盖本机强绑定的 autostart
        dst_vault = VaultStore(dst.vault, dst.backups)
        self.addCleanup(dst_vault.remove_local_pin)
        self.addCleanup(dst_vault.remove_touch_id)
        result = restore_full_backup(dst, bundle, vault_password="2468")
        self.assertTrue(result["vault_restored"])
        self.assertTrue(result["recovery"].is_file())
        self.assertEqual(WorkspaceData(dst.workspace).notes()[0]["title"], "整包测试笔记")
        self.assertEqual(SnippetStore(dst.snippets).pinned[0]["title"], "发票抬头")
        self.assertEqual(StickyStore(dst.stickies).load()[0]["color"], "sky")
        restored_settings = SettingsStore(dst.settings).load()
        self.assertEqual(restored_settings.skin, "sponge")
        self.assertEqual(restored_settings.theme, "dark")
        self.assertTrue(restored_settings.water_reminder)
        self.assertEqual(restored_settings.water_interval, 35)
        self.assertFalse(restored_settings.autostart)
        self.assertEqual(dst_vault.unlock("2468").data["records"][rid]["fields"]["password"], "secret-value-99")

    @unittest.skipUnless(sys.platform == "darwin", "Touch ID 仅在 macOS 上可用")
    def test_macos_touch_id_binding_roundtrip_with_mocked_prompt(self):
        paths = self._make_paths()
        store = VaultStore(paths.vault, paths.backups)
        self.addCleanup(store.remove_touch_id)
        session = store.initialize("8888")
        with patch("app.security.vault_store.can_use_touch_id", return_value=True):
            store.set_touch_id(session.envelope, "8888")
            self.assertTrue(store.has_touch_id())
            with patch("app.security.vault_store.authenticate_touch_id", return_value=(False, "已取消 Touch ID 验证。")):
                with self.assertRaisesRegex(VaultError, "取消"):
                    store.unlock_touch_id()
            with patch("app.security.vault_store.authenticate_touch_id", return_value=(True, "")):
                opened = store.unlock_touch_id()
                self.assertEqual(opened.data["records"], {})
                opened.forget()
            # 修改主密码自动失效旧指纹绑定
            store.change_password(session.envelope, "8888", "9999")
            self.assertFalse(store.has_touch_id())
