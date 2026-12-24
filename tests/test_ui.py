from pathlib import Path
import re
import sqlite3
import sys
import time
from types import SimpleNamespace

if sys.platform == "win32":
    import win32gui
    from win32com.propsys import propsys, pscon
    from app.core.windows_shell import APP_USER_MODEL_ID, launch_command
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QEvent, QEventLoop, QPoint, QPointF, QTimer, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from app.core.application import DeskFlow
from app.core.paths import AppPaths
from app.core.settings import PAGES, Settings, SettingsStore
from app.modules.metrics import Volume
from app.modules.workspace_data import day_bounds, timestamp
from app.ui.pages.dashboard import Dashboard
from app.ui.pages.launcher import ShortcutEditor
from app.ui.pages.vault_editor import MasterDialog, RecordEditor
from app.ui.pet import EDGE_MARGIN, DesktopPet, PetSizeDialog
from app.ui.pet_art import ART_WIDTH
from app.ui.theme import DARK, LIGHT
from app.ui.window import MainWindow


class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.paths = AppPaths(Path(directory.name))
        self.paths.prepare()
        self.flow = DeskFlow(self.app, self.paths)
        self.addCleanup(self._dispose)
        self.flow.show()
        self.app.processEvents()

    def _dispose(self):
        self.flow.desktop.stop()
        self.flow.vault.shutdown()
        self.flow.stop_monitor()
        self.flow.tray.hide()
        self.flow.pet.dispose()
        self.flow.window.hide()
        self.flow.window.deleteLater()
        self.flow.deleteLater()
        QTest.qWait(1)

    def test_navigation_clock_and_localized_status(self):
        window = self.flow.window
        self.assertEqual(window.active_page, "home")
        self.assertTrue(window.dashboard.clock_timer.isActive())
        self.assertRegex(window.dashboard.time.text(), re.compile(r"^\d\d:\d\d:\d\d$"))
        for key, title in PAGES.items():
            QTest.mouseClick(window.nav_buttons[key], Qt.MouseButton.LeftButton)
            self.assertEqual(window.active_page, key)
            self.assertEqual(window.title.text(), title)
            self.assertTrue(window.pages[key].isVisible())
        self.assertFalse(window.dashboard.clock_timer.isActive())
        window.navigate("home")
        link, arrow = window.dashboard.link_buttons[0]
        self.app.processEvents()
        self.assertTrue(link.rect().contains(arrow.geometry()))
        QTest.mouseClick(link, Qt.MouseButton.LeftButton)
        self.assertEqual(window.active_page, "notes")

    def test_dashboard_shows_hardware_details_alongside_live_percentages(self):
        dashboard = Dashboard()
        self.addCleanup(dashboard.deleteLater)
        self.assertEqual(dashboard.cpu_model.text(), "处理器型号 —")
        self.assertEqual(dashboard.memory_usage.text(), "已用 —")
        sample = SimpleNamespace(
            cpu=23.0, memory=90.5, volumes=(
                Volume("volume A", 50 * 1024**3, 100 * 1024**3),
                Volume("volume B", 25 * 1024**3, 25 * 1024**3),
            ), cpu_name="Example   Core Ultra 7 155H",
            installed_memory=8 * 1024**3, total_memory=63 * 128 * 1024**2,
            available_memory=768 * 1024**2,
        )
        dashboard.render_metrics(sample, "实时采样")
        self.assertEqual(dashboard.metric_values["cpu"].text(), "23.0%")
        self.assertEqual(dashboard.metric_values["memory"].text(), "90.5%")
        self.assertEqual(dashboard.cpu_model.text(), "Example Core Ultra 7 155H")
        self.assertEqual(dashboard.memory_usage.text(), "已用 7.1 GB / 8.0 GB")
        self.assertIn("已安装 8.0 GB", dashboard.memory_usage.toolTip())
        self.assertEqual(dashboard.metric_values["disk"].text(), "60.0%")
        self.assertEqual(dashboard.disk_capacity.text(), "75.0 GB / 125.0 GB")
        sample.installed_memory = None
        dashboard.render_metrics(sample, "实时采样")
        self.assertEqual(dashboard.memory_usage.text(), "已用 7.1 GB / 7.9 GB")
        self.assertIn("系统可用总量 7.9 GB", dashboard.memory_usage.toolTip())
        sample.installed_memory = 8 * 1024**3
        dashboard.render_metrics(sample, "实时采样")
        dashboard.render_metrics(None, "性能采集已暂停")
        self.assertEqual(dashboard.metric_values["cpu"].text(), "—")
        self.assertEqual(dashboard.cpu_model.text(), "Example Core Ultra 7 155H")
        self.assertEqual(dashboard.memory_usage.text(), "已用 — / 8.0 GB")
        self.assertEqual(dashboard.disk_capacity.text(), "—")

    def test_settings_controls_save_and_apply_theme(self):
        window = self.flow.window
        window.navigate("settings")
        page = window.settings_page
        self.assertEqual(window.theme, LIGHT)
        page.theme.setCurrentIndex(page.theme.findData("dark"))
        page.startup.setCurrentIndex(page.startup.findData("launcher"))
        page.close_to_tray.setChecked(False)
        page._save()
        expected = Settings(theme="dark", startup_page="launcher", close_to_tray=False,
                            window_geometry=window.settings.window_geometry)
        self.assertEqual(SettingsStore(self.paths.settings).load(), expected)
        self.assertEqual(window.settings, expected)
        self.assertEqual(window.theme, DARK)
        self.assertEqual(page.status.text(), "设置已保存")

    def test_window_geometry_survives_restart(self):
        window = self.flow.window
        area = window.screen().availableGeometry()
        window.setGeometry(area.left() + 30, area.top() + 50, 800, 565)
        expected = window.geometry()
        self.flow.save_window_geometry()
        saved = SettingsStore(self.paths.settings).load().window_geometry
        self.assertTrue(saved)
        restored = MainWindow(self.flow.settings, self.paths.root, self.flow.workspace)
        self.addCleanup(restored.deleteLater)
        restored.apply_saved_geometry(saved)
        self.assertEqual(restored.geometry(), expected)

    @unittest.skipUnless(sys.platform == "win32", "Windows taskbar properties")
    def test_source_window_advertises_deskflow_taskbar_identity(self):
        window = self.flow.window
        store = propsys.SHGetPropertyStoreForWindow(int(window.winId()))
        self.assertEqual(store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue(), APP_USER_MODEL_ID)
        self.assertEqual(store.GetValue(pscon.PKEY_AppUserModel_RelaunchCommand).GetValue(), launch_command())
        resource = store.GetValue(pscon.PKEY_AppUserModel_RelaunchIconResource).GetValue()
        icon_path, index = resource.rsplit(",", 1)
        self.assertEqual(index, "0")
        self.assertEqual(Path(icon_path).parent, self.paths.root / "cache")
        self.assertTrue(Path(icon_path).is_file())
        self.assertEqual(self.flow.tray.icon().cacheKey(), window.windowIcon().cacheKey())
        self.flow.clear_taskbar()
        self.assertIsNone(store.GetValue(pscon.PKEY_AppUserModel_ID).GetValue())

    def test_live_page_filter_and_pause(self):
        window = self.flow.window
        window.navigate("processes")
        page = window.process_page
        if not page.tree.topLevelItemCount():
            loop = QEventLoop()
            self.flow.monitor_worker.processes_ready.connect(loop.quit)
            QTimer.singleShot(12000, loop.quit)
            loop.exec()
            self.flow.monitor_worker.processes_ready.disconnect(loop.quit)
        self.assertGreater(page.tree.topLevelItemCount(), 0)
        item = page.tree.topLevelItem(0)
        name = item.text(0).split("  ·")[0]
        page.search.setText("NoDeskFlowProcessWithThisName")
        QTest.qWait(240)
        self.assertTrue(item.isHidden())
        page.search.setText(name)
        QTest.qWait(240)
        self.assertFalse(item.isHidden())
        self.flow.set_paused(True)
        self.assertEqual(page.tree.topLevelItemCount(), 0)
        self.assertEqual(page.state.text(), "性能采集已暂停")
        self.assertTrue(SettingsStore(self.paths.settings).load().monitor_paused)

    def test_tray_when_native_tray_is_available(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.skipTest("No system tray in this test session")
        window = self.flow.window
        self.assertTrue(self.flow.tray.isVisible())
        self.assertFalse(window.close())
        self.assertFalse(window.isVisible())
        self.assertFalse(window.dashboard.clock_timer.isActive())
        self.flow.tray.menu.actions()[0].trigger()
        self.assertTrue(window.isVisible())
        self.flow.tray.menu.actions()[1].trigger()
        self.assertEqual(window.active_page, "settings")
        self.flow.tray.menu.actions()[-1].trigger()
        self.assertTrue(window.exit_requested)
        self.assertFalse(window.isVisible())

    def test_desktop_pet_stays_visible_with_main_hidden_and_has_live_panel(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.skipTest("No system tray in this test session")
        window, pet = self.flow.window, self.flow.pet
        self.assertTrue(pet.isVisible())
        self.assertTrue(pet.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertTrue(pet.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus)
        self.assertFalse(window.close())
        self.assertFalse(window.isVisible())
        self.assertTrue(pet.isVisible())
        QTest.mouseClick(pet, Qt.MouseButton.LeftButton, pos=pet.rect().center())
        self.assertTrue(pet.panel.isVisible())
        self.assertEqual(self.flow._view_mode(), "pet")
        self.flow.set_paused(True)
        self.assertEqual(pet.panel.status.text(), "性能采集已暂停")
        self.assertEqual(pet.panel.cpu.text(), "—")
        pet.panel.open_monitor.emit()
        self.assertTrue(window.isVisible())
        self.assertEqual(window.active_page, "monitor")
        self.assertFalse(pet.panel.isVisible())

    def test_pet_drag_snaps_and_preferences_restore(self):
        pet = self.flow.pet
        area = pet.screen().availableGeometry()
        point = pet.rect().center()
        global_press = pet.mapToGlobal(point)
        new_origin = QPoint(area.left() + EDGE_MARGIN + 8, area.top() + 100)
        destination = new_origin + point
        button = Qt.MouseButton.LeftButton
        empty = Qt.MouseButton.NoButton
        for event_type, global_point, changed, held in (
            (QEvent.Type.MouseButtonPress, global_press, button, button),
            (QEvent.Type.MouseMove, destination, empty, button),
            (QEvent.Type.MouseButtonRelease, destination, button, empty),
        ):
            event = QMouseEvent(
                event_type, QPointF(pet.mapFromGlobal(global_point)), QPointF(global_point),
                changed, held, Qt.KeyboardModifier.NoModifier,
            )
            self.app.sendEvent(pet, event)
        self.assertEqual(pet.pos(), QPoint(area.left() + EDGE_MARGIN, new_origin.y()))
        self.assertEqual(SettingsStore(self.paths.settings).load().pet_position, (pet.x(), pet.y()))
        self.assertFalse(pet.panel.isVisible())
        self.flow.tray.pet.trigger()
        self.assertFalse(pet.isVisible())
        stored = SettingsStore(self.paths.settings).load()
        self.assertFalse(stored.pet_visible)
        other = DesktopPet()
        self.addCleanup(other.dispose)
        other.apply_preferences(stored)
        self.assertEqual(other.pos(), pet.pos())
        self.flow.tray.pet.trigger()
        self.assertTrue(pet.isVisible())

    def test_pet_style_switches_and_persists_without_moving(self):
        pet = self.flow.pet
        saved_geometry = pet.geometry()
        self.assertEqual(pet.appearance, "mushroom")
        self.assertEqual(pet.panel.heading.text(), "小红菇")
        mushroom = pet.grab().toImage()
        pet.style_actions["seal"].trigger()
        self.assertEqual(pet.appearance, "seal")
        self.assertEqual(pet.panel.heading.text(), "糯糯")
        self.assertNotEqual(pet.grab().toImage(), mushroom)
        self.assertEqual(pet.geometry(), saved_geometry)
        self.assertEqual(SettingsStore(self.paths.settings).load().pet_style, "seal")
        self.assertEqual(self.flow.window.settings_page.pet_style.currentData(), "seal")
        restored = DesktopPet()
        self.addCleanup(restored.dispose)
        restored.apply_preferences(SettingsStore(self.paths.settings).load())
        self.assertEqual(restored.appearance, "seal")
        pet.style_actions["sponge"].trigger()
        self.assertEqual(pet.appearance, "sponge")
        self.assertEqual(pet.panel.heading.text(), "泡泡宝")
        self.assertNotEqual(pet.grab().toImage(), mushroom)
        pet.style_actions["mushroom"].trigger()
        self.assertTrue(pet.style_actions["mushroom"].isChecked())
        self.assertEqual(SettingsStore(self.paths.settings).load().pet_style, "mushroom")

    def test_skin_switches_and_persists_across_all_skins(self):
        window = self.flow.window
        self.assertEqual(window.theme.key, "paper")
        for key in ("mushroom", "sponge", "paper"):
            window.skin_dots[key].click()
            self.assertEqual(window.theme.key, key)
            self.assertEqual(window.settings_page.skin.currentData(), key)
            self.assertTrue(window.settings_page.skin_cards[key].isChecked())
            self.assertEqual(SettingsStore(self.paths.settings).load().skin, key)
            if key in ("mushroom", "sponge"):
                self.assertEqual(self.flow.pet.appearance, key)

    def test_pet_size_preview_cancel_and_save(self):
        pet = self.flow.pet
        original = pet.geometry()
        initial_preferences = SettingsStore(self.paths.settings).load()
        previews = []
        action = next(item for item in pet.menu.actions() if item.text() == "调整大小…")

        def preview(value, accept):
            dialog = next(item for item in pet.findChildren(PetSizeDialog) if item.isVisible())
            dialog.slider.setValue(value)
            previews.append((pet.width(), dialog.percent.value(), SettingsStore(self.paths.settings).load().pet_size))
            if accept:
                dialog.accept()
            else:
                dialog.reject()

        QTimer.singleShot(0, lambda: preview(157, False))
        action.trigger()
        self.assertEqual(previews, [(ART_WIDTH * 157 // 100, 157, 100)])
        self.assertEqual(pet.geometry(), original)
        after_cancel = SettingsStore(self.paths.settings).load()
        self.assertEqual(after_cancel.pet_size, initial_preferences.pet_size)
        self.assertEqual(after_cancel.pet_position, initial_preferences.pet_position)

        QTimer.singleShot(0, lambda: preview(137, True))
        action.trigger()
        self.assertEqual(previews[-1], (ART_WIDTH * 137 // 100, 137, 100))
        self.assertEqual(pet.width(), ART_WIDTH * 137 // 100)
        self.assertEqual(pet.geometry().bottomRight(), original.bottomRight())
        self.assertEqual(self.flow.window.settings_page.pet_size.value(), 137)
        settings = SettingsStore(self.paths.settings).load()
        self.assertEqual(settings.pet_size, 137)
        restored = DesktopPet()
        self.addCleanup(restored.dispose)
        restored.apply_preferences(settings)
        self.assertEqual(restored.geometry(), pet.geometry())

    def test_note_saves_before_navigation_and_appears_on_dashboard(self):
        window = self.flow.window
        window.navigate("notes")
        page = window.notes_page
        page.create_note()
        identifier = page.note_id
        page.title.setText("切换页面前保存")
        page.text.setPlainText("# 本地备忘录")
        page.tags.setText("示例,测试")
        self.assertTrue(page.dirty)
        self.assertTrue(window.navigate("home"))
        self.assertFalse(page.dirty)
        self.assertEqual(self.flow.workspace.note(identifier)["body"], "# 本地备忘录")
        self.assertEqual(window.dashboard.workspace_cards["notes"][1][0].text(), "切换页面前保存")
        window.dashboard.workspace_cards["notes"][1][0].click()
        self.assertEqual(window.active_page, "notes")
        self.assertEqual(page.note_id, identifier)
        page.toggle_preview()
        self.assertIn("本地备忘录", page.preview.toPlainText())
        page.remove_note()
        page.mode.setCurrentIndex(page.mode.findData("trash"))
        self.assertEqual(page.list.count(), 1)

    def test_failed_notes_save_retains_editor(self):
        window = self.flow.window
        window.navigate("notes")
        page = window.notes_page
        page.create_note()
        page.text.setPlainText("需要重试的内容")
        with patch.object(self.flow.workspace, "save_note", side_effect=sqlite3.OperationalError):
            self.assertFalse(window.navigate("home"))
        self.assertEqual(window.active_page, "notes")
        self.assertTrue(page.dirty)
        self.assertEqual(page.text.toPlainText(), "需要重试的内容")
        self.assertTrue(window.navigate("home"))
        self.assertEqual(self.flow.workspace.note(page.note_id)["body"], "需要重试的内容")

    def test_backup_export_from_settings_runs_and_finishes(self):
        window = self.flow.window
        window.navigate("settings")
        self.flow.workspace.create_note(title="从设置导出")
        target = self.paths.root / "backups" / "verify.json"
        with patch("app.ui.workspace_session.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            window.settings_page.workspace_transfer_requested.emit("export")
        job = self.flow.workspace_session.job
        self.assertIsNotNone(job)
        loop = QEventLoop()
        job.result.finished.connect(loop.quit)
        QTimer.singleShot(7000, loop.quit)
        loop.exec()
        self.assertFalse(window.workspace_busy)
        self.assertTrue(target.exists())
        self.assertIn("已导出", window.settings_page.status.text())

    def test_task_updates_pet_and_startup_reminders_dispatch_once(self):
        flow = self.flow
        flow.window.navigate("tasks")
        page = flow.window.tasks_page
        page.open_today()
        page.quick.setText("今日测试待办")
        page.quick_add()
        self.assertIn("1 项", flow.pet.panel.today.text())
        self.assertEqual(page.list.topLevelItemCount(), 1)
        task = flow.workspace.tasks("today")[0]
        self.assertLess(task["due_at"], day_bounds()[1])
        flow.workspace.save_task(
            title=task["title"], task_id=task["id"], due_at=task["due_at"], remind_at=timestamp() - 5,
        )
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), \
                patch.object(QSystemTrayIcon, "supportsMessages", return_value=True), \
                patch.object(flow.tray, "showMessage") as notify:
            flow.workspace_session.notify(startup=True)
            flow.workspace_session.notify()
        notify.assert_called_once()
        self.assertIn("补发", notify.call_args.args[0])
        page.list.setCurrentItem(page.list.topLevelItem(0))
        page.toggle_done()
        self.assertIn("0 项", flow.pet.panel.today.text())

    def test_launcher_requires_confirmation_before_running_command(self):
        window = self.flow.window
        window.navigate("launcher")
        cmd_target = r"C:\Test\script.ps1" if sys.platform == "win32" else "/tmp/script.sh"
        self.flow.workspace.save_shortcut(
            title="示例命令", kind="command", target=cmd_target, arguments="-Example",
            description="", tags="", category_id=None, favorite=False, pinned=False,
        )
        page = window.launcher_page
        page.refresh()
        row = self.flow.workspace.shortcuts()[0]
        with patch("app.ui.pages.launcher.confirm", return_value=False) as confirm, \
                patch("app.ui.pages.launcher.windows_open") as open_target:
            page.open_entry(row)
        confirm.assert_called_once()
        open_target.assert_not_called()
        self.assertFalse(self.flow.workspace.shortcuts(mode="recent"))
        with patch("app.ui.pages.launcher.confirm", return_value=True), \
                patch("app.ui.pages.launcher.windows_open") as open_target:
            self.assertTrue(page.open_entry(row))
        open_target.assert_called_once_with("command", row["target"], "-Example")
        self.assertEqual(self.flow.workspace.shortcuts(mode="recent")[0]["id"], row["id"])

    def test_website_editor_routes_to_its_saved_browser(self):
        page = self.flow.window.launcher_page
        with patch("app.modules.browser_targets._browser_path", return_value=Path("fixture.exe")):
            editor = ShortcutEditor(None, self.flow.workspace, page, browser_config=self.paths.browsers)
        self.addCleanup(editor.deleteLater)
        editor.target.setText("example.com/training")
        editor.browser.setCurrentIndex(editor.browser.findData("edge"))
        editor.favorite.setChecked(True)
        editor.save()
        row = self.flow.workspace.shortcuts(mode="favorite")[0]
        self.assertEqual(row["browser"], "edge")
        with patch("app.ui.workspace_widgets.open_in_browser") as launch:
            self.assertTrue(page.open_entry(row))
            launch.assert_called_once_with("edge", "https://example.com/training", self.paths.browsers)
        with patch("app.ui.workspace_widgets.open_in_browser") as launch:
            self.assertFalse(page.open_entry(dict(row, target="file:///secret.txt")))
            launch.assert_not_called()

    def _wait_for_vault(self):
        session = self.flow.vault
        if session.job is None:
            return
        loop = QEventLoop()
        session.job.result.finished.connect(loop.quit)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(12000)
        loop.exec()
        self.assertIsNone(session.job)

    def test_vault_lock_event_closes_editor_and_clears_sensitive_view(self):
        session = self.flow.vault
        page = self.flow.window.vault_page
        self.flow.window.navigate("vault")
        self.assertIsNotNone(session.guard.hwnd)

        def enter_master():
            dialog = page.current_dialog
            if isinstance(dialog, MasterDialog):
                dialog.inputs["new"].setText("fake GUI test password")
                dialog.inputs["check"].setText("fake GUI test password")
                dialog.check()

        QTimer.singleShot(0, enter_master)
        page.action.emit("initialize")
        self._wait_for_vault()
        self.assertIsNotNone(session.state)

        def save_record():
            dialog = page.current_dialog
            if isinstance(dialog, RecordEditor):
                dialog.title.setText("虚构保险库记录")
                dialog.inputs["password"].setText("fake GUI secret")
                dialog.inputs["url"].setText("https://example.com/login")
                dialog.browser.setCurrentIndex(dialog.browser.findData("chrome"))
                dialog.save()

        QTimer.singleShot(0, save_record)
        with patch("app.modules.browser_targets._browser_path", return_value=Path("fixture.exe")):
            page.action.emit("new")
        self._wait_for_vault()
        self.assertEqual(page.rows.topLevelItemCount(), 1)
        page.rows.setCurrentItem(page.rows.topLevelItem(0))
        with patch("app.ui.workspace_widgets.open_in_browser") as launch:
            session.open_website()
            launch.assert_called_once_with("chrome", "https://example.com/login", self.paths.browsers)
        page.search.setText("虚构")
        observed = []

        def post_lock():
            dialog = page.current_dialog
            if isinstance(dialog, RecordEditor):
                observed.append(dialog.inputs["password"].echoMode().name)
                dialog.reveal("password")
                if sys.platform == "win32":
                    win32gui.PostMessage(session.guard.hwnd, 0x02B1, 0x7, 0)
                else:
                    session.guard.trigger_lock_event()

        QTimer.singleShot(0, post_lock)
        fallback = QTimer()
        fallback.setSingleShot(True)
        fallback.timeout.connect(session.lock)
        fallback.start(2500)
        page.action.emit("edit")
        self.assertTrue(fallback.isActive(), "The native lock notification should have closed the editor")
        self.assertEqual(observed, ["Password"])
        self.assertIsNone(session.state)
        self.assertEqual(page.rows.topLevelItemCount(), 0)
        self.assertEqual(page.search.text(), "")
        self.assertEqual(page.stack.currentIndex(), 0)

    def test_vault_idle_and_inflight_unlock_cannot_reopen_locked_state(self):
        session = self.flow.vault
        session._launch("initialize", session.store.initialize, "fake async master password")
        session.lock()
        self._wait_for_vault()
        self.assertTrue(session.store.available())
        self.assertIsNone(session.state)
        session._launch("unlock", session.store.unlock, "fake async master password")
        self._wait_for_vault()
        self.assertIsNotNone(session.state)
        session.last_activity = time.monotonic() - 301
        session.tick()
        self.assertIsNone(session.state)

    def test_global_search_clears_private_titles_when_locked(self):
        session = self.flow.vault
        dialog = self.flow.desktop.search.dialog
        self.flow.workspace.create_note(title="独有查找项示例")
        session._launch("initialize", session.store.initialize, "fake search vault password")
        self._wait_for_vault()
        session._save({"types": {}, "records": {"a" * 32: {
            "title": "独有查找项私密", "kind": "private", "fields": {"notes": "不得进入搜索结果"},
            "category": "", "tags": [], "favorite": False, "pinned": False, "notified": "",
        }}})
        self._wait_for_vault()
        self.flow.desktop.open_search()
        dialog.query.setText("独有查找项")
        loop = QEventLoop()
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(600)
        loop.exec()
        visible = [dialog.results.item(index).text() for index in range(dialog.results.count())]
        self.assertTrue(any("独有查找项示例" in result for result in visible))
        self.assertTrue(any("独有查找项私密" in result for result in visible))
        self.assertFalse(any("不得进入搜索结果" in result for result in visible))
        session.lock()
        self.assertEqual(dialog.query.text(), "")
        self.assertFalse(any("私密" in dialog.results.item(i).text() for i in range(dialog.results.count())))

    def test_quick_capture_adds_today_task_without_switching_pages(self):
        desktop = self.flow.desktop
        desktop.window.navigate("home")

        def submit():
            dialog = self.app.activeModalWidget()
            dialog.input.setPlainText("快速录入测试事项")
            dialog.save.click()

        QTimer.singleShot(0, submit)
        desktop.capture("task")
        self.assertEqual(desktop.window.active_page, "home")
        self.assertTrue(any(row["title"] == "快速录入测试事项" for row in self.flow.workspace.tasks("today")))
        self.assertIn("1 项", self.flow.pet.panel.today.text())

    def test_clipboard_clear_only_own_sequence_and_marker(self):
        clipboard = self.flow.vault.clipboard
        formats = {}
        sequence = [0]
        cleared = []

        def empty():
            cleared.append(True)
            formats.clear()
            sequence[0] += 1

        def set_data(key, value):
            formats[key] = value
            sequence[0] += 1

        if sys.platform == "win32":
            with patch("app.security.windows_guards.win32clipboard.OpenClipboard"), \
                    patch("app.security.windows_guards.win32clipboard.CloseClipboard"), \
                    patch("app.security.windows_guards.win32clipboard.EmptyClipboard", side_effect=empty), \
                    patch("app.security.windows_guards.win32clipboard.SetClipboardData", side_effect=set_data), \
                    patch("app.security.windows_guards.win32clipboard.SetClipboardText", side_effect=lambda val, key: set_data(key, val)), \
                    patch("app.security.windows_guards.win32clipboard.IsClipboardFormatAvailable", side_effect=formats.__contains__), \
                    patch("app.security.windows_guards.win32clipboard.GetClipboardData", side_effect=formats.__getitem__), \
                    patch("app.security.windows_guards.user32.GetClipboardSequenceNumber", side_effect=lambda: sequence[0]):
                self.assertTrue(clipboard.copy("test secret only", 30))
                self.assertIn(clipboard.token, formats.values())
                clipboard.clear_owned()
                self.assertFalse(formats)
                self.assertTrue(clipboard.copy("test secret only", 30))
                # Even the same text and copied format markers remain untouched after a later write.
                sequence[0] += 1
                clipboard.clear_owned()
                self.assertIn("test secret only", formats.values())
                self.assertEqual(len(cleared), 3)
        elif sys.platform == "darwin":
            class FakePasteboard:
                def set_secret(self, text, token):
                    empty()
                    formats["text"] = text
                    formats["token"] = token
                    return sequence[0]

                def change_count(self):
                    return sequence[0]

                def read_token(self):
                    return formats.get("token")

                def clear(self):
                    empty()
                    return sequence[0]

            with patch("app.security.windows_guards.mac_pasteboard", FakePasteboard()):
                self.assertTrue(clipboard.copy("test secret only", 30))
                self.assertEqual(formats["token"], clipboard.token)
                clipboard.clear_owned()
                self.assertFalse(formats)
                self.assertTrue(clipboard.copy("test secret only", 30))
                # 即便内容和 token 相同，changeCount 变化后也不得误清后续剪贴板内容
                sequence[0] += 1
                clipboard.clear_owned()
                self.assertEqual(formats["text"], "test secret only")
                self.assertEqual(len(cleared), 3)

    def test_close_exits_when_tray_is_unavailable(self):
        window = self.flow.window
        signals = []
        window.exiting.connect(lambda: signals.append("exit"))
        with patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=False):
            self.assertTrue(window.close())
        self.assertEqual(signals, ["exit"])
        self.assertFalse(window.isVisible())
        self.assertFalse(self.flow.pet.isVisible())
