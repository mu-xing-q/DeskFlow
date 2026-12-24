from contextlib import contextmanager
from pathlib import Path
import sqlite3


SCHEMA_VERSION = 3
DEFAULT_CATEGORIES = {
    "notes": ("工作事项", "个人生活", "临时记录", "灵感收集"),
    "launcher": ("AI 工具", "工作平台", "开发工具", "设计工具", "学习资源", "常用文件"),
}


class WorkspaceError(Exception):
    """A local workspace operation that could not be completed safely."""


@contextmanager
def workspace_connection(path: Path, *, timeout: float = 0.2):
    connection = sqlite3.connect(path, timeout=timeout)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_workspace(path: Path) -> None:
    with workspace_connection(path, timeout=2) as connection:
        connection.execute("BEGIN IMMEDIATE")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise WorkspaceError("数据库版本高于当前应用支持的版本。")
        if version == 0:
            _apply_initial_migration(connection)
        if version < 2:
            _apply_records_migration(connection)
        if version < 3:
            connection.execute("ALTER TABLE shortcuts ADD COLUMN browser TEXT NOT NULL DEFAULT ''")
            connection.execute("PRAGMA user_version = 3")
        results = [tuple(row) for row in connection.execute("PRAGMA quick_check")]
        if results != [("ok",)] or connection.execute("PRAGMA foreign_key_check").fetchone():
            raise WorkspaceError("本地数据库未通过完整性检查。")


def _apply_initial_migration(connection: sqlite3.Connection) -> None:
    connection.execute("""
        CREATE TABLE categories (
            id INTEGER PRIMARY KEY,
            module TEXT NOT NULL,
            name TEXT NOT NULL,
            UNIQUE (module, name)
        )
    """)
    connection.executemany(
        "INSERT INTO categories (module, name) VALUES (?, ?)",
        ((module, name) for module, names in DEFAULT_CATEGORIES.items() for name in names),
    )
    connection.execute("PRAGMA user_version = 1")


def _apply_records_migration(connection: sqlite3.Connection) -> None:
    statements = (
        """CREATE TABLE notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, body TEXT NOT NULL,
            tags TEXT NOT NULL DEFAULT '', category_id INTEGER REFERENCES categories ON DELETE SET NULL,
            favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0, 1)),
            pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0, 1)),
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, deleted_at INTEGER
        )""",
        """CREATE TABLE tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, priority INTEGER NOT NULL
                DEFAULT 1 CHECK(priority IN (0, 1, 2)), due_at INTEGER, remind_at INTEGER,
            reminded_at INTEGER, completed_at INTEGER, created_at INTEGER NOT NULL
        )""",
        """CREATE TABLE shortcuts (
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, kind TEXT NOT NULL CHECK
                (kind IN ('website', 'application', 'file', 'folder', 'command')),
            target TEXT NOT NULL, arguments TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
            tags TEXT NOT NULL DEFAULT '', category_id INTEGER REFERENCES categories ON DELETE SET NULL,
            favorite INTEGER NOT NULL DEFAULT 0 CHECK(favorite IN (0, 1)),
            pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0, 1)),
            position INTEGER NOT NULL, created_at INTEGER NOT NULL, last_used_at INTEGER
        )""",
        "CREATE INDEX notes_by_activity ON notes(deleted_at, pinned DESC, updated_at DESC)",
        "CREATE INDEX tasks_by_due ON tasks(completed_at, due_at)",
        "CREATE INDEX tasks_by_reminder ON tasks(completed_at, reminded_at, remind_at)",
        "CREATE INDEX shortcuts_by_order ON shortcuts(pinned DESC, position)",
    )
    for statement in statements:
        connection.execute(statement)
    connection.execute("PRAGMA user_version = 2")
