import winreg

from app.core.windows_shell import launch_command


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "DeskFlow"


def set_autostart(enabled: bool):
    if enabled:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, launch_command("--background"))
        return
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, VALUE)
    except FileNotFoundError:
        pass
