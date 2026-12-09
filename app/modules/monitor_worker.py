from collections import OrderedDict
import logging
import os
import sys
import time

import psutil

from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtGui import QImage

if sys.platform == "win32":
    import pywintypes
    import win32file
    import win32gui

from app.core.settings import Settings
from app.modules.metrics import CpuAlert, MetricsSampler
from app.modules.processes import ProcessSampler
from app.modules.process_actions import ActionError, ProcessActions


class MonitorWorker(QObject):
    metrics_ready = Signal(object)
    processes_ready = Signal(object, object)
    alert = Signal(float)
    unavailable = Signal()
    action_complete = Signal(str)
    tree_ready = Signal(object)

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.mode = "off"
        self.metrics = None
        self.processes = ProcessSampler()
        self.actions = None
        self.alerts = CpuAlert()
        self.icons = OrderedDict()
        self._fixed_drives: dict[str, bool] = {}
        self.next_metrics = 0.0
        self.next_processes = 0.0
        self.timer = QTimer(self, singleShot=True)
        self.timer.timeout.connect(self._tick)

    @Slot(object, str)
    def configure(self, settings: Settings, mode: str):
        previous_settings = self.settings
        was_paused = previous_settings.monitor_paused
        if (
            previous_settings.cpu_alert != settings.cpu_alert
            or previous_settings.cpu_threshold != settings.cpu_threshold
            or previous_settings.alert_duration != settings.alert_duration
        ):
            self.alerts.high_since = None
        self.settings = settings
        previous, self.mode = self.mode, mode
        if settings.monitor_paused or mode == "off":
            self.timer.stop()
            if self.metrics is not None:
                self.metrics.reset_interval()
            self.alerts.high_since = None
            self.processes.reset_interval()
            return
        if previous != mode or was_paused:
            self.next_metrics = 0
            if mode in ("home", "processes", "pet") and (mode != previous or was_paused):
                self.next_processes = 0
            if mode not in ("home", "processes", "pet"):
                self.processes.reset_interval()
        self.timer.start(0)

    @Slot()
    def _tick(self):
        now = time.monotonic()
        metric_interval = self.settings.system_interval
        if self.mode == "hidden":
            metric_interval = max(15, metric_interval)
        needs_processes = self.mode in ("home", "processes", "pet")
        try:
            if now >= self.next_metrics:
                self.next_metrics = now + metric_interval
                if self.metrics is None:
                    self.metrics = MetricsSampler()
                last_sample = self.metrics.sample_at
                sample = self.metrics.sample()
                self.metrics_ready.emit(sample)
                if last_sample is not None and now - last_sample > metric_interval * 2.5:
                    self.alerts.high_since = None
                if self.alerts.observe(
                    now, sample.cpu, self.settings.cpu_threshold, self.settings.alert_duration,
                    self.settings.cpu_alert,
                ):
                    self.alert.emit(sample.cpu)
            if needs_processes and now >= self.next_processes:
                self.next_processes = now + self.settings.process_interval
                groups = self.processes.sample()
                icons = self._sample_icons(groups) if self.mode == "processes" else {}
                self.processes_ready.emit(groups, icons)
        except (OSError, RuntimeError, psutil.Error) as error:
            logging.getLogger(__name__).warning("System sampling failed (%s)", type(error).__name__)
            self.unavailable.emit()
        after = time.monotonic()
        deadlines = [self.next_metrics]
        if needs_processes:
            deadlines.append(self.next_processes)
        self.timer.start(max(100, int((min(deadlines) - after) * 1000)))

    def _sample_icons(self, groups):
        if sys.platform != "win32":
            # macOS 应用图标在 ProcessPage 主线程懒加载，跳过无效排序
            return {}
        result = {}
        budget = 10
        # 首次采样 CPU 尚为空时，按内存降序优先提取常见大软件图标
        priority = sorted(groups, key=lambda group: (group.cpu or 0, group.rss or 0), reverse=True)
        for group in priority:
            path = group.root.path
            if not path:
                continue
            if path not in self.icons and budget:
                self.icons[path] = self._load_icon(path)
                budget -= 1
            if path in self.icons:
                self.icons.move_to_end(path)
                if self.icons[path] is not None:
                    result[path] = self.icons[path]
        while len(self.icons) > 256:
            self.icons.popitem(last=False)
        return result

    def _is_fixed_drive(self, drive: str) -> bool:
        key = drive.casefold()
        cached = self._fixed_drives.get(key)
        if cached is not None:
            return cached
        try:
            fixed = bool(drive) and not drive.startswith("\\\\") and win32file.GetDriveType(drive + "\\") == win32file.DRIVE_FIXED
        except (OSError, pywintypes.error):
            fixed = False
        self._fixed_drives[key] = fixed
        return fixed

    def _load_icon(self, path):
        if sys.platform != "win32":
            return None
        drive, _ = os.path.splitdrive(path)
        try:
            if not self._is_fixed_drive(drive):
                return None
            large, small = win32gui.ExtractIconEx(path, 0, 1)
            try:
                candidates = small or large
                if candidates:
                    image = QImage.fromHICON(candidates[0])
                    return image if not image.isNull() else None
            finally:
                for handle in {*small, *large}:
                    win32gui.DestroyIcon(handle)
        except (OSError, pywintypes.error):
            pass
        return None

    @Slot(str, object)
    def request(self, operation, target):
        try:
            if self.actions is None:
                self.actions = ProcessActions()
            protected = self.settings.protected_paths
            if operation == "inspect":
                self.tree_ready.emit(self.actions.inspect_tree(target, protected))
                return
            action = {
                "close": self.actions.close,
                "force": self.actions.force,
                "tree": self.actions.force_tree,
            }[operation]
            self.action_complete.emit(action(target, protected))
            self.next_processes = 0
            if self.mode in ("home", "processes", "pet") and not self.settings.monitor_paused:
                self.timer.start(0)
        except ActionError as error:
            self.action_complete.emit(str(error))
