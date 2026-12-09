from pathlib import Path
import plistlib
import subprocess
import sys

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "DeskFlow"
LAUNCH_AGENT_LABEL = "com.deskflow.app"


def launch_agent_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LAUNCH_AGENT_LABEL}.plist"


def launch_argv(*arguments: str) -> list[str]:
    target = Path(sys.executable)
    if getattr(sys, "frozen", False):
        return [str(target), *arguments]
    if sys.platform == "win32":
        windowed = target.with_name("pythonw.exe")
        if windowed.is_file():
            target = windowed
    entry = Path(__file__).resolve().parents[2] / "main.py"
    return [str(target), str(entry), *arguments]


def startup_argv() -> list[str]:
    return launch_argv("--background")


def startup_command() -> str:
    return subprocess.list2cmdline(startup_argv())


def set_autostart(enabled: bool) -> None:
    if sys.platform == "win32":
        import winreg

        if enabled:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, VALUE, 0, winreg.REG_SZ, startup_command())
            return
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, VALUE)
        except FileNotFoundError:
            pass
        return

    if sys.platform == "darwin":
        plist_path = launch_agent_path()
        if enabled:
            plist_path.parent.mkdir(parents=True, exist_ok=True)
            argv = startup_argv()
            payload = {
                "Label": LAUNCH_AGENT_LABEL,
                "ProgramArguments": argv,
                "WorkingDirectory": str(Path(__file__).resolve().parents[2]),
                "RunAtLoad": True,
                "KeepAlive": False,
                "ProcessType": "Interactive",
            }
            with plist_path.open("wb") as stream:
                plistlib.dump(payload, stream)
            return
        plist_path.unlink(missing_ok=True)
        return

    raise OSError("当前系统暂不支持自动设置登录启动。")
