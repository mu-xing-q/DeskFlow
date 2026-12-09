import ctypes
from hashlib import sha256
from hmac import compare_digest
import os
import struct
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QTimer


def _text_digest(value: str) -> bytes:
    return sha256(value.encode("utf-8", "ignore")).digest()


if sys.platform == "win32":
    from ctypes.wintypes import BOOL, DWORD, HWND, MSG

    import pywintypes
    import win32clipboard
    import win32con

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetClipboardSequenceNumber.argtypes = ()
    user32.GetClipboardSequenceNumber.restype = DWORD
    wtsapi = ctypes.WinDLL("wtsapi32", use_last_error=True)
    wtsapi.WTSRegisterSessionNotification.argtypes = (HWND, DWORD)
    wtsapi.WTSRegisterSessionNotification.restype = BOOL
    wtsapi.WTSUnRegisterSessionNotification.argtypes = (HWND,)
    wtsapi.WTSUnRegisterSessionNotification.restype = BOOL

    class SessionGuard(QAbstractNativeEventFilter):
        def __init__(self, app, lock):
            super().__init__()
            self.app = app
            self.lock = lock
            self.hwnd = None

        def register(self, hwnd):
            if self.hwnd == hwnd:
                return True
            if self.hwnd is not None:
                self.unregister()
            if not wtsapi.WTSRegisterSessionNotification(hwnd, 0):  # NOTIFY_FOR_THIS_SESSION
                return False
            self.hwnd = hwnd
            self.app.installNativeEventFilter(self)
            return True

        def unregister(self):
            if self.hwnd is None:
                return
            self.app.removeNativeEventFilter(self)
            wtsapi.WTSUnRegisterSessionNotification(self.hwnd)
            self.hwnd = None

        def nativeEventFilter(self, event_type, message):
            if bytes(event_type) == b"windows_generic_MSG":
                event = MSG.from_address(int(message))
                if event.hWnd == self.hwnd and (
                    (event.message == 0x02B1 and event.wParam in (0x2, 0x4, 0x6, 0x7))
                    or (event.message == win32con.WM_POWERBROADCAST and event.wParam == 0x0004)
                    or (event.message == win32con.WM_ENDSESSION and event.wParam)
                ):
                    self.lock()
            return False, 0

    class ProtectedClipboard(QObject):
        def __init__(self, owner, parent=None):
            super().__init__(parent)
            self.owner = owner
            self.marker = win32clipboard.RegisterClipboardFormat("DeskFlow.Vault.CopyToken")
            self.exclusion = win32clipboard.RegisterClipboardFormat("ExcludeClipboardContentFromMonitorProcessing")
            self.no_history = win32clipboard.RegisterClipboardFormat("CanIncludeInClipboardHistory")
            self.no_cloud = win32clipboard.RegisterClipboardFormat("CanUploadToCloudClipboard")
            self.token = None
            self.sequence = None
            self._secret_digest = None
            self.retries = 0
            self.timer = QTimer(self, singleShot=True)
            self.timer.timeout.connect(self.clear_owned)

        def copy(self, value, seconds):
            if "\0" in value:
                return False
            token = os.urandom(24)
            try:
                win32clipboard.OpenClipboard(int(self.owner.winId()))
                try:
                    win32clipboard.EmptyClipboard()
                    win32clipboard.SetClipboardData(self.marker, token)
                    win32clipboard.SetClipboardData(self.exclusion, b"\0")
                    win32clipboard.SetClipboardData(self.no_history, struct.pack("<I", 0))
                    win32clipboard.SetClipboardData(self.no_cloud, struct.pack("<I", 0))
                    win32clipboard.SetClipboardText(value, win32con.CF_UNICODETEXT)
                    sequence = user32.GetClipboardSequenceNumber()
                finally:
                    win32clipboard.CloseClipboard()
            except (OSError, pywintypes.error, ValueError, UnicodeError):
                return False
            self.token = token
            self.sequence = sequence
            self._secret_digest = _text_digest(value)
            self.retries = 0
            self.timer.start(seconds * 1000)
            return True

        @staticmethod
        def current_sequence() -> int | None:
            try:
                return int(user32.GetClipboardSequenceNumber())
            except OSError:
                return None

        def is_sensitive(self, text: str | None = None) -> bool:
            """判断当前剪贴板是否来自保险库或第三方密码管理器的敏感内容。"""
            if self.token is not None:
                seq = self.current_sequence()
                if seq is not None and seq == self.sequence:
                    return True
                if text is not None and self._secret_digest is not None:
                    if compare_digest(_text_digest(text), self._secret_digest):
                        return True
            try:
                if (
                    win32clipboard.IsClipboardFormatAvailable(self.marker)
                    or win32clipboard.IsClipboardFormatAvailable(self.exclusion)
                ):
                    return True
            except (OSError, pywintypes.error):
                pass
            return False

        def clear_owned(self):
            if self.token is None:
                return
            try:
                win32clipboard.OpenClipboard(int(self.owner.winId()))
                try:
                    sequence = user32.GetClipboardSequenceNumber()
                    if (
                        sequence == self.sequence
                        and win32clipboard.IsClipboardFormatAvailable(self.marker)
                        and bytes(win32clipboard.GetClipboardData(self.marker))[:len(self.token)] == self.token
                    ):
                        win32clipboard.EmptyClipboard()
                finally:
                    win32clipboard.CloseClipboard()
            except (OSError, pywintypes.error):
                self.retries += 1
                if self.retries <= 12:
                    self.timer.start(150)
                    return
            self.timer.stop()
            self.token = self.sequence = self._secret_digest = None

elif sys.platform == "darwin":
    import time

    # 使用 CoreFoundation 分布式通知监听 macOS 锁屏与屏保事件（零第三方 PyObjC 依赖）
    _CF = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    _CG = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    _OBJC = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
    # 确保 AppKit 类（NSPasteboard 等）已加载到 Objective-C 运行时
    ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")

    _K_CF_STRING_ENCODING_UTF8 = 0x08000100
    _K_CF_SUSPENSION_DELIVER_IMMEDIATELY = 4

    _CF_CALLBACK = ctypes.CFUNCTYPE(
        None,
        ctypes.c_void_p,  # center
        ctypes.c_void_p,  # observer
        ctypes.c_void_p,  # name
        ctypes.c_void_p,  # object
        ctypes.c_void_p,  # userInfo
    )

    _CF.CFNotificationCenterGetDistributedCenter.restype = ctypes.c_void_p
    _CF.CFNotificationCenterGetDistributedCenter.argtypes = ()
    _CF.CFNotificationCenterAddObserver.restype = None
    _CF.CFNotificationCenterAddObserver.argtypes = (
        ctypes.c_void_p, ctypes.c_void_p, _CF_CALLBACK,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long,
    )
    _CF.CFNotificationCenterRemoveObserver.restype = None
    _CF.CFNotificationCenterRemoveObserver.argtypes = (
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    )
    _CF.CFStringCreateWithCString.restype = ctypes.c_void_p
    _CF.CFStringCreateWithCString.argtypes = (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32)
    _CF.CFRelease.restype = None
    _CF.CFRelease.argtypes = (ctypes.c_void_p,)
    _CF.CFDictionaryGetValue.restype = ctypes.c_void_p
    _CF.CFDictionaryGetValue.argtypes = (ctypes.c_void_p, ctypes.c_void_p)
    _CF.CFBooleanGetValue.restype = ctypes.c_bool
    _CF.CFBooleanGetValue.argtypes = (ctypes.c_void_p,)
    _CF.CFGetTypeID.restype = ctypes.c_ulong
    _CF.CFGetTypeID.argtypes = (ctypes.c_void_p,)
    _CF.CFBooleanGetTypeID.restype = ctypes.c_ulong
    _CF.CFBooleanGetTypeID.argtypes = ()
    _CG.CGSessionCopyCurrentDictionary.restype = ctypes.c_void_p
    _CG.CGSessionCopyCurrentDictionary.argtypes = ()

    _OBJC.objc_getClass.restype = ctypes.c_void_p
    _OBJC.objc_getClass.argtypes = (ctypes.c_char_p,)
    _OBJC.sel_registerName.restype = ctypes.c_void_p
    _OBJC.sel_registerName.argtypes = (ctypes.c_char_p,)

    # arm64 上 objc_msgSend 必须按实际参数与返回类型强制 cast
    _MSG_PTR_0 = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", _OBJC))
    _MSG_LONG_0 = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", _OBJC))
    _MSG_PTR_CSTR = ctypes.CFUNCTYPE(
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
    )(("objc_msgSend", _OBJC))
    _MSG_PTR_BYTES = ctypes.CFUNCTYPE(
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong,
    )(("objc_msgSend", _OBJC))
    _MSG_BOOL_PTR_PTR = ctypes.CFUNCTYPE(
        ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    )(("objc_msgSend", _OBJC))
    _MSG_PTR_PTR = ctypes.CFUNCTYPE(
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    )(("objc_msgSend", _OBJC))
    _MSG_ULONG_0 = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", _OBJC))
    _MSG_VOID_0 = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", _OBJC))

    def _cfstr(text: str) -> ctypes.c_void_p:
        return _CF.CFStringCreateWithCString(None, text.encode("utf-8"), _K_CF_STRING_ENCODING_UTF8)

    def _nsstr(text: str) -> ctypes.c_void_p:
        cls = _OBJC.objc_getClass(b"NSString")
        sel = _OBJC.sel_registerName(b"stringWithUTF8String:")
        return _MSG_PTR_CSTR(cls, sel, text.encode("utf-8"))

    def _is_screen_locked() -> bool:
        info = _CG.CGSessionCopyCurrentDictionary()
        if not info:
            return False
        key = _cfstr("CGSSessionScreenIsLocked")
        try:
            value = _CF.CFDictionaryGetValue(info, key)
            if value and _CF.CFGetTypeID(value) == _CF.CFBooleanGetTypeID():
                return bool(_CF.CFBooleanGetValue(value))
            return False
        finally:
            _CF.CFRelease(key)
            _CF.CFRelease(info)

    class _MacPasteboardBackend:
        """封装 macOS NSPasteboard 读写与 changeCount 校验。"""

        TYPE_TEXT = "public.utf8-plain-text"
        TYPE_TOKEN = "com.deskflow.vault.copy-token"
        # 遵循 nspasteboard.org 行业约定，告知剪贴板历史工具与通用剪贴板忽略敏感密码
        TYPE_TRANSIENT = "org.nspasteboard.TransientType"
        TYPE_CONCEALED = "org.nspasteboard.ConcealedType"
        TYPE_AUTO_GENERATED = "org.nspasteboard.AutoGeneratedType"

        @staticmethod
        def _general():
            cls = _OBJC.objc_getClass(b"NSPasteboard")
            sel = _OBJC.sel_registerName(b"generalPasteboard")
            return _MSG_PTR_0(cls, sel)

        def change_count(self) -> int:
            pb = self._general()
            if not pb:
                raise OSError("NSPasteboard unavailable")
            return int(_MSG_LONG_0(pb, _OBJC.sel_registerName(b"changeCount")))

        def clear(self) -> int:
            pb = self._general()
            if not pb:
                raise OSError("NSPasteboard unavailable")
            return int(_MSG_LONG_0(pb, _OBJC.sel_registerName(b"clearContents")))

        def set_secret(self, text: str, token: bytes) -> int:
            pb = self._general()
            if not pb:
                raise OSError("NSPasteboard unavailable")
            _MSG_LONG_0(pb, _OBJC.sel_registerName(b"clearContents"))
            nsdata_cls = _OBJC.objc_getClass(b"NSData")
            sel_data_bytes = _OBJC.sel_registerName(b"dataWithBytes:length:")
            sel_set_data = _OBJC.sel_registerName(b"setData:forType:")
            sel_set_str = _OBJC.sel_registerName(b"setString:forType:")

            empty_marker = _MSG_PTR_BYTES(nsdata_cls, sel_data_bytes, b"", 0)
            for uti in (self.TYPE_TRANSIENT, self.TYPE_CONCEALED, self.TYPE_AUTO_GENERATED):
                _MSG_BOOL_PTR_PTR(pb, sel_set_data, empty_marker, _nsstr(uti))

            token_buf = ctypes.create_string_buffer(token, len(token))
            token_data = _MSG_PTR_BYTES(nsdata_cls, sel_data_bytes, token_buf, len(token))
            if not _MSG_BOOL_PTR_PTR(pb, sel_set_data, token_data, _nsstr(self.TYPE_TOKEN)):
                raise OSError("Failed to tag pasteboard token")
            if not _MSG_BOOL_PTR_PTR(pb, sel_set_str, _nsstr(text), _nsstr(self.TYPE_TEXT)):
                raise OSError("Failed to write pasteboard text")
            return int(_MSG_LONG_0(pb, _OBJC.sel_registerName(b"changeCount")))

        def read_token(self) -> bytes | None:
            pb = self._general()
            if not pb:
                raise OSError("NSPasteboard unavailable")
            data = _MSG_PTR_PTR(pb, _OBJC.sel_registerName(b"dataForType:"), _nsstr(self.TYPE_TOKEN))
            if not data:
                return None
            length = int(_MSG_ULONG_0(data, _OBJC.sel_registerName(b"length")))
            if length <= 0 or length > 256:
                return None
            ptr = _MSG_PTR_0(data, _OBJC.sel_registerName(b"bytes"))
            if not ptr:
                return None
            return ctypes.string_at(ptr, length)

        def has_sensitive_marker(self) -> bool:
            """检测 nspasteboard.org 行业防记录标记与 DeskFlow 保险库标记。"""
            pb = self._general()
            if not pb:
                return False
            sel = _OBJC.sel_registerName(b"dataForType:")
            for uti in (self.TYPE_TOKEN, self.TYPE_CONCEALED, self.TYPE_TRANSIENT):
                if _MSG_PTR_PTR(pb, sel, _nsstr(uti)):
                    return True
            return False

    mac_pasteboard = _MacPasteboardBackend()

    _LOCK_NOTIFICATIONS = (
        "com.apple.screenIsLocked",
        "com.apple.screensaver.didstart",
    )

    class SessionGuard(QObject):
        """监听 macOS 锁屏/屏保分布式通知，并辅以轻量休眠/锁屏状态轮询兜底。"""

        def __init__(self, app, lock):
            super().__init__()
            self.app = app
            self.lock = lock
            self.hwnd = None
            self._center = None
            self._observer_token = ctypes.c_void_p(id(self))
            self._callback = None
            self._names: list[ctypes.c_void_p] = []
            self._last_wall = time.time()
            self._last_mono = time.monotonic()
            self._poll = QTimer(self, interval=1000)
            self._poll.timeout.connect(self._check_session)

        def register(self, hwnd):
            if self.hwnd == hwnd:
                return True
            if self.hwnd is not None:
                self.unregister()
            center = _CF.CFNotificationCenterGetDistributedCenter()
            if not center:
                return False

            def on_notify(_center, _observer, _name, _obj, _info):
                QTimer.singleShot(0, self.lock)

            self._callback = _CF_CALLBACK(on_notify)
            self._center = center
            self._names = []
            for name in _LOCK_NOTIFICATIONS:
                ref = _cfstr(name)
                self._names.append(ref)
                _CF.CFNotificationCenterAddObserver(
                    center, self._observer_token, self._callback, ref, None,
                    _K_CF_SUSPENSION_DELIVER_IMMEDIATELY,
                )
            self.hwnd = hwnd
            self._last_wall = time.time()
            self._last_mono = time.monotonic()
            self._poll.start()
            return True

        def _check_session(self):
            now_wall = time.time()
            now_mono = time.monotonic()
            # 检测系统休眠唤醒导致的时钟跳变（超过 10 秒）或锁屏字典状态
            slept = (now_wall - self._last_wall) - (now_mono - self._last_mono) > 10
            self._last_wall, self._last_mono = now_wall, now_mono
            if slept or _is_screen_locked():
                self.lock()

        def trigger_lock_event(self):
            """供测试触发与系统锁屏等价的异步锁定通知。"""
            if self.hwnd is not None:
                QTimer.singleShot(0, self.lock)

        def unregister(self):
            if self.hwnd is None:
                return
            self._poll.stop()
            if self._center:
                for ref in self._names:
                    _CF.CFNotificationCenterRemoveObserver(self._center, self._observer_token, ref, None)
                    _CF.CFRelease(ref)
            self._names.clear()
            self._center = None
            self._callback = None
            self.hwnd = None

    class ProtectedClipboard(QObject):
        def __init__(self, owner, parent=None):
            super().__init__(parent)
            self.owner = owner
            self.token = None
            self.sequence = None
            self._secret_digest = None
            self.retries = 0
            self.timer = QTimer(self, singleShot=True)
            self.timer.timeout.connect(self.clear_owned)

        def copy(self, value, seconds):
            if "\0" in value:
                return False
            token = os.urandom(24)
            try:
                sequence = mac_pasteboard.set_secret(value, token)
            except (OSError, ValueError, UnicodeError):
                return False
            self.token = token
            self.sequence = sequence
            self._secret_digest = _text_digest(value)
            self.retries = 0
            self.timer.start(seconds * 1000)
            return True

        @staticmethod
        def current_sequence() -> int | None:
            try:
                return int(mac_pasteboard.change_count())
            except OSError:
                return None

        def is_sensitive(self, text: str | None = None) -> bool:
            """判断当前剪贴板是否来自保险库或第三方密码管理器的敏感内容。"""
            if self.token is not None:
                seq = self.current_sequence()
                if seq is not None and seq == self.sequence:
                    return True
                if text is not None and self._secret_digest is not None:
                    if compare_digest(_text_digest(text), self._secret_digest):
                        return True
            checker = getattr(mac_pasteboard, "has_sensitive_marker", None)
            if callable(checker):
                try:
                    return bool(checker())
                except OSError:
                    pass
            return False

        def clear_owned(self):
            if self.token is None:
                return
            try:
                if (
                    mac_pasteboard.change_count() == self.sequence
                    and mac_pasteboard.read_token() == self.token
                ):
                    mac_pasteboard.clear()
            except OSError:
                self.retries += 1
                if self.retries <= 12:
                    self.timer.start(150)
                    return
            self.timer.stop()
            self.token = self.sequence = self._secret_digest = None

else:
    from PySide6.QtWidgets import QApplication

    class SessionGuard(QObject):
        def __init__(self, app, lock):
            super().__init__(app)
            self.lock = lock
            self.hwnd = None

        def register(self, hwnd):
            self.hwnd = hwnd
            return True

        def unregister(self):
            self.hwnd = None

    class ProtectedClipboard(QObject):
        def __init__(self, owner, parent=None):
            super().__init__(parent)
            self.token = None
            self._last_text = None
            self.timer = QTimer(self, singleShot=True)
            self.timer.timeout.connect(self.clear_owned)

        def copy(self, value, seconds):
            if "\0" in value:
                return False
            cb = QApplication.clipboard()
            cb.setText(value)
            self.token = os.urandom(24)
            self._last_text = value
            self.timer.start(seconds * 1000)
            return True

        @staticmethod
        def current_sequence() -> int | None:
            return None

        def is_sensitive(self, text: str | None = None) -> bool:
            return bool(self.token is not None and text is not None and text == self._last_text)

        def clear_owned(self):
            if self.token is None:
                return
            cb = QApplication.clipboard()
            if cb.text() == self._last_text:
                cb.clear()
            self.timer.stop()
            self.token = self._last_text = None


# 保留原类名别名以兼容已有导入
WindowsSessionGuard = SessionGuard
