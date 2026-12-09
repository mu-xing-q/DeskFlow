from pathlib import Path
from urllib.parse import urlsplit
import os
import subprocess
import sys

from app.database.workspace import WorkspaceError


KINDS = {
    "website": "网站", "application": "软件", "file": "文件",
    "folder": "文件夹", "command": "命令或脚本",
}
WIN_SCRIPTS = {".ps1", ".cmd", ".bat"}
MAC_SCRIPTS = {".sh", ".zsh", ".bash", ".command", ".py", ".rb", ".pl"}
SCRIPTS = WIN_SCRIPTS if sys.platform == "win32" else MAC_SCRIPTS
EXECUTABLE_FILES = WIN_SCRIPTS | MAC_SCRIPTS | {
    ".app", ".appref-ms", ".com", ".cpl", ".exe", ".hta", ".inf", ".ins", ".isp", ".jar",
    ".js", ".jse", ".lnk", ".msc", ".msi", ".msp", ".pif", ".pkg", ".ps1xml",
    ".pyw", ".reg", ".scf", ".scr", ".sct", ".url",
    ".vb", ".vbe", ".vbs", ".ws", ".wsc", ".wsf", ".wsh",
}


def _is_windows_abs(value: str) -> bool:
    return len(value) >= 3 and value[0].isalpha() and value[1] == ":" and value[2] in ("\\", "/")


def validate_target(kind: str, value: str) -> str:
    value = value.strip()
    if not value or any(ord(char) < 32 for char in value):
        raise WorkspaceError("请输入有效地址或路径。")
    if kind == "website":
        try:
            url = urlsplit(value)
            if not url.scheme:
                value = "https://" + value
                url = urlsplit(value)
            if (
                url.scheme.lower() not in ("http", "https") or not url.hostname
                or url.username is not None or url.password is not None or "\\" in value
                or any(char.isspace() for char in value)
            ):
                raise ValueError
            if url.port == 0:
                raise ValueError
        except ValueError as error:
            raise WorkspaceError("网址只支持有效的 HTTP 或 HTTPS 链接。") from error
        return value
    if kind not in KINDS:
        raise WorkspaceError("未知的快捷入口类型。")
    path = Path(value)
    if not path.is_absolute() or value.startswith(("\\\\", "//")):
        raise WorkspaceError("请选择本地磁盘上的绝对路径。")
    suffix = path.suffix.casefold()
    if sys.platform == "win32":
        if kind == "application" and suffix != ".exe":
            raise WorkspaceError("软件入口请选择 .exe 文件。")
        if kind == "file" and suffix in EXECUTABLE_FILES:
            raise WorkspaceError("请选择软件或命令类型打开可执行目标。")
        if kind == "command" and suffix not in {".exe", *WIN_SCRIPTS}:
            raise WorkspaceError("命令或脚本支持 .exe、.ps1、.bat 和 .cmd。")
    elif sys.platform == "darwin":
        if kind == "application" and suffix != ".app" and not (path.is_file() and os.access(path, os.X_OK)):
            raise WorkspaceError("软件入口请选择 .app 应用或可执行文件。")
        if kind == "file" and suffix in EXECUTABLE_FILES:
            raise WorkspaceError("请选择软件或命令类型打开可执行目标。")
        if kind == "command" and suffix not in MAC_SCRIPTS and suffix != "":
            raise WorkspaceError("命令或脚本支持 .sh、.zsh、.bash、.command、.py 或无后缀可执行文件。")
    else:
        if kind == "file" and suffix in EXECUTABLE_FILES:
            raise WorkspaceError("请选择软件或命令类型打开可执行目标。")
    return str(path)


def open_target(kind: str, target: str, arguments: str = ""):
    path = Path(validate_target(kind, target))
    if sys.platform == "win32":
        if kind == "folder" and not path.is_dir() or kind != "folder" and not path.is_file():
            raise WorkspaceError("本地目标不存在或无法访问。")
        if kind != "command":
            os.startfile(path)
            return
        args = [line for line in arguments.splitlines() if line]
        suffix = path.suffix.lower()
        if suffix in {".cmd", ".bat"}:
            if args:
                raise WorkspaceError("批处理入口不支持附加参数。")
            os.startfile(path)
            return
        if suffix == ".ps1":
            powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            command = [str(powershell), "-NoProfile", "-File", str(path), *args]
        else:
            command = [str(path), *args]
        subprocess.Popen(command, cwd=path.parent)
        return

    if sys.platform == "darwin":
        if kind == "folder":
            if not path.is_dir():
                raise WorkspaceError("本地文件夹不存在或无法访问。")
            subprocess.Popen(["/usr/bin/open", str(path)])
            return
        if kind == "application":
            if path.suffix.casefold() == ".app":
                if not path.is_dir():
                    raise WorkspaceError("应用程序不存在或无法访问。")
                subprocess.Popen(["/usr/bin/open", "-a", str(path)])
                return
            if not path.is_file() or not os.access(path, os.X_OK):
                raise WorkspaceError("可执行程序不存在或缺少执行权限。")
            subprocess.Popen([str(path)], cwd=path.parent)
            return
        if kind == "file":
            if not path.is_file():
                raise WorkspaceError("本地文件不存在或无法访问。")
            subprocess.Popen(["/usr/bin/open", str(path)])
            return
        # command
        if not path.is_file():
            raise WorkspaceError("本地脚本或命令不存在或无法访问。")
        args = [line for line in arguments.splitlines() if line]
        suffix = path.suffix.casefold()
        interpreters = {
            ".sh": "/bin/sh",
            ".bash": "/bin/bash",
            ".zsh": "/bin/zsh",
            ".command": "/bin/zsh",
            ".py": sys.executable,
            ".rb": "/usr/bin/ruby",
            ".pl": "/usr/bin/perl",
        }
        if suffix in interpreters:
            command = [interpreters[suffix], str(path), *args]
        elif os.access(path, os.X_OK):
            command = [str(path), *args]
        else:
            raise WorkspaceError("该文件缺少可执行权限，无法作为命令运行。")
        subprocess.Popen(command, cwd=path.parent)
        return

    if not path.exists():
        raise WorkspaceError("本地目标不存在或无法访问。")
    if kind != "command":
        subprocess.Popen(["xdg-open", str(path)])
    else:
        args = [line for line in arguments.splitlines() if line]
        subprocess.Popen([str(path), *args], cwd=path.parent)


# 保留原函数名别名以兼容已有导入与测试
windows_open = open_target
