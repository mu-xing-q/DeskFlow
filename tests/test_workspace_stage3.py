from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest

from app.database.workspace import (
    SCHEMA_VERSION, WorkspaceError, _apply_initial_migration, initialize_workspace, workspace_connection,
)
from app.modules.shortcut_targets import validate_target
from app.modules.workspace_backup import _encode, transfer
from app.modules.workspace_data import WorkspaceData


class WorkspaceStageThreeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.backups = self.root / "backups"
        self.backups.mkdir()
        self.path = self.root / "data" / "workspace.db"
        self.path.parent.mkdir()
        with workspace_connection(self.path) as connection:
            _apply_initial_migration(connection)
            connection.execute("UPDATE categories SET name='迁移前用户分类' WHERE name='工作事项'")
        initialize_workspace(self.path)
        self.data = WorkspaceData(self.path)

    def add_shortcut(self, title, address, category=None, browser=""):
        return self.data.save_shortcut(
            title=title, kind="website", target=address, arguments="", description="用途",
            tags=" 示例,收藏 ", category_id=category, favorite=True, pinned=False, browser=browser,
        )

    def test_migration_preserves_custom_categories_and_note_trash(self):
        with workspace_connection(self.path) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], SCHEMA_VERSION)
        item = self.data.categories("notes")[0]
        self.assertEqual(item["name"], "迁移前用户分类")
        note = self.data.create_note()
        self.data.save_note(
            note, title="示例备忘录", body="正文内容 # Markdown", tags=" #主题,主题， 再见",
            category_id=item["id"], favorite=True, pinned=True,
        )
        self.assertEqual(self.data.notes("markdown 主题", mode="favorite")[0]["id"], note)
        self.assertEqual(self.data.note(note)["tags"], "主题，再见")
        self.data.remove_category("notes", item["id"])
        self.assertIsNone(self.data.note(note)["category_id"])
        self.data.trash_note(note)
        self.assertFalse(self.data.notes())
        self.assertEqual(self.data.notes(mode="trash")[0]["id"], note)
        self.data.trash_note(note, restore=True)
        self.assertEqual(self.data.notes()[0]["id"], note)

    def test_task_reminders_and_completion_are_persisted(self):
        now = datetime(2026, 12, 8, 12, 0)
        moment = int(now.timestamp())
        identifier = self.data.save_task(title="待办 A", due_at=moment + 600, remind_at=moment - 1)
        other = self.data.save_task(title="待办 B", due_at=moment - 60, remind_at=moment - 5)
        self.data.complete_task(other, True)
        self.assertEqual([r["id"] for r in self.data.tasks("today", now=now)], [identifier])
        reopened = WorkspaceData(self.path)
        self.assertEqual([r["id"] for r in reopened.claim_reminders(moment)], [identifier])
        self.assertEqual(self.data.claim_reminders(moment), [])
        self.data.save_task(title="改名", task_id=identifier, remind_at=moment - 1)
        self.assertEqual(self.data.claim_reminders(moment), [])
        self.data.save_task(title="另一个提醒时间", task_id=identifier, remind_at=moment + 59)
        self.assertEqual(self.data.claim_reminders(moment), [])
        self.assertEqual(self.data.claim_reminders(moment + 60)[0]["id"], identifier)
        self.assertEqual(self.data.tasks("done", now=now)[0]["id"], other)
        self.data.complete_task(other, False)
        self.assertEqual(self.data.tasks("overdue", now=now)[0]["id"], other)

    def test_shortcut_order_history_and_safe_url_validation(self):
        first = self.add_shortcut("学习", "https://example.com")
        second = self.add_shortcut("工作", "https://example.org")
        self.data.reorder_shortcuts((second, first))
        self.assertEqual([r["id"] for r in self.data.shortcuts()], [second, first])
        self.assertEqual(self.data.shortcuts(search="示例 学习")[0]["id"], first)
        self.data.mark_opened(first)
        self.assertEqual(self.data.shortcuts(mode="recent")[0]["id"], first)
        self.assertEqual(validate_target("website", "example.org"), "https://example.org")
        sample_script = r"C:\Test\script.pyw" if sys.platform == "win32" else "/tmp/script.pyw"
        with self.assertRaises(WorkspaceError):
            validate_target("file", sample_script)
        if sys.platform == "darwin":
            self.assertEqual(validate_target("application", "/Applications/Safari.app"), "/Applications/Safari.app")
            self.assertEqual(validate_target("command", "/tmp/demo.sh"), "/tmp/demo.sh")
            with self.assertRaises(WorkspaceError):
                validate_target("file", "/Applications/Safari.app")
        for bad in ("file:///C:/file", "javascript:alert(1)", "https://host:bad", "https://user@host", "https://host/a b"):
            with self.subTest(bad=bad), self.assertRaises(WorkspaceError):
                validate_target("website", bad)

    def test_verified_export_merge_restore_and_preservation(self):
        title = "备份中备忘录"
        self.data.create_note(title=title)
        self.data.save_task(title="测试待办")
        self.add_shortcut("示例", "https://example.com", self.data.categories("launcher")[0]["id"], "firefox")
        backup = self.backups / "workspace.json"
        transfer(self.path, self.backups, "export", backup)
        encoded = json.loads(backup.read_text(encoding="utf-8"))
        encoded["tables"]["notes"][0]["title"] = "校验不通过"
        invalid = self.backups / "invalid.json"
        invalid.write_text(json.dumps(encoded), encoding="utf-8")
        second = self.data.create_note(title="后来增加")
        with self.assertRaises(WorkspaceError):
            transfer(self.path, self.backups, "restore", invalid)
        self.assertIsNotNone(self.data.note(second))
        self.assertIn("新增 0", transfer(self.path, self.backups, "merge", backup))
        self.assertEqual(len(self.data.notes()), 2)
        transfer(self.path, self.backups, "restore", backup)
        self.assertEqual([row["title"] for row in self.data.notes()], [title])
        self.assertEqual(self.data.tasks()[0]["title"], "测试待办")
        self.assertEqual(self.data.shortcuts()[0]["category"], "AI 工具")
        self.assertEqual(self.data.shortcuts()[0]["browser"], "firefox")
        recovered = [json.loads(item.read_text(encoding="utf-8")) for item in self.backups.glob("操作前-*.json")]
        self.assertTrue(any(any(row["title"] == "后来增加" for row in item["tables"]["notes"]) for item in recovered))
        legacy = self.backups / "legacy.json"
        old = json.loads(backup.read_text(encoding="utf-8"))
        old["version"] = 1
        del old["tables"]["shortcuts"][0]["browser"]
        old["sha256"] = sha256(_encode(old["tables"])).hexdigest()
        legacy.write_bytes(_encode(old))
        transfer(self.path, self.backups, "restore", legacy)
        self.assertEqual(self.data.shortcuts()[0]["browser"], "")

    def test_migration_rolls_back_if_schema_conflicts(self):
        path = self.path.parent / "conflict.db"
        with workspace_connection(path) as connection:
            _apply_initial_migration(connection)
            connection.execute("CREATE TABLE tasks (example)")
        with self.assertRaises(sqlite3.OperationalError):
            initialize_workspace(path)
        with workspace_connection(path) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertIsNone(connection.execute("SELECT 1 FROM sqlite_master WHERE name='notes'").fetchone())
