from datetime import datetime, timedelta
from pathlib import Path
import time

from app.database.workspace import WorkspaceError, workspace_connection
from app.modules.browser_targets import valid_browser_key


def timestamp() -> int:
    return int(time.time())


def day_bounds(now=None) -> tuple[int, int, int]:
    now = now or datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return tuple(int((start + timedelta(days=days)).timestamp()) for days in (0, 1, 8))


def display_time(value) -> str:
    if value is None:
        return "—"
    try:
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M")
    except (ValueError, OSError, OverflowError):
        return "—"


def normalize_tags(text: str) -> str:
    return "，".join(dict.fromkeys(
        part.strip().lstrip("#") for part in text.replace("，", ",").split(",") if part.strip().lstrip("#")
    ))


class WorkspaceData:
    def __init__(self, path: Path):
        self.path = path

    def _list(self, sql, parameters=()):
        with workspace_connection(self.path) as connection:
            return [dict(row) for row in connection.execute(sql, parameters)]

    def _write(self, sql, parameters=()):
        with workspace_connection(self.path) as connection:
            cursor = connection.execute(sql, parameters)
            return cursor.lastrowid

    def _one(self, sql, parameters):
        return next(iter(self._list(sql, parameters)), None)

    def categories(self, module):
        return self._list("SELECT id, name FROM categories WHERE module=? ORDER BY id", (module,))

    def set_category(self, module, name, category_id=None):
        name = name.strip()
        if not name:
            raise WorkspaceError("分类名称不能为空。")
        if category_id is None:
            self._write("INSERT INTO categories(module,name) VALUES (?,?)", (module, name))
        else:
            self._write("UPDATE categories SET name=? WHERE id=? AND module=?", (name, category_id, module))

    def remove_category(self, module, category_id):
        self._write("DELETE FROM categories WHERE id=? AND module=?", (category_id, module))

    def notes(self, search="", *, category=None, mode="all"):
        where = ["notes.deleted_at IS NOT NULL" if mode == "trash" else "notes.deleted_at IS NULL"]
        args = []
        if mode == "favorite":
            where.append("notes.favorite=1")
        if category is not None:
            where.append("notes.category_id=?")
            args.append(category)
        for word in search.casefold().split():
            where.append("instr(lower(notes.title || ' ' || notes.body || ' ' || notes.tags || ' ' || coalesce(categories.name,'')),?)")
            args.append(word)
        return self._list(
            "SELECT notes.id, notes.title, notes.tags, notes.favorite, notes.pinned, notes.updated_at, "
            "substr(notes.body, 1, 140) AS excerpt, "
            "categories.name AS category FROM notes LEFT JOIN categories ON categories.id=notes.category_id "
            "WHERE " + " AND ".join(where) + " ORDER BY notes.pinned DESC, notes.updated_at DESC, notes.id DESC",
            args,
        )

    def note(self, note_id):
        return self._one("SELECT * FROM notes WHERE id=?", (note_id,))

    def create_note(self, *, title="未命名备忘录", body=""):
        now = timestamp()
        return self._write(
            "INSERT INTO notes(title,body,created_at,updated_at) VALUES (?,?,?,?)", (title, body, now, now),
        )

    def save_note(self, note_id, *, title, body, tags, category_id, favorite, pinned):
        with workspace_connection(self.path) as connection:
            cursor = connection.execute(
                """UPDATE notes SET title=?,body=?,tags=?,category_id=?,favorite=?,pinned=?,updated_at=?
                   WHERE id=? AND deleted_at IS NULL""",
                (title.strip() or "未命名备忘录", body, normalize_tags(tags), category_id, favorite, pinned,
                 timestamp(), note_id),
            )
            if not cursor.rowcount:
                raise WorkspaceError("这条备忘录已在其他窗口移除，编辑内容仍在当前窗口。")

    def trash_note(self, note_id, *, restore=False):
        self._write("UPDATE notes SET deleted_at=? WHERE id=?", (None if restore else timestamp(), note_id))

    def delete_note(self, note_id):
        self._write("DELETE FROM notes WHERE id=? AND deleted_at IS NOT NULL", (note_id,))

    def tasks(self, mode="all", *, now=None):
        now = now or datetime.now()
        start, tomorrow, following = day_bounds(now)
        filters = {
            "all": ("completed_at IS NULL", ()),
            "today": ("completed_at IS NULL AND due_at>=? AND due_at<?", (start, tomorrow)),
            "soon": ("completed_at IS NULL AND due_at>=? AND due_at<?", (tomorrow, following)),
            "overdue": ("completed_at IS NULL AND due_at<?", (int(now.timestamp()),)),
            "done": ("completed_at IS NOT NULL", ()),
        }
        condition, args = filters[mode]
        order = "completed_at DESC, id DESC" if mode == "done" else "due_at IS NULL, due_at, priority DESC, id DESC"
        return self._list(f"SELECT * FROM tasks WHERE {condition} ORDER BY {order}", args)

    def task(self, identifier):
        return self._one("SELECT * FROM tasks WHERE id=?", (identifier,))

    def shortcut(self, identifier):
        return self._one("SELECT * FROM shortcuts WHERE id=?", (identifier,))

    def save_task(self, *, title, priority=1, due_at=None, remind_at=None, task_id=None):
        title = title.strip()
        if not title:
            raise WorkspaceError("待办内容不能为空。")
        if task_id is None:
            return self._write(
                "INSERT INTO tasks(title,priority,due_at,remind_at,created_at) VALUES (?,?,?,?,?)",
                (title, priority, due_at, remind_at, timestamp()),
            )
        self._write(
            """UPDATE tasks SET title=?,priority=?,due_at=?,
               reminded_at=CASE WHEN remind_at IS ? THEN reminded_at ELSE NULL END,remind_at=? WHERE id=?""",
            (title, priority, due_at, remind_at, remind_at, task_id),
        )
        return task_id

    def complete_task(self, task_id, done):
        self._write("UPDATE tasks SET completed_at=? WHERE id=?", (timestamp() if done else None, task_id))

    def delete_task(self, task_id):
        self._write("DELETE FROM tasks WHERE id=?", (task_id,))

    def claim_reminders(self, now=None):
        now = timestamp() if now is None else now
        with workspace_connection(self.path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            found = [dict(row) for row in connection.execute(
                """SELECT id,title,remind_at FROM tasks
                   WHERE completed_at IS NULL AND reminded_at IS NULL AND remind_at<=? ORDER BY remind_at,id""",
                (now,),
            )]
            connection.executemany(
                "UPDATE tasks SET reminded_at=? WHERE id=?", ((now, row["id"]) for row in found),
            )
        return found

    def shortcuts(self, search="", *, category=None, mode="all"):
        conditions = ["1=1"]
        args = []
        if category is not None:
            conditions.append("shortcuts.category_id=?")
            args.append(category)
        if mode == "favorite":
            conditions.append("shortcuts.favorite=1")
        if mode == "recent":
            conditions.append("shortcuts.last_used_at IS NOT NULL")
        for word in search.casefold().split():
            conditions.append(
                "instr(lower(shortcuts.title || ' ' || shortcuts.target || ' ' || shortcuts.tags || ' ' || "
                "shortcuts.description || ' ' || coalesce(categories.name,'')),?)"
            )
            args.append(word)
        order = "last_used_at DESC, shortcuts.id DESC" if mode == "recent" else "pinned DESC, position, shortcuts.id"
        return self._list(
            "SELECT shortcuts.*, categories.name AS category FROM shortcuts "
            "LEFT JOIN categories ON categories.id=shortcuts.category_id "
            "WHERE " + " AND ".join(conditions) + " ORDER BY " + order,
            args,
        )

    def save_shortcut(self, *, title, kind, target, arguments, description, tags,
                      category_id, favorite, pinned, shortcut_id=None, browser=""):
        title = title.strip()
        if not title:
            raise WorkspaceError("快捷入口名称不能为空。")
        if not valid_browser_key(browser) or browser and kind != "website":
            raise WorkspaceError("请选择受支持的浏览器。")
        values = (title, kind, target.strip(), arguments, description.strip(), normalize_tags(tags),
                  category_id, favorite, pinned, browser)
        if shortcut_id is None:
            return self._write(
                """INSERT INTO shortcuts(title,kind,target,arguments,description,tags,category_id,favorite,pinned,
                   browser,position,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,
                   (SELECT coalesce(max(position),0)+1 FROM shortcuts),?)""",
                (*values, timestamp()),
            )
        self._write(
            """UPDATE shortcuts SET title=?,kind=?,target=?,arguments=?,description=?,tags=?,category_id=?,
               favorite=?,pinned=?,browser=? WHERE id=?""",
            (*values, shortcut_id),
        )
        return shortcut_id

    def delete_shortcut(self, shortcut_id):
        self._write("DELETE FROM shortcuts WHERE id=?", (shortcut_id,))

    def mark_opened(self, shortcut_id):
        self._write("UPDATE shortcuts SET last_used_at=? WHERE id=?", (timestamp(), shortcut_id))

    def reorder_shortcuts(self, identifiers):
        with workspace_connection(self.path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = [row[0] for row in connection.execute("SELECT id FROM shortcuts")]
            if sorted(identifiers) != sorted(current):
                raise WorkspaceError("入口列表已变化，请刷新后重试。")
            connection.executemany(
                "UPDATE shortcuts SET position=? WHERE id=?",
                ((position, identifier) for position, identifier in enumerate(identifiers, 1)),
            )

    def dashboard(self):
        start, end, _ = day_bounds()
        with workspace_connection(self.path) as connection:
            rows = connection.execute(
                "SELECT id,title FROM tasks WHERE completed_at IS NULL AND due_at>=? AND due_at<? "
                "ORDER BY priority DESC,due_at LIMIT 3", (start, end),
            )
            today = [dict(row) for row in rows]
            count = connection.execute(
                "SELECT count(*) FROM tasks WHERE completed_at IS NULL AND due_at>=? AND due_at<?", (start, end),
            ).fetchone()[0]
            notes = [dict(row) for row in connection.execute(
                "SELECT id,title FROM notes WHERE deleted_at IS NULL ORDER BY updated_at DESC,id DESC LIMIT 3"
            )]
            favorites = [dict(row) for row in connection.execute(
                "SELECT * FROM shortcuts WHERE kind='website' AND favorite=1 "
                "ORDER BY pinned DESC, position LIMIT 3"
            )]
            apps = [dict(row) for row in connection.execute(
                "SELECT * FROM shortcuts WHERE kind='application' ORDER BY pinned DESC, favorite DESC, position LIMIT 3"
            )]
        return today, count, notes, favorites, apps
