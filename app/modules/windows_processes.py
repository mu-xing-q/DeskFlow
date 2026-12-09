"""跨平台进程元数据采样（Windows 使用 Toolhelp 枚举，macOS/POSIX 使用 psutil）。"""

from contextlib import contextmanager
from dataclasses import dataclass
import os
import sys


QUERY_LIMITED = 0x1000


@dataclass(frozen=True)
class NativeRow:
    pid: int
    ppid: int
    name: str
    created: float | None
    path: str
    cpu_seconds: float | None
    rss: int | None


if sys.platform == "win32":
    from ctypes import POINTER, Structure, WinDLL, WinError, byref, c_size_t, create_unicode_buffer, sizeof
    from ctypes.wintypes import BOOL, DWORD, FILETIME, HANDLE, LONG, LPWSTR, WCHAR

    import pywintypes
    import win32api

    SNAP_PROCESS = 0x00000002
    INVALID_HANDLE = HANDLE(-1).value

    class ProcessEntry(Structure):
        _fields_ = [
            ("size", DWORD), ("usage", DWORD), ("pid", DWORD), ("heap", c_size_t),
            ("module", DWORD), ("threads", DWORD), ("parent_pid", DWORD),
            ("priority", LONG), ("flags", DWORD), ("name", WCHAR * 260),
        ]

    class MemoryCounters(Structure):
        _fields_ = [
            ("size", DWORD), ("page_faults", DWORD), ("peak_rss", c_size_t),
            ("rss", c_size_t), ("peak_paged", c_size_t), ("paged", c_size_t),
            ("peak_nonpaged", c_size_t), ("nonpaged", c_size_t),
            ("pagefile", c_size_t), ("peak_pagefile", c_size_t),
        ]

    kernel = WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = (DWORD, DWORD)
    kernel.CreateToolhelp32Snapshot.restype = HANDLE
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = (HANDLE, POINTER(ProcessEntry))
    kernel.Process32FirstW.restype = kernel.Process32NextW.restype = BOOL
    kernel.CloseHandle.argtypes = (HANDLE,)
    kernel.CloseHandle.restype = BOOL
    kernel.GetProcessTimes.argtypes = (HANDLE, POINTER(FILETIME), POINTER(FILETIME), POINTER(FILETIME), POINTER(FILETIME))
    kernel.GetProcessTimes.restype = BOOL
    kernel.IsProcessCritical.argtypes = (HANDLE, POINTER(BOOL))
    kernel.IsProcessCritical.restype = BOOL
    kernel.QueryFullProcessImageNameW.argtypes = (HANDLE, DWORD, LPWSTR, POINTER(DWORD))
    kernel.QueryFullProcessImageNameW.restype = BOOL
    kernel.K32GetProcessMemoryInfo.argtypes = (HANDLE, POINTER(MemoryCounters), DWORD)
    kernel.K32GetProcessMemoryInfo.restype = BOOL

    @contextmanager
    def open_process(pid, rights=QUERY_LIMITED):
        handle = win32api.OpenProcess(rights, False, pid)
        try:
            yield handle
        finally:
            handle.Close()

    def _ticks(value: FILETIME) -> int:
        return (value.dwHighDateTime << 32) | value.dwLowDateTime

    def process_times(handle) -> tuple[float, float]:
        created, exit_time, kernel_time, user = (FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(int(handle), byref(created), byref(exit_time), byref(kernel_time), byref(user)):
            raise WinError()
        return (
            (_ticks(created) - 116444736000000000) / 10_000_000,
            (_ticks(kernel_time) + _ticks(user)) / 10_000_000,
        )

    def _query_image(handle, buffer) -> str:
        size = DWORD(len(buffer))
        if not kernel.QueryFullProcessImageNameW(int(handle), 0, buffer, byref(size)):
            raise WinError()
        return buffer.value

    def process_image(handle) -> str:
        return _query_image(handle, create_unicode_buffer(32768))

    def process_critical(handle) -> bool:
        flag = BOOL()
        if not kernel.IsProcessCritical(int(handle), byref(flag)):
            raise WinError()
        return bool(flag.value)

    def _process_ids():
        snapshot = kernel.CreateToolhelp32Snapshot(SNAP_PROCESS, 0)
        if snapshot == INVALID_HANDLE:
            raise WinError()
        processes = []
        try:
            entry = ProcessEntry()
            entry.size = sizeof(entry)
            if kernel.Process32FirstW(snapshot, byref(entry)):
                while True:
                    processes.append((entry.pid, entry.parent_pid, entry.name))
                    if not kernel.Process32NextW(snapshot, byref(entry)):
                        break
            else:
                raise WinError()
        finally:
            kernel.CloseHandle(snapshot)
        return processes

    # 记录无法读取路径的受限进程，避免每轮采样重复触发 Win32 API 与异常
    _win_failed_exe: set[tuple[int, float]] = set()

    def sample_process_table(paths: dict[tuple[int, float], str]) -> tuple[NativeRow, ...]:
        rows = []
        active_failed: set[tuple[int, float]] = set()
        # 复用 64KB 路径缓冲区与 ctypes 结构体，避免每轮采样为几百个进程反复分配堆内存
        path_buffer = create_unicode_buffer(32768)
        memory = MemoryCounters()
        memory.size = sizeof(memory)
        created_ft, exit_ft, kernel_ft, user_ft = (FILETIME() for _ in range(4))
        for pid, ppid, name in _process_ids():
            created, seconds, rss = None, None, None
            path = ""
            try:
                with open_process(pid) as handle:
                    raw_handle = int(handle)
                    if not kernel.GetProcessTimes(raw_handle, byref(created_ft), byref(exit_ft), byref(kernel_ft), byref(user_ft)):
                        raise WinError()
                    created = (_ticks(created_ft) - 116444736000000000) / 10_000_000
                    seconds = (_ticks(kernel_ft) + _ticks(user_ft)) / 10_000_000
                    key = (pid, created)
                    cached = paths.get(key)
                    if cached:
                        path = cached
                    elif key in _win_failed_exe:
                        active_failed.add(key)
                    else:
                        try:
                            path = _query_image(handle, path_buffer)
                        except OSError:
                            path = ""
                        if not path:
                            active_failed.add(key)
                    if kernel.K32GetProcessMemoryInfo(raw_handle, byref(memory), memory.size):
                        rss = memory.rss
            except (OSError, pywintypes.error):
                pass
            rows.append(NativeRow(pid, ppid, os.path.basename(path) or name, created, path, seconds, rss))
        _win_failed_exe.clear()
        _win_failed_exe.update(active_failed)
        return tuple(rows)

else:
    import psutil

    @contextmanager
    def open_process(pid, rights=QUERY_LIMITED):
        del rights
        yield psutil.Process(pid)

    def process_times(handle) -> tuple[float, float]:
        created = handle.create_time()
        cpu = handle.cpu_times()
        return created, float(cpu.user + cpu.system)

    def process_image(handle) -> str:
        return handle.exe() or ""

    def process_critical(handle) -> bool:
        return handle.pid in (0, 1)

    # 记录无法读取可执行路径的受限进程，避免每轮采样重复触发系统调用与异常
    _failed_exe: set[tuple[int, float]] = set()

    def sample_process_table(paths: dict[tuple[int, float], str]) -> tuple[NativeRow, ...]:
        rows = []
        active_failed: set[tuple[int, float]] = set()
        for proc in psutil.process_iter(["pid", "ppid", "name", "create_time", "cpu_times", "memory_info"]):
            info = proc.info
            pid = info.get("pid")
            if pid is None:
                continue
            ppid = info.get("ppid")
            name = info.get("name") or f"PID {pid}"
            created = info.get("create_time")
            cpu_info = info.get("cpu_times")
            seconds = float(cpu_info.user + cpu_info.system) if cpu_info is not None else None
            mem_info = info.get("memory_info")
            rss = int(mem_info.rss) if mem_info is not None else None
            path = ""
            # 若无法获取 cpu_times，则视为读取受限，直接跳过 proc.exe() 减少系统调用开销
            if seconds is None:
                created = None
            elif created is not None:
                key = (pid, created)
                cached = paths.get(key)
                if cached:
                    path = cached
                elif key in _failed_exe:
                    active_failed.add(key)
                else:
                    try:
                        path = proc.exe() or ""
                    except (psutil.Error, OSError):
                        path = ""
                    if not path:
                        active_failed.add(key)
            rows.append(NativeRow(pid, ppid if ppid is not None else 0, os.path.basename(path) or name, created, path, seconds, rss))
        _failed_exe.clear()
        _failed_exe.update(active_failed)
        return tuple(rows)
