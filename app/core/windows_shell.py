import ctypes
from pathlib import Path
import subprocess
import sys

import pythoncom
import pywintypes
import win32gui
from win32com.propsys import propsys, pscon


APP_USER_MODEL_ID = "DeskFlow.DeskFlow"
WINDOW_PROPERTIES = (
    pscon.PKEY_AppUserModel_RelaunchCommand,
    pscon.PKEY_AppUserModel_RelaunchDisplayNameResource,
    pscon.PKEY_AppUserModel_RelaunchIconResource,
    pscon.PKEY_AppUserModel_ID,
)


def set_process_identity() -> None:
    setter = ctypes.OleDLL("shell32").SetCurrentProcessExplicitAppUserModelID
    setter.argtypes = (ctypes.c_wchar_p,)
    setter.restype = ctypes.c_long
    setter(APP_USER_MODEL_ID)


def launch_command(*arguments: str) -> str:
    target = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return subprocess.list2cmdline([str(target), *arguments])
    windowed = target.with_name("pythonw.exe")
    if windowed.is_file():
        target = windowed
    entry = Path(__file__).resolve().parents[2] / "main.py"
    return subprocess.list2cmdline([str(target), str(entry), *arguments])


def set_window_identity(hwnd: int, icon_path: Path) -> None:
    store = propsys.SHGetPropertyStoreForWindow(hwnd)
    # Set the identifier last so Explorer reads the other properties together.
    values = (launch_command(), "DeskFlow", f"{icon_path},0", APP_USER_MODEL_ID)
    for key, value in zip(WINDOW_PROPERTIES, values):
        store.SetValue(key, propsys.PROPVARIANTType(value))


def clear_window_identity(hwnd: int) -> None:
    if win32gui.IsWindow(hwnd):
        try:
            store = propsys.SHGetPropertyStoreForWindow(hwnd)
            for key in WINDOW_PROPERTIES:
                store.SetValue(key, propsys.PROPVARIANTType(None, pythoncom.VT_EMPTY))
        except pywintypes.com_error:
            # Windows may have already torn down the native window while quitting.
            pass
