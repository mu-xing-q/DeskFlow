"""macOS 原生 Touch ID 生物识别认证封装（基于 LocalAuthentication，零第三方依赖）。"""

import sys
import threading


_BIO_AVAILABLE_CACHE: bool | None = None
_ACTIVE_REFS: set = set()


def can_use_touch_id() -> bool:
    """检测当前设备是否支持 macOS Touch ID（非 macOS 始终返回 False）。"""
    global _BIO_AVAILABLE_CACHE
    if sys.platform != "darwin":
        return False
    if _BIO_AVAILABLE_CACHE is not None:
        return _BIO_AVAILABLE_CACHE
    try:
        import ctypes

        ctypes.CDLL("/System/Library/Frameworks/LocalAuthentication.framework/LocalAuthentication")
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = (ctypes.c_char_p,)
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = (ctypes.c_char_p,)
        msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
        msg_bool_pol = ctypes.CFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p),
        )(("objc_msgSend", objc))
        msg_void = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))

        cls = objc.objc_getClass(b"LAContext")
        ctx = msg_ptr(msg_ptr(cls, objc.sel_registerName(b"alloc")), objc.sel_registerName(b"init"))
        if not ctx:
            _BIO_AVAILABLE_CACHE = False
            return False
        try:
            err = ctypes.c_void_p()
            # LAPolicyDeviceOwnerAuthenticationWithBiometrics = 1
            ok = bool(msg_bool_pol(ctx, objc.sel_registerName(b"canEvaluatePolicy:error:"), 1, ctypes.byref(err)))
        finally:
            msg_void(ctx, objc.sel_registerName(b"invalidate"))
            msg_void(ctx, objc.sel_registerName(b"release"))
        _BIO_AVAILABLE_CACHE = ok
        return ok
    except (OSError, AttributeError, ValueError):
        _BIO_AVAILABLE_CACHE = False
        return False


def authenticate_touch_id(reason: str = "解锁 DeskFlow 个人保险库", *, timeout: float = 60.0) -> tuple[bool, str]:
    """弹出 macOS 原生 Touch ID 验证框，返回 (是否通过, 失败原因)。请在后台线程调用。"""
    if sys.platform != "darwin":
        return False, "当前系统不支持 Touch ID。"
    try:
        import ctypes

        ctypes.CDLL("/System/Library/Frameworks/LocalAuthentication.framework/LocalAuthentication")
        lib_sys = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")

        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = (ctypes.c_char_p,)
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.sel_registerName.argtypes = (ctypes.c_char_p,)

        msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
        msg_ptr_cstr = ctypes.CFUNCTYPE(
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p,
        )(("objc_msgSend", objc))
        msg_bool_pol = ctypes.CFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long, ctypes.POINTER(ctypes.c_void_p),
        )(("objc_msgSend", objc))
        msg_eval = ctypes.CFUNCTYPE(
            None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p,
        )(("objc_msgSend", objc))
        msg_long = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
        msg_void = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))

        cls_ctx = objc.objc_getClass(b"LAContext")
        ctx = msg_ptr(msg_ptr(cls_ctx, objc.sel_registerName(b"alloc")), objc.sel_registerName(b"init"))
        if not ctx:
            return False, "无法初始化系统指纹验证服务。"

        err = ctypes.c_void_p()
        if not msg_bool_pol(ctx, objc.sel_registerName(b"canEvaluatePolicy:error:"), 1, ctypes.byref(err)):
            msg_void(ctx, objc.sel_registerName(b"invalidate"))
            msg_void(ctx, objc.sel_registerName(b"release"))
            return False, "当前 Mac 暂不可用 Touch ID，请改用主密码解锁。"

        # 构造 Clang ABI 标准的 _NSConcreteGlobalBlock（Block_copy/release 为空操作，避免悬垂指针）
        class _BlockDescriptor(ctypes.Structure):
            _fields_ = [("reserved", ctypes.c_ulong), ("size", ctypes.c_ulong)]

        invoke_type = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_bool, ctypes.c_void_p)

        class _BlockLiteral(ctypes.Structure):
            _fields_ = [
                ("isa", ctypes.c_void_p),
                ("flags", ctypes.c_int),
                ("reserved", ctypes.c_int),
                ("invoke", invoke_type),
                ("descriptor", ctypes.POINTER(_BlockDescriptor)),
            ]

        done = threading.Event()
        outcome = [False, "Touch ID 验证未通过，请改用主密码。"]
        sel_code = objc.sel_registerName(b"code")

        def _reply(_block_ptr, success, ns_error):
            try:
                if success:
                    outcome[0] = True
                    outcome[1] = ""
                elif ns_error:
                    code = int(msg_long(ns_error, sel_code))
                    # LAErrorUserCancel=-2, LAErrorUserFallback=-3, LAErrorSystemCancel=-4, LAErrorBiometryLockout=-8
                    if code in (-2, -4):
                        outcome[1] = "已取消 Touch ID 验证。"
                    elif code == -3:
                        outcome[1] = "请点击「解锁保险库」输入主密码。"
                    elif code == -8:
                        outcome[1] = "Touch ID 尝试次数过多，请先输入主密码。"
            finally:
                done.set()

        cb = invoke_type(_reply)
        desc = _BlockDescriptor(0, ctypes.sizeof(_BlockLiteral))
        global_isa = ctypes.addressof(ctypes.c_void_p.in_dll(lib_sys, "_NSConcreteGlobalBlock"))
        # BLOCK_IS_GLOBAL = 1 << 28
        block = _BlockLiteral(global_isa, 1 << 28, 0, cb, ctypes.pointer(desc))
        ref_bundle = (cb, desc, block)
        _ACTIVE_REFS.add(ref_bundle)

        ns_reason = msg_ptr_cstr(
            objc.objc_getClass(b"NSString"),
            objc.sel_registerName(b"stringWithUTF8String:"),
            reason.encode("utf-8"),
        )
        msg_eval(
            ctx,
            objc.sel_registerName(b"evaluatePolicy:localizedReason:reply:"),
            1,
            ns_reason,
            ctypes.byref(block),
        )
        finished = done.wait(timeout=timeout)
        msg_void(ctx, objc.sel_registerName(b"invalidate"))
        msg_void(ctx, objc.sel_registerName(b"release"))
        if finished:
            _ACTIVE_REFS.discard(ref_bundle)
            return outcome[0], outcome[1]
        return False, "Touch ID 验证超时，请重试或使用主密码。"
    except (OSError, AttributeError, ValueError):
        return False, "无法唤起 Touch ID，请使用主密码解锁。"
