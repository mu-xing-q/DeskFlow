import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

import psutil

from app.modules.metrics import CpuAlert, CpuTimes, MetricsSampler, cpu_percent, device_rates, rates
from app.modules.process_actions import ActionError, ProcessActions
from app.modules.processes import Identity, ProcessRow, ProcessSampler, group_rows, path_key
from app.modules.windows_processes import open_process, process_times


class SamplingTests(unittest.TestCase):
    def test_counter_deltas_and_first_sample(self):
        base = CpuTimes(12, 12)
        new = CpuTimes(16, 18)
        self.assertIsNone(cpu_percent(None, new))
        self.assertEqual(cpu_percent(base, new), 40)
        self.assertIsNone(cpu_percent(new, base))
        self.assertEqual(rates((100, 50, None, 20), (300, 30, 0, 20), 2), (100, None, None, 0))
        self.assertEqual(device_rates(
            {"old": (5, 5), "retained": (10, 20)},
            {"new": (900, 800), "retained": (20, 5)},
            2,
        ), (5, None))

    def test_alert_requires_sustained_load_then_honors_cooldown(self):
        alert = CpuAlert(cooldown=60)
        settings = (90, 10, True)
        self.assertFalse(alert.observe(0, 99, *settings))
        self.assertFalse(alert.observe(9, 99, *settings))
        self.assertTrue(alert.observe(10, 99, *settings))
        self.assertFalse(alert.observe(11, 20, *settings))
        self.assertFalse(alert.observe(12, 95, *settings))
        self.assertFalse(alert.observe(30, 95, *settings))
        self.assertTrue(alert.observe(70, 96, *settings))

    def test_grouping_requires_path_and_valid_parent_creation_time(self):
        def row(pid, parent, created, path):
            return ProcessRow(Identity(pid, created), parent, "test", path, 4, 100, "observed")

        if sys.platform == "win32":
            root = row(50, 0, 20, r"C:\apps\test.exe")
            joined = row(52, 50, 30, r"c:\Apps\Test.exe")
            other = row(53, 50, 40, r"C:\other\test.exe")
            reused = row(54, 50, 10, r"C:\apps\test.exe")
        else:
            root = row(50, 0, 20, "/Applications/Test.app/Contents/MacOS/test")
            joined = row(52, 50, 30, "/Applications/Test.app/Contents/MacOS/./test")
            other = row(53, 50, 40, "/Applications/Other.app/Contents/MacOS/test")
            reused = row(54, 50, 10, "/Applications/Test.app/Contents/MacOS/test")
        groups = {group.root.identity.pid: group for group in group_rows((root, joined, other, reused))}
        self.assertEqual(set(groups), {50, 53, 54})
        self.assertEqual(groups[50].members, (root, joined))
        self.assertEqual(groups[50].cpu, 8)
        self.assertEqual(groups[50].rss, 200)

    def test_live_memory_and_process_samples(self):
        metrics = MetricsSampler()
        first = metrics.sample()
        self.assertIsNone(first.cpu)
        time.sleep(0.15)
        second = metrics.sample()
        self.assertEqual(len(second.history), 2)
        self.assertGreater(second.total_memory, 0)
        self.assertLessEqual(second.available_memory, second.total_memory)
        self.assertGreaterEqual(second.cpu, 0)
        self.assertLessEqual(second.cpu, 100)
        sampler = ProcessSampler()
        sampler.sample()
        time.sleep(0.15)
        groups = sampler.sample()
        row = next(row for group in groups for row in group.members if row.identity.pid == os.getpid())
        self.assertGreater(row.rss, 0)
        self.assertTrue(row.path)
        self.assertGreaterEqual(row.cpu, 0)


class WindowsProcessActionTests(unittest.TestCase):
    def setUp(self):
        self.actions = ProcessActions()

    def _spawn(self, code, *args, gui=False, no_console=False):
        if sys.platform == "win32":
            executable = sys.executable if gui else sys._base_executable
            if no_console:
                executable = str(Path(executable).with_name("pythonw.exe"))
            kwargs = {"creationflags": subprocess.CREATE_NO_WINDOW}
        else:
            executable = sys.executable
            kwargs = {}
        child = subprocess.Popen([executable, "-c", code, *args], **kwargs)

        def cleanup():
            if child.poll() is None:
                try:
                    descendants = psutil.Process(child.pid).children(recursive=True)
                except psutil.NoSuchProcess:
                    descendants = ()
                for item in reversed(descendants):
                    try:
                        item.kill()
                    except psutil.NoSuchProcess:
                        pass
                child.kill()
                child.wait(timeout=5)

        self.addCleanup(cleanup)
        return child

    @staticmethod
    def _target(pid):
        with open_process(pid) as handle:
            return Identity(pid, process_times(handle)[0])

    @staticmethod
    def _read_ready(path):
        for _ in range(150):
            if path.exists():
                value = path.read_text(encoding="utf-8").strip()
                if value:
                    return int(value)
            time.sleep(0.04)
        raise AssertionError("The controlled test process did not become ready")

    def test_force_checks_identity_protection_and_own_process(self):
        child = self._spawn("import time; time.sleep(45)")
        target = self._target(child.pid)
        with self.assertRaisesRegex(ActionError, "身份已变化"):
            self.actions.force(Identity(target.pid, target.created - 1), ())
        with self.assertRaisesRegex(ActionError, "保护名单"):
            child_exe = sys._base_executable if sys.platform == "win32" else psutil.Process(child.pid).exe()
            self.actions.force(target, (path_key(child_exe),))
        with self.assertRaisesRegex(ActionError, "受到保护"):
            self.actions.force(self._target(os.getpid()), ())
        self.assertIsNone(child.poll())
        self.actions.force(target, ())
        expected_code = 1 if sys.platform == "win32" else -signal.SIGKILL
        self.assertEqual(child.wait(timeout=5), expected_code)

    def test_normal_close_reaches_real_window(self):
        with TemporaryDirectory() as directory:
            ready = Path(directory) / "ready.txt"
            child = self._spawn(
                "import os,sys; from pathlib import Path; "
                "from PySide6.QtWidgets import QApplication,QWidget; "
                "from PySide6.QtCore import QTimer; "
                "app=QApplication([]); window=QWidget(); window.setWindowTitle('DeskFlow test window'); "
                "window.resize(240,100); window.show(); "
                "QTimer.singleShot(0, lambda: Path(sys.argv[1]).write_text(str(os.getpid()))); "
                "sys.exit(app.exec())",
                str(ready), gui=True,
            )
            target = self._target(self._read_ready(ready))
            self.actions.close(target, ())
            self.assertEqual(child.wait(timeout=5), 0)

    def test_tree_cancels_when_members_change_and_only_acts_after_reconfirmation(self):
        with TemporaryDirectory() as directory:
            go = Path(directory) / "go"
            ready = Path(directory) / "ready"
            spawn_flag = ",creationflags=subprocess.CREATE_NO_WINDOW" if sys.platform == "win32" else ""
            root = self._spawn(
                "import pathlib,subprocess,sys,time\n"
                "go,ready=map(pathlib.Path,sys.argv[1:])\n"
                "while not go.exists(): time.sleep(.03)\n"
                f"child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(45)']{spawn_flag})\n"
                "ready.write_text(str(child.pid))\n"
                "child.wait()\n"
                "time.sleep(45)",
                str(go), str(ready), no_console=True,
            )
            target = self._target(root.pid)
            old_plan = self.actions.inspect_tree(target, ())
            self.assertEqual(old_plan.targets, (target,))
            go.touch()
            child_pid = self._read_ready(ready)
            child = psutil.Process(child_pid)
            with self.assertRaisesRegex(ActionError, "成员已变化"):
                self.actions.force_tree(old_plan, ())
            self.assertIsNone(root.poll())
            plan = self.actions.inspect_tree(target, ())
            self.assertEqual([member.pid for member in plan.targets], [root.pid, child_pid])
            self.actions.force_tree(plan, ())
            expected_code = 1 if sys.platform == "win32" else -signal.SIGKILL
            self.assertEqual(root.wait(timeout=5), expected_code)
            child.wait(timeout=5)
