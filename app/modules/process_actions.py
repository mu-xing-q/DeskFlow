from collections import defaultdict
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import os
import signal
import sys

import psutil

from app.modules.processes import Identity, path_key
from app.modules.windows_processes import (
    QUERY_LIMITED, open_process, process_critical, process_image, process_times, sample_process_table,
)

if sys.platform == "win32":
    import pywintypes
    import win32api
    import win32con
    import win32gui
    import win32process
elif sys.platform == "darwin":
    import ctypes

    _OBJC = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
    _OBJC.objc_getClass.restype = ctypes.c_void_p
    _OBJC.objc_getClass.argtypes = (ctypes.c_char_p,)
    _OBJC.sel_registerName.restype = ctypes.c_void_p
    _OBJC.sel_registerName.argtypes = (ctypes.c_char_p,)
    _MSG_APP_BY_PID = ctypes.CFUNCTYPE(
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int32,
    )(("objc_msgSend", _OBJC))
    _MSG_BOOL_0 = ctypes.CFUNCTYPE(
        ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p,
    )(("objc_msgSend", _OBJC))


_OS_NAME = "Windows" if sys.platform == "win32" else ("macOS" if sys.platform == "darwin" else "系统")


class ActionError(Exception):
    """可安全展示在进程管理页的操作错误。"""


@dataclass(frozen=True)
class TreePlan:
    root: Identity
    targets: tuple[Identity, ...]


PROTECTED_NAMES = frozenset({
    # Windows 关键系统进程
    "system", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "services.exe", "lsass.exe", "lsaiso.exe", "svchost.exe", "dwm.exe",
    "fontdrvhost.exe", "conhost.exe", "openconsole.exe", "secure system", "memory compression",
    # macOS 关键系统进程
    "kernel_task", "launchd", "windowserver", "loginwindow", "syspolicyd",
    "securityd", "trustd", "opendirectoryd", "configd", "notifyd", "logd",
    "distnoted", "usereventagent", "cfprefsd", "tccd", "endpointsecurityd",
    "amfid", "coreaudiod", "bluetoothd", "dock", "finder", "systemuiserver",
})


def _os_error(error) -> ActionError:
    code = getattr(error, "winerror", None)
    if isinstance(error, (psutil.AccessDenied, PermissionError)) or code in (5, 1314):
        return ActionError(f"权限不足，或该进程受到 {_OS_NAME} 保护。")
    if isinstance(error, (psutil.NoSuchProcess, ProcessLookupError)) or code in (6, 87, 1168, 1400):
        return ActionError("进程或窗口已退出，请刷新后重试。")
    return ActionError(f"{_OS_NAME} 未能完成此操作。")


def _same_created(actual: float, expected: float) -> bool:
    if sys.platform == "win32":
        return actual == expected
    return abs(actual - expected) < 0.01


def _mac_graceful_terminate(pid: int) -> bool:
    """通过 AppKit NSRunningApplication.terminate 请求 macOS GUI 应用正常退出（允许保存提示）。"""
    cls = _OBJC.objc_getClass(b"NSRunningApplication")
    sel_find = _OBJC.sel_registerName(b"runningApplicationWithProcessIdentifier:")
    app = _MSG_APP_BY_PID(cls, sel_find, pid)
    if not app:
        return False
    sel_term = _OBJC.sel_registerName(b"terminate")
    return bool(_MSG_BOOL_0(app, sel_term))


class ProcessActions:
    def __init__(self):
        self.own_pids = {0, 1 if sys.platform != "win32" else 4, os.getpid()}
        self.own_pids.update(parent.pid for parent in psutil.Process().parents())

    @contextmanager
    def _handle(self, target: Identity, protected: tuple[str, ...], *, terminate=False):
        if target.pid in self.own_pids:
            raise ActionError("DeskFlow、自身启动链和关键系统进程受到保护。")
        if target.created is None:
            raise ActionError("无法验证进程身份。")
        if sys.platform == "win32":
            rights = QUERY_LIMITED | (win32con.PROCESS_TERMINATE if terminate else 0)
            try:
                with open_process(target.pid, rights) as handle:
                    if process_times(handle)[0] != target.created:
                        raise ActionError("进程身份已变化，已取消操作。")
                    image = path_key(process_image(handle))
                    if process_critical(handle) or os.path.basename(image).casefold() in PROTECTED_NAMES:
                        raise ActionError("关键 Windows 进程受到保护。")
                    if image in protected:
                        raise ActionError("该程序已加入进程保护名单。")
                    yield handle
            except (OSError, pywintypes.error, psutil.Error) as error:
                raise _os_error(error) from None
            return

        try:
            with open_process(target.pid) as proc:
                if not _same_created(proc.create_time(), target.created):
                    raise ActionError("进程身份已变化，已取消操作。")
                try:
                    raw_image = process_image(proc)
                except (psutil.AccessDenied, OSError):
                    raw_image = ""
                image = path_key(raw_image)
                name = (os.path.basename(raw_image) or proc.name() or "").casefold()
                if process_critical(proc) or name in PROTECTED_NAMES:
                    raise ActionError(f"关键 {_OS_NAME} 进程受到保护。")
                if image and image in protected:
                    raise ActionError("该程序已加入进程保护名单。")
                yield proc
        except ActionError:
            raise
        except (OSError, psutil.Error) as error:
            raise _os_error(error) from None

    def close(self, target: Identity, protected: tuple[str, ...]) -> str:
        with self._handle(target, protected) as handle:
            if sys.platform == "win32":
                windows = []

                def collect(hwnd, _):
                    if (
                        win32gui.IsWindowVisible(hwnd)
                        and win32process.GetWindowThreadProcessId(hwnd)[1] == target.pid
                        and not win32gui.GetWindow(hwnd, win32con.GW_OWNER)
                    ):
                        windows.append(hwnd)
                    return True

                win32gui.EnumWindows(collect, None)
                sent = 0
                for hwnd in windows:
                    if win32gui.IsWindow(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == target.pid:
                        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                        sent += 1
                if not sent:
                    raise ActionError("找不到可正常关闭的顶层窗口。")
                return f"已向 {sent} 个窗口发送关闭请求。应用可能提示保存。"

            if sys.platform == "darwin" and _mac_graceful_terminate(target.pid):
                return f"已向 PID {target.pid} 发送正常退出请求。应用可能提示保存。"
            try:
                handle.send_signal(signal.SIGTERM)
            except (OSError, psutil.Error) as error:
                raise _os_error(error) from None
            return f"已向 PID {target.pid} 发送正常终止信号（SIGTERM）。"

    def force(self, target: Identity, protected: tuple[str, ...]) -> str:
        with self._handle(target, protected, terminate=True) as handle:
            if sys.platform == "win32":
                win32api.TerminateProcess(handle, 1)
            else:
                try:
                    handle.kill()
                except (OSError, psutil.Error) as error:
                    raise _os_error(error) from None
        return f"已向 PID {target.pid} 发出强制结束请求。"

    def inspect_tree(self, target: Identity, protected: tuple[str, ...]) -> TreePlan:
        with self._handle(target, protected):
            by_parent = defaultdict(list)
            for row in sample_process_table({}):
                by_parent[row.ppid].append(Identity(row.pid, row.created))
            targets, seen = [target], {target}
            for parent in targets:
                for child in by_parent[parent.pid]:
                    if child.created is None:
                        raise ActionError("无法验证进程树中某个子进程的身份。")
                    if child.created < parent.created or child == parent:
                        continue
                    if child in seen:
                        raise ActionError("进程树关系发生变化，请重试。")
                    with self._handle(child, protected):
                        targets.append(child)
                        seen.add(child)
        return TreePlan(target, tuple(targets))

    def force_tree(self, plan: TreePlan, protected: tuple[str, ...]) -> str:
        current = self.inspect_tree(plan.root, protected)
        if set(current.targets) != set(plan.targets):
            raise ActionError("进程树成员已变化，请重新查看并确认。")
        with ExitStack() as stack:
            handles = [
                stack.enter_context(self._handle(target, protected, terminate=True))
                for target in current.targets
            ]
            verified = self.inspect_tree(plan.root, protected)
            if set(verified.targets) != set(plan.targets):
                raise ActionError("进程树成员已变化，请重新查看并确认。")
            sent = 0
            for handle in reversed(handles):
                try:
                    if sys.platform == "win32":
                        win32api.TerminateProcess(handle, 1)
                    else:
                        handle.kill()
                except Exception as error:
                    raise ActionError(
                        f"已请求结束 {sent} / {len(handles)} 个进程。{_os_error(error)}"
                    ) from None
                sent += 1
        return f"已向 {sent} 个已确认的进程发出结束请求。"
