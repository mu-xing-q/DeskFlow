from hashlib import sha256
import os
import sys

from PySide6.QtCore import QEventLoop, QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

if sys.platform == "win32":
    import ctypes
    from ctypes.wintypes import BOOL, DWORD

    import pywintypes
    import win32con
    import win32file

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.AllowSetForegroundWindow.argtypes = (DWORD,)
    user32.AllowSetForegroundWindow.restype = BOOL
else:
    import errno
    import fcntl


class InstanceGate(QObject):
    activated = Signal()

    def __init__(self, paths, parent=None):
        super().__init__(parent)
        self.lock_path = paths.settings.parent / "instance.lock"
        digest = sha256(os.path.normcase(str(paths.root.resolve())).encode("utf-8")).hexdigest()[:24]
        self.endpoint = f"DeskFlow-{digest}"
        self.guard = None
        self._clients = set()
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.server.newConnection.connect(self._accept)

    def claim(self) -> bool:
        if sys.platform == "win32":
            # Windows 进程崩溃后会自动释放独占共享锁
            try:
                self.guard = win32file.CreateFile(
                    str(self.lock_path), win32con.GENERIC_READ | win32con.GENERIC_WRITE, 0, None,
                    win32con.OPEN_ALWAYS, win32con.FILE_ATTRIBUTE_NORMAL, None,
                )
            except pywintypes.error as error:
                if error.winerror == 32:  # ERROR_SHARING_VIOLATION
                    return False
                raise OSError("Cannot lock the local workspace") from error
        else:
            # macOS/POSIX 通过 flock 独占文件锁保证单实例，进程异常退出由内核自动释放
            fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                os.close(fd)
                if error.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                    return False
                raise OSError("Cannot lock the local workspace") from error
            self.guard = fd
            # 已取得文件锁，安全清理上次异常退出可能遗留的 Unix domain socket
            QLocalServer.removeServer(self.endpoint)

        if not self.server.listen(self.endpoint):
            self.close()
            raise OSError("Cannot listen for local activation")
        return True

    def wake_existing(self) -> bool:
        for _ in range(15):
            client = QLocalSocket()
            loop = QEventLoop()
            timer = QTimer(singleShot=True, interval=235)
            timer.timeout.connect(loop.quit)
            acknowledged = False

            def read_answer():
                nonlocal acknowledged
                while client.canReadLine():
                    line = bytes(client.readLine(32)).strip()
                    if line.startswith(b"pid ") and line[4:].isdigit():
                        pid = int(line[4:])
                        if sys.platform == "win32" and 0 < pid < 0xFFFFFFFF:
                            user32.AllowSetForegroundWindow(pid)
                        client.write(b"show\n")
                        client.flush()
                    elif line == b"ok":
                        acknowledged = True
                        loop.quit()

            client.readyRead.connect(read_answer)
            timer.start()
            client.connectToServer(self.endpoint)
            if not acknowledged:
                loop.exec()
            timer.stop()
            client.abort()
            if acknowledged:
                return True
        return False

    def _accept(self):
        while self.server.hasPendingConnections():
            client = self.server.nextPendingConnection()
            if client is None:
                continue
            self._clients.add(client)
            client.setReadBufferSize(32)
            client.disconnected.connect(self._cleanup_client)
            client.readyRead.connect(self._on_client_ready)
            timeout = QTimer(client)
            timeout.setSingleShot(True)
            timeout.setInterval(1500)
            timeout.timeout.connect(self._timeout_client)
            timeout.start()
            client.write(f"pid {os.getpid()}\n".encode("ascii"))
            client.flush()
            if client.bytesAvailable():
                self._request(client)

    def _timeout_client(self):
        timer = self.sender()
        client = timer.parent() if timer is not None else None
        if isinstance(client, QLocalSocket):
            client.disconnectFromServer()

    def _on_client_ready(self):
        client = self.sender()
        if isinstance(client, QLocalSocket):
            self._request(client)

    def _cleanup_client(self):
        client = self.sender()
        if client is not None:
            self._clients.discard(client)
            client.deleteLater()

    def _request(self, client):
        if client.canReadLine():
            if bytes(client.readLine(16)) == b"show\n":
                self.activated.emit()
                client.write(b"ok\n")
                client.flush()
            client.disconnectFromServer()

    def close(self):
        for client in list(self._clients):
            self._clients.discard(client)
            try:
                client.disconnected.disconnect(self._cleanup_client)
            except (RuntimeError, TypeError):
                pass
            try:
                client.readyRead.disconnect(self._on_client_ready)
            except (RuntimeError, TypeError):
                pass
            client.abort()
            client.setParent(None)
            client.deleteLater()
        self.server.close()
        if sys.platform != "win32" and self.guard is not None:
            QLocalServer.removeServer(self.endpoint)
        if self.guard is not None:
            if sys.platform == "win32":
                self.guard.Close()
            else:
                try:
                    fcntl.flock(self.guard, fcntl.LOCK_UN)
                finally:
                    os.close(self.guard)
            self.guard = None
