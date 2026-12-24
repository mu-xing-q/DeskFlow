from dataclasses import dataclass
import os
from pathlib import Path
import sys


@dataclass(frozen=True)
class AppPaths:
    root: Path

    @classmethod
    def for_current_user(cls) -> "AppPaths":
        override = os.environ.get("DESKFLOW_HOME")
        if override:
            return cls(Path(override).expanduser())
        if sys.platform == "darwin":
            return cls(Path.home() / "Library" / "Application Support" / "DeskFlow")
        if sys.platform == "win32":
            local_app_data = os.environ.get("LOCALAPPDATA")
            base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
            return cls(base / "DeskFlow")
        xdg_data = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg_data) if xdg_data else Path.home() / ".local" / "share"
        return cls(base / "DeskFlow")

    @property
    def settings(self) -> Path:
        return self.root / "config" / "settings.json"

    @property
    def browsers(self) -> Path:
        return self.root / "config" / "browsers.json"

    @property
    def workspace(self) -> Path:
        return self.root / "data" / "workspace.db"

    @property
    def vault(self) -> Path:
        return self.root / "data" / "vault.db"

    @property
    def snippets(self) -> Path:
        return self.root / "data" / "snippets.json"

    @property
    def stickies(self) -> Path:
        return self.root / "config" / "sticky_notes.json"

    @property
    def backups(self) -> Path:
        return self.root / "backups"

    @property
    def log(self) -> Path:
        return self.root / "logs" / "deskflow.log"

    def prepare(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ("data", "config", "backups", "logs", "cache"):
            folder = self.root / name
            folder.mkdir(parents=True, exist_ok=True)
            if os.name == "posix" and name in ("data", "config", "backups"):
                try:
                    os.chmod(folder, 0o700)
                except OSError:
                    pass
