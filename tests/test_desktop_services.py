from pathlib import Path
import plistlib
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    import win32gui
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QWidget

from app.core.autostart import set_autostart
from app.core.hotkeys import ACTION_IDS, HotkeyError, WindowsHotkeys, parse_shortcut
from app.core.instance import InstanceGate
from app.core.paths import AppPaths
from app.database.workspace import initialize_workspace
from app.modules.cross_search import Match, process_matches, ranked, title_score, workspace_matches
from app.modules.workspace_data import WorkspaceData


class DesktopServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def test_single_instance_wakes_primary_and_releases_lock(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        paths = AppPaths(Path(temp.name))
        paths.prepare()
        first, second = InstanceGate(paths), InstanceGate(paths)
        self.addCleanup(second.close)
        self.addCleanup(first.close)
        self.assertTrue(first.claim())
        self.assertFalse(second.claim())
        events = []
        loop = QEventLoop()
        first.activated.connect(lambda: events.append("wake"))
        first.activated.connect(loop.quit)
        self.assertTrue(second.wake_existing())
        timer = QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)
        timer.start(3000)
        if not events:
            loop.exec()
        self.assertEqual(events, ["wake"])
        first.close()
        self.assertTrue(second.claim())
        second.close()

    def test_shortcut_parsing_rejects_sequences_and_bare_keys(self):
        if sys.platform == "win32":
            self.assertEqual(parse_shortcut("Ctrl+Alt+Space"), (0x4003, 0x20))
            self.assertEqual(parse_shortcut("Ctrl+Shift+F11"), (0x4006, 0x7A))
        elif sys.platform == "darwin":
            self.assertEqual(parse_shortcut("Ctrl+Alt+Space"), (0x0900, 0x31))
            self.assertEqual(parse_shortcut("Meta+Alt+Space"), (0x1800, 0x31))
            self.assertEqual(parse_shortcut("Ctrl+Shift+F11"), (0x0300, 0x67))
        for value in ("K", "Ctrl+K, Ctrl+L", "Ctrl+F12", "Ctrl+"):
            with self.subTest(shortcut=value), self.assertRaises(HotkeyError):
                parse_shortcut(value)

    def test_windows_dispatch_and_conflict_preserve_binding(self):
        first, second = QWidget(), QWidget()
        first.show()
        second.show()
        seen = []
        primary = WindowsHotkeys(self.app, seen.append)
        peer = WindowsHotkeys(self.app, lambda *_: None)
        primary.open(int(first.winId()))
        peer.open(int(second.winId()))
        try:
            primary.apply((("search", "Ctrl+Alt+Shift+F10"),))
            peer.apply((("task", "Ctrl+Alt+Shift+F9"),))
        except HotkeyError as error:
            primary.close()
            peer.close()
            self.skipTest(str(error))
        try:
            with self.assertRaises(HotkeyError):
                peer.apply((("task", "Ctrl+Alt+Shift+F10"),))
            self.assertEqual(peer.bindings["task"], parse_shortcut("Ctrl+Alt+Shift+F9"))
            if sys.platform == "win32":
                win32gui.PostMessage(primary.hwnd, 0x0312, ACTION_IDS["search"], 0)
            else:
                self.assertTrue(primary.dispatch(ACTION_IDS["search"]))
            loop = QEventLoop()
            QTimer.singleShot(100, loop.quit)
            loop.exec()
            self.assertEqual(seen, ["search"])
        finally:
            primary.close()
            peer.close()
            first.close()
            second.close()

    @unittest.skipUnless(sys.platform == "darwin", "macOS LaunchAgent test")
    def test_macos_launch_agent_autostart(self):
        with TemporaryDirectory() as temp:
            plist_path = Path(temp) / "com.deskflow.app.plist"
            with patch("app.core.autostart.launch_agent_path", return_value=plist_path):
                set_autostart(True)
                self.assertTrue(plist_path.is_file())
                data = plistlib.loads(plist_path.read_bytes())
                self.assertEqual(data["Label"], "com.deskflow.app")
                self.assertTrue(data["RunAtLoad"])
                self.assertIn("--background", data["ProgramArguments"])
                set_autostart(False)
                self.assertFalse(plist_path.exists())

    def test_search_ranks_titles_and_covers_local_sources(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "workspace.db"
            initialize_workspace(path)
            data = WorkspaceData(path)
            data.create_note(title="项目清单", body="准备材料")
            data.create_note(title="措施", body="项目清单")
            data.save_task(title="项目分派")
            data.save_shortcut(title="项目入口", kind="website", target="https://example.com",
                               arguments="", description="", tags="测试", category_id=None,
                               favorite=False, pinned=False)
            matches = workspace_matches(data, "项目")
            self.assertEqual({m.kind for m in matches}, {"note", "task", "shortcut"})
            self.assertGreater(title_score("项目", "项目入口"), title_score("项目", "记录", "项目"))
            self.assertEqual(ranked([Match("note", "低", 1, 2), Match("task", "高", 2, 3)])[0].target, 2)
            self.assertEqual(process_matches([(832, "测试进程")], "832")[0].target, 832)
