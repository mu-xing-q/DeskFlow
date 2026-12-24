from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from app.database.workspace import WorkspaceError, workspace_connection
from app.modules.browser_targets import valid_browser_key


FORMAT = "deskflow.workspace"
MAX_BYTES = 64 * 1024 * 1024
COLUMNS = {
    "categories": ("id", "module", "name"),
    "notes": ("id", "title", "body", "tags", "category_id", "favorite", "pinned",
              "created_at", "updated_at", "deleted_at"),
    "tasks": ("id", "title", "priority", "due_at", "remind_at", "reminded_at", "completed_at", "created_at"),
    "shortcuts": ("id", "title", "kind", "target", "arguments", "description", "tags", "category_id",
                  "favorite", "pinned", "position", "created_at", "last_used_at", "browser"),
}
TEXT = {"module", "name", "title", "body", "tags", "kind", "target", "arguments", "description", "browser"}
NULLABLE = {"category_id", "deleted_at", "due_at", "remind_at", "reminded_at", "completed_at", "last_used_at"}


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _read_rows(connection):
    return {table: [dict(row) for row in connection.execute(
        f"SELECT {','.join(columns)} FROM {table} ORDER BY id"
    )] for table, columns in COLUMNS.items()}


def _write_bundle(path: Path, rows):
    data = _encode({"format": FORMAT, "version": 2, "sha256": sha256(_encode(rows)).hexdigest(), "tables": rows})
    if len(data) > MAX_BYTES:
        raise WorkspaceError("普通工作区备份超过 64 MiB。")
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as output:
            temporary = Path(output.name)
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _load_bundle(path: Path):
    try:
        with path.open("rb") as source:
            data = source.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise WorkspaceError("备份文件超过 64 MiB。")
        envelope = json.loads(data)
        if not isinstance(envelope, dict) or envelope.get("format") != FORMAT or envelope.get("version") not in (1, 2):
            raise WorkspaceError("请选择 DeskFlow 普通工作区备份。")
        rows, digest = envelope.get("tables"), envelope.get("sha256")
        if not isinstance(digest, str) or not compare_digest(digest, sha256(_encode(rows)).hexdigest()):
            raise WorkspaceError("备份校验失败。")
        _validate(rows, envelope["version"])
        return rows
    except (ValueError, TypeError, RecursionError, OverflowError) as error:
        raise WorkspaceError("无法读取备份，文件格式或内容无效。") from error


def _validate(rows, version):
    if not isinstance(rows, dict) or rows.keys() != COLUMNS.keys():
        raise WorkspaceError("备份缺少工作区数据表。")
    categories = {}
    for table, columns in COLUMNS.items():
        legacy_shortcuts = table == "shortcuts" and version == 1
        expected = set(columns) - {"browser"} if legacy_shortcuts else set(columns)
        seen = set()
        if not isinstance(rows[table], list):
            raise WorkspaceError("备份中的记录格式无效。")
        for row in rows[table]:
            if not isinstance(row, dict) or row.keys() != expected:
                raise WorkspaceError("备份中的字段无效。")
            if legacy_shortcuts:
                row["browser"] = ""
            for key, value in row.items():
                if key in TEXT:
                    valid = isinstance(value, str)
                elif value is None:
                    valid = key in NULLABLE
                else:
                    limit = 253402214399 if key.endswith("_at") else 2**63 - 2
                    valid = type(value) is int and 0 <= value <= limit
                if not valid:
                    raise WorkspaceError("备份中的字段类型或数值无效。")
            if table == "shortcuts":
                if not valid_browser_key(row["browser"]) or row["browser"] and row["kind"] != "website":
                    raise WorkspaceError("备份中的浏览器选项无效。")
            if row["id"] <= 0 or row["id"] in seen:
                raise WorkspaceError("备份中存在无效或重复的记录编号。")
            seen.add(row["id"])
            if table == "categories":
                if row["module"] not in {"notes", "launcher"} or not row["name"].strip():
                    raise WorkspaceError("备份中的分类无效。")
                categories[row["id"]] = row["module"]
            elif row.get("category_id") is not None:
                module = "notes" if table == "notes" else "launcher"
                if categories.get(row["category_id"]) != module:
                    raise WorkspaceError("备份中的分类引用无效。")


def _insert(connection, table, data):
    keys = tuple(data)
    return connection.execute(
        f"INSERT INTO {table}({','.join(keys)}) VALUES ({','.join('?' for _ in keys)})",
        tuple(data.values()),
    ).lastrowid


def _restore(connection, rows):
    for table in reversed(COLUMNS):
        connection.execute(f"DELETE FROM {table}")
    for table in COLUMNS:
        for row in rows[table]:
            _insert(connection, table, row)


def _merge(connection, rows, current):
    categories = {(row["module"], row["name"]): row["id"] for row in current["categories"]}
    ids = {}
    for record in rows["categories"]:
        key = record["module"], record["name"]
        if key not in categories:
            categories[key] = _insert(connection, "categories", {"module": key[0], "name": key[1]})
        ids[record["id"]] = categories[key]
    added = 0
    for table in ("notes", "tasks", "shortcuts"):
        columns = tuple(key for key in COLUMNS[table] if key not in ("id", "position"))
        known = {tuple(row[key] for key in columns) for row in current[table]}
        position = max((row.get("position", 0) for row in current[table]), default=0)
        incoming = sorted(rows[table], key=lambda row: row['position']) if table == 'shortcuts' else rows[table]
        for row in incoming:
            data = {key: row[key] for key in columns}
            if data.get("category_id") is not None:
                data["category_id"] = ids[data["category_id"]]
            signature = tuple(data.values())
            if signature in known:
                continue
            if table == "shortcuts":
                position += 1
                data["position"] = position
            _insert(connection, table, data)
            known.add(signature)
            added += 1
    return added


def transfer(workspace: Path, backup_dir: Path, operation: str, file: Path) -> str:
    file = file.resolve()
    root = workspace.resolve().parent.parent
    backup_dir = backup_dir.resolve()
    if file.is_relative_to(root) and not file.is_relative_to(backup_dir):
        raise WorkspaceError("请选择应用备份目录或应用数据目录之外的位置。")

    if operation == "export":
        with workspace_connection(workspace, timeout=3) as connection:
            connection.execute("BEGIN")
            rows = _read_rows(connection)
        _write_bundle(file, rows)
        return "普通工作区备份已导出。"

    rows = _load_bundle(file)
    with workspace_connection(workspace, timeout=3) as connection:
        connection.execute("BEGIN IMMEDIATE")
        current = _read_rows(connection)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        recovery = backup_dir / f"操作前-{stamp}-{uuid4().hex[:8]}.json"
        _write_bundle(recovery, current)
        if operation == "restore":
            _restore(connection, rows)
            message = "已恢复普通工作区。"
        else:
            added = _merge(connection, rows, current)
            message = f"合并完成，新增 {added} 条记录。"
        if connection.execute("PRAGMA foreign_key_check").fetchone():
            raise WorkspaceError("导入数据未通过完整性检查，当前工作区已保留。")
    return f"{message} 原数据已保存为 {recovery.name}"
