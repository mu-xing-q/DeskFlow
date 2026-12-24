from collections import deque
from dataclasses import dataclass
import os
import platform
import subprocess
import sys
import time

import psutil


def format_bytes(size: int | float | None) -> str:
    if size is None:
        return "—"
    for suffix in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or suffix == "TB":
            return f"{size:.1f} {suffix}"
        size /= 1024


def format_rate(size: float | None) -> str:
    return f"{format_bytes(size)}/秒" if size is not None else "—"


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, _ = divmod(max(0, int(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days} 天 {hours} 小时"
    if hours:
        return f"{hours} 小时 {minutes} 分钟"
    return f"{minutes} 分钟" if minutes else "不足 1 分钟"


@dataclass(frozen=True)
class Volume:
    mount: str
    free: int
    total: int


@dataclass(frozen=True)
class Metrics:
    cpu: float | None
    memory: float
    total_memory: int
    available_memory: int
    disk_read: float | None
    disk_write: float | None
    download: float | None
    upload: float | None
    uptime: float
    volumes: tuple[Volume, ...]
    cpu_name: str
    physical_cores: int | None
    logical_cores: int
    history: tuple[tuple[float, float | None, float], ...]
    installed_memory: int | None = None


@dataclass(frozen=True)
class CpuTimes:
    busy: float
    idle: float

    @property
    def total(self) -> float:
        return self.busy + self.idle


def read_cpu_times() -> CpuTimes:
    cores = psutil.cpu_times(percpu=True)
    # Windows 内核时间已包含 DPC 与中断；macOS/POSIX 需一并计入 nice
    busy = sum(core.user + core.system + getattr(core, "nice", 0.0) for core in cores)
    return CpuTimes(busy, sum(core.idle for core in cores))


def cpu_percent(previous, current) -> float | None:
    if previous is None:
        return None
    total = current.total - previous.total
    idle = current.idle - previous.idle
    if total <= 0 or idle < 0:
        return None
    return max(0., min(100., 100 * (total - idle) / total))


def rates(previous, current, elapsed: float) -> tuple[float | None, ...]:
    return tuple(
        (value - old) / elapsed
        if value is not None and old is not None and value >= old and elapsed > 0
        else None
        for old, value in zip(previous, current)
    )


class CpuAlert:
    def __init__(self, cooldown=300):
        self.cooldown = cooldown
        self.last_alert = None
        self.high_since = None

    def observe(self, now, cpu, threshold, duration, enabled):
        if not enabled or cpu is None or cpu < threshold:
            self.high_since = None
            return False
        if self.high_since is None:
            self.high_since = now
        if now - self.high_since < duration:
            return False
        if self.last_alert is not None and now - self.last_alert < self.cooldown:
            return False
        self.last_alert = now
        return True


def _cpu_name() -> str:
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
        except OSError:
            return "—"
    if sys.platform == "darwin":
        try:
            name = subprocess.check_output(
                ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                text=True, stderr=subprocess.DEVNULL, timeout=3,
            ).strip()
            if name:
                return name
        except (OSError, subprocess.SubprocessError):
            pass
    return platform.processor() or platform.machine() or "—"


def _installed_memory_bytes() -> int | None:
    if sys.platform == "win32":
        import ctypes
        from ctypes.wintypes import BOOL

        try:
            read = ctypes.WinDLL("kernel32").GetPhysicallyInstalledSystemMemory
            read.argtypes = (ctypes.POINTER(ctypes.c_ulonglong),)
            read.restype = BOOL
            kibibytes = ctypes.c_ulonglong()
            if read(ctypes.byref(kibibytes)) and kibibytes.value > 0:
                return kibibytes.value * 1024
        except (OSError, AttributeError):
            pass
    elif sys.platform == "darwin":
        try:
            capacity = int(subprocess.check_output(
                ["/usr/sbin/sysctl", "-n", "hw.memsize"],
                text=True, stderr=subprocess.DEVNULL, timeout=3,
            ))
            if capacity > 0:
                return capacity
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return None


def _volumes() -> tuple[Volume, ...]:
    result = []
    seen_mounts = set()
    for part in psutil.disk_partitions(all=False):
        opts = {item.strip() for item in part.opts.split(",") if item.strip()}
        if "remote" in opts or part.mountpoint.startswith("\\\\"):
            continue
        if sys.platform == "darwin":
            # 过滤 macOS APFS 内部系统辅助卷与 App Wrapper nullfs 挂载点
            if "dontbrowse" in opts or part.fstype in ("nullfs", "autofs", "devfs", "synthfs"):
                continue
            if part.mountpoint.startswith("/System/Volumes/") or part.mountpoint.startswith("/private/var/"):
                continue
        if part.mountpoint in seen_mounts:
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        seen_mounts.add(part.mountpoint)
        result.append(Volume(part.mountpoint, usage.free, usage.total))
    return tuple(result)


def _counter_pair(getter, first, second, **options):
    try:
        counters = getter(nowrap=False, **options)
    except (OSError, RuntimeError, psutil.Error):
        return {}
    return {
        name: (getattr(counter, first), getattr(counter, second))
        for name, counter in (counters or {}).items()
    }


def device_rates(previous, current, elapsed: float):
    readings = [rates(previous[name], current[name], elapsed) for name in current.keys() & previous.keys()]
    valid = ([value for value in column if value is not None] for column in zip(*readings))
    return tuple(sum(column) if column else None for column in valid) if readings else (None, None)


class MetricsSampler:
    def __init__(self):
        self.cpu_name = _cpu_name()
        self.installed_memory = _installed_memory_bytes()
        self.physical = psutil.cpu_count(logical=False)
        self.logical = psutil.cpu_count() or 1
        self.boot_time = psutil.boot_time()
        self.previous_cpu = None
        self.previous_disk = self.previous_network = {}
        self.sample_at = None
        self.volume_at = None
        self.volumes = ()
        self.history = deque(maxlen=301)

    def reset_interval(self):
        self.previous_cpu = None
        self.previous_disk = self.previous_network = {}
        self.sample_at = None
        self.history.clear()

    def sample(self) -> Metrics:
        now = time.monotonic()
        cpu = read_cpu_times()
        occupancy = cpu_percent(self.previous_cpu, cpu)
        self.previous_cpu = cpu
        memory = psutil.virtual_memory()
        disks = _counter_pair(psutil.disk_io_counters, "read_bytes", "write_bytes", perdisk=True)
        interfaces = _counter_pair(psutil.net_io_counters, "bytes_recv", "bytes_sent", pernic=True)
        elapsed = now - self.sample_at if self.sample_at is not None else 0
        read, write = device_rates(self.previous_disk, disks, elapsed)
        down, up = device_rates(self.previous_network, interfaces, elapsed)
        self.previous_disk, self.previous_network, self.sample_at = disks, interfaces, now
        if self.volume_at is None or now - self.volume_at >= 60:
            self.volumes = _volumes()
            self.volume_at = now
        self.history.append((now, occupancy, memory.percent))
        while self.history and now - self.history[0][0] > 300:
            self.history.popleft()
        return Metrics(
            occupancy, memory.percent, memory.total, memory.available, read, write, down, up,
            time.time() - self.boot_time, self.volumes, self.cpu_name,
            self.physical, self.logical, tuple(self.history), installed_memory=self.installed_memory,
        )
