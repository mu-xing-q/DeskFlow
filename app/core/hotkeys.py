import ctypes
import sys

from PySide6.QtCore import QAbstractNativeEventFilter, QTimer, Qt
from PySide6.QtGui import QKeySequence

from app.core.settings import HOTKEY_ACTIONS


ACTION_IDS = {name: i for i, name in enumerate(HOTKEY_ACTIONS, start=0x4101)}


class HotkeyError(ValueError):
    pass


if sys.platform == "win32":
    from ctypes.wintypes import BOOL, HWND, MSG, UINT

    WM_HOTKEY = 0x0312
    MOD_NOREPEAT = 0x4000
    MODIFIERS = {
        Qt.KeyboardModifier.AltModifier: 0x0001,
        Qt.KeyboardModifier.ControlModifier: 0x0002,
        Qt.KeyboardModifier.ShiftModifier: 0x0004,
        Qt.KeyboardModifier.MetaModifier: 0x0008,
    }
    NAMED_KEYS = {
        Qt.Key.Key_Space: 0x20, Qt.Key.Key_Tab: 0x09, Qt.Key.Key_Return: 0x0D,
        Qt.Key.Key_Escape: 0x1B, Qt.Key.Key_Insert: 0x2D, Qt.Key.Key_Delete: 0x2E,
        Qt.Key.Key_Home: 0x24, Qt.Key.Key_End: 0x23, Qt.Key.Key_PageUp: 0x21,
        Qt.Key.Key_PageDown: 0x22, Qt.Key.Key_Left: 0x25, Qt.Key.Key_Up: 0x26,
        Qt.Key.Key_Right: 0x27, Qt.Key.Key_Down: 0x28,
    }

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.RegisterHotKey.argtypes = (HWND, ctypes.c_int, UINT, UINT)
    user32.RegisterHotKey.restype = BOOL
    user32.UnregisterHotKey.argtypes = (HWND, ctypes.c_int)
    user32.UnregisterHotKey.restype = BOOL

    def parse_shortcut(shortcut: str):
        sequence = QKeySequence.fromString(shortcut, QKeySequence.SequenceFormat.PortableText)
        if sequence.count() != 1 or sequence.isEmpty():
            raise HotkeyError("请输入一个组合键。")
        combination = sequence[0]
        modifiers = combination.keyboardModifiers()
        mask = sum(flag for modifier, flag in MODIFIERS.items() if modifiers & modifier)
        if not mask or modifiers & Qt.KeyboardModifier.KeypadModifier:
            raise HotkeyError("请使用 Ctrl、Alt、Shift 或 Win 加上一个主键。")
        key = combination.key()
        if Qt.Key.Key_0 <= key <= Qt.Key.Key_9 or Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            code = int(key)
        elif Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24 and key != Qt.Key.Key_F12:
            code = 0x70 + int(key) - int(Qt.Key.Key_F1)
        else:
            code = NAMED_KEYS.get(key)
        if code is None:
            raise HotkeyError("请使用字母、数字、方向键、空格或受支持的功能键。")
        return mask | MOD_NOREPEAT, code

    class GlobalHotkeys(QAbstractNativeEventFilter):
        def __init__(self, app, callback):
            super().__init__()
            self.app = app
            self.callback = callback
            self.hwnd = None
            self.bindings = {}
            self.by_id = {value: name for name, value in ACTION_IDS.items()}

        def open(self, hwnd):
            self.hwnd = hwnd
            self.app.installNativeEventFilter(self)

        def apply(self, choices):
            bindings = _validate_choices(choices)
            if self.hwnd is None:
                return
            _swap_bindings(self, bindings)

        def nativeEventFilter(self, event_type, message):
            if bytes(event_type) == b"windows_generic_MSG":
                msg = MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.hWnd == self.hwnd:
                    name = self.by_id.get(msg.wParam)
                    if name in self.bindings:
                        self.callback(name)
                        return True, 0
            return False, 0

        def _register(self, name, pair):
            if user32.RegisterHotKey(self.hwnd, ACTION_IDS[name], *pair):
                self.bindings[name] = pair
                return True
            return False

        def _remove(self, name):
            if name in self.bindings:
                user32.UnregisterHotKey(self.hwnd, ACTION_IDS[name])
                self.bindings.pop(name)

        def close(self):
            if self.hwnd is None:
                return
            for name in tuple(self.bindings):
                self._remove(name)
            self.app.removeNativeEventFilter(self)
            self.hwnd = None

elif sys.platform == "darwin":
    # macOS 通过 Carbon HIToolbox RegisterEventHotKey 注册系统级全局快捷键（无需辅助功能权限）
    _HITOOLBOX = ctypes.CDLL(
        "/System/Library/Frameworks/Carbon.framework/Frameworks/HIToolbox.framework/HIToolbox"
    )

    _EVENT_CLASS_KEYBOARD = 0x6B657962  # 'keyb'
    _EVENT_HOTKEY_PRESSED = 5
    _EVENT_PARAM_DIRECT_OBJECT = 0x2D2D2D2D  # '----'
    _TYPE_EVENT_HOTKEY_ID = 0x686B6964  # 'hkid'
    _EVENT_NOT_HANDLED_ERR = -9874
    # kEventHotKeyExclusive = 1 << 0 (0x0001)：若已被其他应用独占占用则返回错误
    _HOTKEY_OPTIONS = 0x0001

    # Qt macOS 上 ControlModifier 对应 Command (⌘)，MetaModifier 对应 Control (⌃)
    MODIFIERS = {
        Qt.KeyboardModifier.ControlModifier: 0x0100,  # cmdKey
        Qt.KeyboardModifier.ShiftModifier: 0x0200,    # shiftKey
        Qt.KeyboardModifier.AltModifier: 0x0800,      # optionKey
        Qt.KeyboardModifier.MetaModifier: 0x1000,     # controlKey
    }
    MAC_KEYCODES = {
        Qt.Key.Key_A: 0x00, Qt.Key.Key_S: 0x01, Qt.Key.Key_D: 0x02, Qt.Key.Key_F: 0x03,
        Qt.Key.Key_H: 0x04, Qt.Key.Key_G: 0x05, Qt.Key.Key_Z: 0x06, Qt.Key.Key_X: 0x07,
        Qt.Key.Key_C: 0x08, Qt.Key.Key_V: 0x09, Qt.Key.Key_B: 0x0B, Qt.Key.Key_Q: 0x0C,
        Qt.Key.Key_W: 0x0D, Qt.Key.Key_E: 0x0E, Qt.Key.Key_R: 0x0F, Qt.Key.Key_Y: 0x10,
        Qt.Key.Key_T: 0x11, Qt.Key.Key_1: 0x12, Qt.Key.Key_2: 0x13, Qt.Key.Key_3: 0x14,
        Qt.Key.Key_4: 0x15, Qt.Key.Key_6: 0x16, Qt.Key.Key_5: 0x17, Qt.Key.Key_9: 0x19,
        Qt.Key.Key_7: 0x1A, Qt.Key.Key_8: 0x1C, Qt.Key.Key_0: 0x1D, Qt.Key.Key_O: 0x1F,
        Qt.Key.Key_U: 0x20, Qt.Key.Key_I: 0x22, Qt.Key.Key_P: 0x23, Qt.Key.Key_L: 0x25,
        Qt.Key.Key_J: 0x26, Qt.Key.Key_K: 0x28, Qt.Key.Key_N: 0x2D, Qt.Key.Key_M: 0x2E,
        Qt.Key.Key_Return: 0x24, Qt.Key.Key_Tab: 0x30, Qt.Key.Key_Space: 0x31,
        Qt.Key.Key_Escape: 0x35, Qt.Key.Key_Delete: 0x75, Qt.Key.Key_Home: 0x73,
        Qt.Key.Key_End: 0x77, Qt.Key.Key_PageUp: 0x74, Qt.Key.Key_PageDown: 0x79,
        Qt.Key.Key_Left: 0x7B, Qt.Key.Key_Right: 0x7C, Qt.Key.Key_Down: 0x7D,
        Qt.Key.Key_Up: 0x7E,
        Qt.Key.Key_F1: 0x7A, Qt.Key.Key_F2: 0x78, Qt.Key.Key_F3: 0x63, Qt.Key.Key_F4: 0x76,
        Qt.Key.Key_F5: 0x60, Qt.Key.Key_F6: 0x61, Qt.Key.Key_F7: 0x62, Qt.Key.Key_F8: 0x64,
        Qt.Key.Key_F9: 0x65, Qt.Key.Key_F10: 0x6D, Qt.Key.Key_F11: 0x67,
        Qt.Key.Key_F13: 0x69, Qt.Key.Key_F14: 0x6B, Qt.Key.Key_F15: 0x71, Qt.Key.Key_F16: 0x6A,
        Qt.Key.Key_F17: 0x40, Qt.Key.Key_F18: 0x4F, Qt.Key.Key_F19: 0x50, Qt.Key.Key_F20: 0x5A,
    }

    class _EventTypeSpec(ctypes.Structure):
        _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]

    class _EventHotKeyID(ctypes.Structure):
        _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]

    _HANDLER_PROC = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

    _HITOOLBOX.GetApplicationEventTarget.restype = ctypes.c_void_p
    _HITOOLBOX.GetApplicationEventTarget.argtypes = ()
    _HITOOLBOX.InstallEventHandler.restype = ctypes.c_int32
    _HITOOLBOX.InstallEventHandler.argtypes = (
        ctypes.c_void_p, _HANDLER_PROC, ctypes.c_uint32,
        ctypes.POINTER(_EventTypeSpec), ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
    )
    _HITOOLBOX.RemoveEventHandler.restype = ctypes.c_int32
    _HITOOLBOX.RemoveEventHandler.argtypes = (ctypes.c_void_p,)
    _HITOOLBOX.RegisterEventHotKey.restype = ctypes.c_int32
    _HITOOLBOX.RegisterEventHotKey.argtypes = (
        ctypes.c_uint32, ctypes.c_uint32, _EventHotKeyID,
        ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p),
    )
    _HITOOLBOX.UnregisterEventHotKey.restype = ctypes.c_int32
    _HITOOLBOX.UnregisterEventHotKey.argtypes = (ctypes.c_void_p,)
    _HITOOLBOX.GetEventParameter.restype = ctypes.c_int32
    _HITOOLBOX.GetEventParameter.argtypes = (
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p,
    )

    _NEXT_SIGNATURE = 0x44460001
    _ACTIVE_PAIRS: dict[tuple[int, int], int] = {}

    def parse_shortcut(shortcut: str):
        sequence = QKeySequence.fromString(shortcut, QKeySequence.SequenceFormat.PortableText)
        if sequence.count() != 1 or sequence.isEmpty():
            raise HotkeyError("请输入一个组合键。")
        combination = sequence[0]
        modifiers = combination.keyboardModifiers()
        mask = sum(flag for modifier, flag in MODIFIERS.items() if modifiers & modifier)
        if not mask or modifiers & Qt.KeyboardModifier.KeypadModifier:
            raise HotkeyError("请使用 Command、Option、Control 或 Shift 加上一个主键。")
        key = combination.key()
        if key == Qt.Key.Key_F12:
            raise HotkeyError("请使用字母、数字、方向键、空格或受支持的功能键。")
        code = MAC_KEYCODES.get(key)
        if code is None:
            raise HotkeyError("请使用字母、数字、方向键、空格或受支持的功能键。")
        return mask, code

    class GlobalHotkeys:
        def __init__(self, app, callback):
            global _NEXT_SIGNATURE
            self.app = app
            self.callback = callback
            self.hwnd = None
            self.bindings = {}
            self.by_id = {value: name for name, value in ACTION_IDS.items()}
            self._refs: dict[str, ctypes.c_void_p] = {}
            self._handler_ref = ctypes.c_void_p()
            self._handler_cb = None
            self._signature = _NEXT_SIGNATURE
            _NEXT_SIGNATURE += 1

        def open(self, hwnd):
            if self.hwnd is not None:
                return
            self.hwnd = hwnd
            target = _HITOOLBOX.GetApplicationEventTarget()
            if not target:
                return
            spec = _EventTypeSpec(_EVENT_CLASS_KEYBOARD, _EVENT_HOTKEY_PRESSED)

            def on_event(_next_handler, event, _user_data):
                hotkey_id = _EventHotKeyID()
                status = _HITOOLBOX.GetEventParameter(
                    event, _EVENT_PARAM_DIRECT_OBJECT, _TYPE_EVENT_HOTKEY_ID,
                    None, ctypes.sizeof(hotkey_id), None, ctypes.byref(hotkey_id),
                )
                if status == 0 and hotkey_id.signature == self._signature:
                    name = self.by_id.get(hotkey_id.id)
                    if name in self.bindings:
                        QTimer.singleShot(0, lambda action=name: self.callback(action))
                        return 0
                return _EVENT_NOT_HANDLED_ERR

            self._handler_cb = _HANDLER_PROC(on_event)
            status = _HITOOLBOX.InstallEventHandler(
                target, self._handler_cb, 1, ctypes.byref(spec), None, ctypes.byref(self._handler_ref),
            )
            if status != 0:
                self._handler_ref = ctypes.c_void_p()
                self._handler_cb = None

        def apply(self, choices):
            bindings = _validate_choices(choices)
            if self.hwnd is None:
                return
            _swap_bindings(self, bindings)

        def dispatch(self, action_id: int) -> bool:
            """供测试或内部显式触发已绑定的快捷键动作。"""
            name = self.by_id.get(action_id)
            if name in self.bindings:
                self.callback(name)
                return True
            return False

        def _register(self, name, pair):
            if pair in _ACTIVE_PAIRS:
                return False
            target = _HITOOLBOX.GetApplicationEventTarget()
            if not target:
                return False
            modifiers, keycode = pair
            hotkey_id = _EventHotKeyID(self._signature, ACTION_IDS[name])
            ref = ctypes.c_void_p()
            status = _HITOOLBOX.RegisterEventHotKey(
                keycode, modifiers, hotkey_id, target, _HOTKEY_OPTIONS, ctypes.byref(ref),
            )
            if status == 0 and ref.value:
                self.bindings[name] = pair
                self._refs[name] = ref
                _ACTIVE_PAIRS[pair] = self._signature
                return True
            return False

        def _remove(self, name):
            pair = self.bindings.pop(name, None)
            ref = self._refs.pop(name, None)
            if ref is not None and ref.value:
                _HITOOLBOX.UnregisterEventHotKey(ref)
            if pair is not None and _ACTIVE_PAIRS.get(pair) == self._signature:
                _ACTIVE_PAIRS.pop(pair, None)

        def close(self):
            if self.hwnd is None:
                return
            for name in tuple(self.bindings):
                self._remove(name)
            if self._handler_ref and self._handler_ref.value:
                _HITOOLBOX.RemoveEventHandler(self._handler_ref)
                self._handler_ref = ctypes.c_void_p()
            self._handler_cb = None
            self.hwnd = None

else:
    def parse_shortcut(shortcut: str):
        sequence = QKeySequence.fromString(shortcut, QKeySequence.SequenceFormat.PortableText)
        if sequence.count() != 1 or sequence.isEmpty():
            raise HotkeyError("请输入一个组合键。")
        combination = sequence[0]
        if not combination.keyboardModifiers():
            raise HotkeyError("请使用修饰键加上一个主键。")
        return int(combination.keyboardModifiers().value), int(combination.key())

    class GlobalHotkeys:
        def __init__(self, app, callback):
            self.app = app
            self.callback = callback
            self.hwnd = None
            self.bindings = {}

        def open(self, hwnd):
            self.hwnd = hwnd

        def apply(self, choices):
            self.bindings = _validate_choices(choices)

        def close(self):
            self.bindings.clear()
            self.hwnd = None


def _validate_choices(choices):
    bindings = {}
    for name, text in choices:
        if not text:
            continue
        try:
            pair = parse_shortcut(text)
        except HotkeyError as error:
            raise HotkeyError(f"「{HOTKEY_ACTIONS[name]}」{error}") from error
        if pair in bindings.values():
            raise HotkeyError(f"「{HOTKEY_ACTIONS[name]}」与其他 DeskFlow 快捷键重复。")
        bindings[name] = pair
    return bindings


def _swap_bindings(manager, bindings):
    previous = dict(manager.bindings)
    revisions = {name for name in ACTION_IDS if previous.get(name) != bindings.get(name)}
    for name in revisions:
        manager._remove(name)
    for name in ACTION_IDS:
        if name in revisions and name in bindings and not manager._register(name, bindings[name]):
            for changed in revisions:
                manager._remove(changed)
            for changed in revisions & previous.keys():
                manager._register(changed, previous[changed])
            raise HotkeyError(f"「{HOTKEY_ACTIONS[name]}」的快捷键被系统或其他程序占用，请换一个。")


# 保留原类名别名以兼容已有导入
WindowsHotkeys = GlobalHotkeys
