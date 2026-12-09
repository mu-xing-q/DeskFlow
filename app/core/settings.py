from dataclasses import asdict, dataclass
import json
import logging
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


PET_SIZE_MIN = 50
PET_SIZE_MAX = 200
PET_SIZE_DEFAULT = 100
PET_STYLE_DEFAULT = "mushroom"
PET_STYLES = {
    "mushroom": "像素红蘑菇",
    "seal": "小海豹糯糯",
    "sponge": "阳光小海绵",
}
HOTKEY_ACTIONS = {
    "search": "全局搜索", "workbench": "打开工作台", "note": "快速备忘录",
    "task": "快速待办", "lock": "锁定保险库",
}
# macOS 上 Qt 的 Ctrl 对应 Command，Meta 对应 Control；使用 Meta+Alt+Space (⌃⌥Space) 避免与 Finder 搜索 ⌘⌥Space 冲突
_DEFAULT_SEARCH_HOTKEY = "Meta+Alt+Space" if sys.platform == "darwin" else "Ctrl+Alt+Space"
DEFAULT_HOTKEYS = tuple((name, _DEFAULT_SEARCH_HOTKEY if name == "search" else "") for name in HOTKEY_ACTIONS)
THEME_OPTIONS = {"light": "浅色", "dark": "深色", "system": "跟随系统"}
SKIN_DEFAULT = "paper"
SKIN_OPTIONS = {
    "paper": "暖纸手账（简约基础）",
    "mushroom": "森林小红菇（卡通主题）",
    "sponge": "海绵海底（卡通主题）",
}
PAGES = {
    "home": "工作台",
    "monitor": "系统监控",
    "processes": "运行中的软件",
    "notes": "备忘录",
    "tasks": "待办事项",
    "snippets": "常用语",
    "vault": "个人保险库",
    "launcher": "快捷导航",
    "settings": "设置",
}


@dataclass(frozen=True)
class Settings:
    theme: str = "light"
    skin: str = SKIN_DEFAULT
    startup_page: str = "home"
    close_to_tray: bool = True
    autostart: bool = False
    window_geometry: str | None = None
    hotkeys: tuple[tuple[str, str], ...] = DEFAULT_HOTKEYS
    system_interval: int = 2
    process_interval: int = 4
    monitor_paused: bool = False
    hidden_sampling: bool = True
    cpu_alert: bool = True
    cpu_threshold: int = 90
    alert_duration: int = 30
    protected_paths: tuple[str, ...] = ()
    pet_visible: bool = True
    pet_style: str = PET_STYLE_DEFAULT
    pet_size: int = PET_SIZE_DEFAULT
    pet_opacity: int = 100
    pet_position: tuple[int, int] | None = None
    water_reminder: bool = False
    water_interval: int = 45
    eye_reminder: bool = False
    eye_interval: int = 40
    vault_lock_minutes: int = 5
    vault_clip_seconds: int = 30


class SettingsStore:
    def __init__(self, path: Path):
        self.path = path

    def load(self) -> Settings:
        try:
            document = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return Settings()
        except (OSError, UnicodeError, ValueError):
            logging.getLogger(__name__).warning("Settings could not be read")
            return Settings()

        if not isinstance(document, dict):
            return Settings()

        theme = document.get("theme")
        skin = document.get("skin")
        startup_page = document.get("startup_page")
        pet_style = document.get("pet_style")
        close_to_tray = document.get("close_to_tray")
        defaults = Settings()

        def bounded(key: str, low: int, high: int) -> int:
            value = document.get(key)
            return value if type(value) is int and low <= value <= high else getattr(defaults, key)

        def boolean(key: str) -> bool:
            value = document.get(key)
            return value if isinstance(value, bool) else getattr(defaults, key)

        protected = document.get("protected_paths")
        paths = (
            tuple(dict.fromkeys(
                os.path.normcase(os.path.normpath(path)) for path in protected
                if isinstance(path, str) and os.path.isabs(path)
            ))
            if isinstance(protected, list) else ()
        )
        coordinates = document.get("pet_position")
        position = (
            tuple(coordinates)
            if isinstance(coordinates, list) and len(coordinates) == 2
            and all(type(value) is int and abs(value) <= 100_000 for value in coordinates)
            else None
        )
        geometry = document.get("window_geometry")
        if not (isinstance(geometry, str) and 0 < len(geometry) <= 512
                and len(geometry) % 2 == 0 and all(value in "0123456789abcdef" for value in geometry)):
            geometry = None
        shortcuts = dict(DEFAULT_HOTKEYS)
        saved_shortcuts = document.get("hotkeys")
        if isinstance(saved_shortcuts, list):
            for pair in saved_shortcuts:
                if (isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], str)
                        and pair[0] in shortcuts and isinstance(pair[1], str) and len(pair[1]) <= 50):
                    shortcuts[pair[0]] = pair[1]
        return Settings(
            theme=theme if isinstance(theme, str) and theme in THEME_OPTIONS else defaults.theme,
            skin=skin if isinstance(skin, str) and skin in SKIN_OPTIONS else defaults.skin,
            startup_page=(
                startup_page if isinstance(startup_page, str) and startup_page in PAGES
                else defaults.startup_page
            ),
            close_to_tray=(
                close_to_tray if isinstance(close_to_tray, bool) else defaults.close_to_tray
            ),
            autostart=boolean("autostart"),
            window_geometry=geometry,
            hotkeys=tuple(shortcuts.items()),
            system_interval=bounded("system_interval", 1, 15),
            process_interval=bounded("process_interval", 3, 30),
            monitor_paused=boolean("monitor_paused"),
            hidden_sampling=boolean("hidden_sampling"),
            cpu_alert=boolean("cpu_alert"),
            cpu_threshold=bounded("cpu_threshold", 50, 100),
            alert_duration=bounded("alert_duration", 5, 300),
            protected_paths=paths,
            pet_visible=boolean("pet_visible"),
            pet_style=pet_style if isinstance(pet_style, str) and pet_style in PET_STYLES else defaults.pet_style,
            pet_size=bounded("pet_size", PET_SIZE_MIN, PET_SIZE_MAX),
            pet_opacity=bounded("pet_opacity", 55, 100),
            pet_position=position,
            water_reminder=boolean("water_reminder"),
            water_interval=bounded("water_interval", 15, 180),
            eye_reminder=boolean("eye_reminder"),
            eye_interval=bounded("eye_interval", 15, 180),
            vault_lock_minutes=bounded("vault_lock_minutes", 1, 120),
            vault_clip_seconds=bounded("vault_clip_seconds", 5, 120),
        )

    def save(self, settings: Settings) -> None:
        # A temporary file in the same directory keeps replacement atomic on Windows.
        temporary = None
        try:
            with NamedTemporaryFile(
                dir=self.path.parent, mode="w", encoding="utf-8", delete=False
            ) as handle:
                temporary = Path(handle.name)
                json.dump(asdict(settings), handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            temporary.replace(self.path)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
