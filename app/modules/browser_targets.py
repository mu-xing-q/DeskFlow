from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import NamedTemporaryFile

from app.database.workspace import WorkspaceError


@dataclass(frozen=True)
class Browser:
    name: str
    executable: str
    windows_path: str
    bundle: str


BROWSERS = {
    "edge": Browser("Microsoft Edge", "msedge.exe", "Microsoft/Edge/Application/msedge.exe", "Microsoft Edge.app"),
    "chrome": Browser("Google Chrome", "chrome.exe", "Google/Chrome/Application/chrome.exe", "Google Chrome.app"),
    "firefox": Browser("Mozilla Firefox", "firefox.exe", "Mozilla Firefox/firefox.exe", "Firefox.app"),
    "brave": Browser("Brave", "brave.exe", "BraveSoftware/Brave-Browser/Application/brave.exe", "Brave Browser.app"),
    "vivaldi": Browser("Vivaldi", "vivaldi.exe", "Vivaldi/Application/vivaldi.exe", "Vivaldi.app"),
    "opera": Browser("Opera", "opera.exe", "Opera/launcher.exe", "Opera.app"),
    "safari": Browser("Safari", "", "", "Safari.app"),
}

_LOCAL_KEY = re.compile(r"local-[0-9a-f]{32}")
_EXECUTABLES = {browser.executable: browser.name for browser in BROWSERS.values() if browser.executable}


@dataclass(frozen=True)
class LocalBrowser:
    name: str
    path: Path
    profile: Path | None = None

    @property
    def key(self) -> str:
        identity = f"{os.path.normcase(str(self.path))}\0{os.path.normcase(str(self.profile or ''))}"
        return "local-" + sha256(identity.encode("utf-8")).hexdigest()[:32]


def valid_browser_key(value) -> bool:
    return isinstance(value, str) and (value in BROWSERS or value == "" or bool(_LOCAL_KEY.fullmatch(value)))


def _local_path(path: Path) -> bool:
    return path.is_absolute() and not str(path).startswith("\\\\")


def _registered_executables(name: str):
    import winreg

    location = rf"Software\Microsoft\Windows\CurrentVersion\App Paths\{name}"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, location, 0, winreg.KEY_QUERY_VALUE | view) as key:
                    value, kind = winreg.QueryValueEx(key, "")
                if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                    path = Path(os.path.expandvars(value.strip().strip('"')))
                    if path.name.casefold() == name:
                        yield path
            except OSError:
                continue


def _browser_path(browser: Browser) -> Path | None:
    if sys.platform == "win32" and browser.executable:
        for path in _registered_executables(browser.executable):
            if _local_path(path) and path.is_file():
                return path
        for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            root = os.environ.get(key)
            if root:
                for directory in (Path(root), Path(root) / "Programs"):
                    path = directory / browser.windows_path
                    if _local_path(path) and path.is_file():
                        return path
    elif sys.platform == "darwin":
        for directory in (Path("/Applications"), Path("/System/Applications"), Path.home() / "Applications"):
            path = directory / browser.bundle
            if path.is_dir():
                return path
    return None


def _chrome_profile(arguments: str) -> Path | None:
    import ctypes
    from ctypes import wintypes

    split = ctypes.WinDLL("shell32").CommandLineToArgvW
    split.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    count = ctypes.c_int()
    raw = split("chrome.exe " + arguments, ctypes.byref(count))
    if not raw:
        return None
    try:
        for argument in raw[1:count.value]:
            if argument.startswith("--user-data-dir="):
                profile = Path(os.path.expandvars(argument.split("=", 1)[1]))
                if _local_path(profile):
                    return profile
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = (ctypes.c_void_p,)
        free.restype = ctypes.c_void_p
        free(raw)
    return None


def _desktop_chrome(standard: Path | None):
    try:
        import pythoncom
        import pywintypes
        from win32com.shell import shell, shellcon
    except ImportError:
        return

    try:
        desktop = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, 0, 0))
    except (OSError, pywintypes.com_error):
        return
    for shortcut in sorted(desktop.glob("*.lnk")):
        if not re.search(r"chrome|chromium|谷歌", shortcut.stem, re.IGNORECASE):
            continue
        try:
            link = pythoncom.CoCreateInstance(
                shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink,
            )
            link.QueryInterface(pythoncom.IID_IPersistFile).Load(str(shortcut))
            target = Path(link.GetPath(0)[0])
            if target.name.casefold() != "chrome.exe" or not _local_path(target) or not target.is_file():
                continue
            profile = _chrome_profile(link.GetArguments())
            if standard is not None and target == standard and profile is None:
                continue
            yield LocalBrowser(shortcut.stem, target, profile)
        except (OSError, ImportError, pywintypes.com_error):
            continue


def _read_registered(config: Path | None) -> dict[str, str]:
    if config is None:
        return {}
    try:
        values = json.loads(config.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return {}
    if not isinstance(values, dict):
        return {}
    return {key: path for key, path in values.items()
            if _LOCAL_KEY.fullmatch(key) and isinstance(path, str)}


def _custom_name(path: Path) -> str:
    name = _EXECUTABLES[path.name.casefold()]
    if path.name.casefold() == "chrome.exe":
        import win32api
        import pywintypes

        try:
            info = win32api.GetFileVersionInfo(str(path), "\\")
            return f"{name} {info['ProductVersionMS'] >> 16}（本机自选）"
        except (OSError, pywintypes.error, KeyError):
            pass
    return f"{name}（本机自选）"


def _local_browsers(config: Path | None, standard: Path | None):
    if sys.platform != "win32":
        return {}
    choices = {browser.key: browser for browser in _desktop_chrome(standard)}
    for key, value in _read_registered(config).items():
        path = Path(value)
        if (_local_path(path) and path.name.casefold() in _EXECUTABLES and path.is_file()
                and key not in choices):
            option = LocalBrowser(_custom_name(path), path)
            if option.key == key:
                choices[key] = option
    return choices


def browser_options(config: Path | None, selected=""):
    paths = {key: _browser_path(browser) for key, browser in BROWSERS.items()}
    installed = {key: BROWSERS[key].name for key, path in paths.items() if path is not None}
    local = _local_browsers(config, paths["chrome"])
    installed.update((key, browser.name) for key, browser in local.items())
    if selected and selected not in installed and valid_browser_key(selected):
        name = BROWSERS[selected].name if selected in BROWSERS else "本机自选浏览器"
        installed[selected] = f"{name}（未找到）"
    return (("系统默认浏览器", ""), *((name, key) for key, name in installed.items()))


def register_browser(config: Path, path: Path) -> str:
    if sys.platform != "win32" or not _local_path(path) or path.name.casefold() not in _EXECUTABLES or not path.is_file():
        raise WorkspaceError("请选择本机的浏览器程序，例如旧版 Chrome 的 chrome.exe。")
    resolved = path.resolve()
    if not _local_path(resolved) or resolved.name.casefold() not in _EXECUTABLES:
        raise WorkspaceError("请选择本机的浏览器程序。")
    for key, spec in BROWSERS.items():
        if _browser_path(spec) == resolved:
            return key
    for browser in _desktop_chrome(_browser_path(BROWSERS["chrome"])):
        if browser.path == resolved:
            return browser.key
    option = LocalBrowser(_custom_name(resolved), resolved)
    entries = _read_registered(config)
    entries[option.key] = str(resolved)
    temporary = None
    try:
        with NamedTemporaryFile(dir=config.parent, mode="w", encoding="utf-8", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(entries, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(config)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return option.key


def open_in_browser(key: str, url: str, config: Path | None = None) -> None:
    if not key or not valid_browser_key(key):
        raise WorkspaceError("请选择受支持的浏览器。")
    profile = None
    if key in BROWSERS:
        browser = BROWSERS[key]
        name, path = browser.name, _browser_path(browser)
    elif config is not None:
        browser = _local_browsers(config, _browser_path(BROWSERS["chrome"])).get(key)
        name, path = (browser.name, browser.path) if browser else ("本机自选浏览器", None)
        if browser is not None and path.name.casefold() == "chrome.exe":
            profile = browser.profile or config.parent.parent / "data" / "browser_profiles" / key
    else:
        raise WorkspaceError("请选择受支持的浏览器。")
    if path is None:
        raise WorkspaceError(f"本机未找到 {name}，请改选浏览器。")
    if sys.platform == "win32":
        flags = [f"--user-data-dir={profile}", "--no-first-run"] if profile is not None else []
        args = [str(path), *flags, url]
    else:
        args = ["/usr/bin/open", "-a", str(path), url]
    try:
        subprocess.Popen(args, cwd=path.parent)
    except OSError:
        raise WorkspaceError(f"无法使用 {name} 打开网址。") from None
