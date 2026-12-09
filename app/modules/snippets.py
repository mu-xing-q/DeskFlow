"""常用语（已钉选）与轻量剪贴板历史本地存储（纯离线，不记录敏感密码）。"""

import json
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
from uuid import uuid4


HISTORY_LIMIT = 30
PINNED_LIMIT = 200
MAX_TEXT_CHARS = 4000
MAX_INCOMING_CHARS = 20_000


def _now() -> int:
    return int(time.time())


def _clean_item(raw: dict, *, pinned: bool) -> dict | None:
    if not isinstance(raw, dict):
        return None
    content = raw.get("content")
    if not isinstance(content, str) or not content.strip():
        return None
    content = content[:MAX_TEXT_CHARS]
    item_id = raw.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        item_id = uuid4().hex[:16]
    updated = raw.get("updated_at")
    ts = int(updated) if isinstance(updated, (int, float)) and updated > 0 else _now()
    if pinned:
        title = raw.get("title")
        if not isinstance(title, str) or not title.strip():
            title = content.strip().splitlines()[0][:28]
        category = raw.get("category")
        cat = category.strip()[:24] if isinstance(category, str) else ""
        return {
            "id": item_id[:32],
            "title": title.strip()[:60],
            "content": content,
            "category": cat,
            "pinned": True,
            "updated_at": ts,
        }
    return {
        "id": item_id[:32],
        "title": "",
        "content": content,
        "category": "",
        "pinned": False,
        "updated_at": ts,
    }


class SnippetStore:
    """原子持久化 data/snippets.json（POSIX 设 0o600 仅本人可读）。"""

    def __init__(self, path: Path):
        self.path = path
        self.pinned: list[dict] = []
        self.history: list[dict] = []
        self.load()

    def load(self) -> None:
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.pinned, self.history = [], []
            return
        except (OSError, UnicodeError, ValueError):
            logging.getLogger(__name__).warning("Snippets file could not be read")
            self.pinned, self.history = [], []
            return
        if not isinstance(doc, dict):
            self.pinned, self.history = [], []
            return
        pinned = []
        seen_ids = set()
        for raw in doc.get("pinned", []):
            item = _clean_item(raw, pinned=True)
            if item and item["id"] not in seen_ids:
                seen_ids.add(item["id"])
                pinned.append(item)
        history = []
        seen_content = set()
        for raw in doc.get("history", []):
            item = _clean_item(raw, pinned=False)
            if item and item["id"] not in seen_ids and item["content"] not in seen_content:
                seen_ids.add(item["id"])
                seen_content.add(item["content"])
                history.append(item)
        self.pinned = pinned[:PINNED_LIMIT]
        self.history = history[:HISTORY_LIMIT]

    def save(self) -> None:
        payload = {"version": 1, "pinned": self.pinned[:PINNED_LIMIT], "history": self.history[:HISTORY_LIMIT]}
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                dir=self.path.parent, mode="w", encoding="utf-8", delete=False
            ) as handle:
                temporary = Path(handle.name)
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            if os.name == "posix":
                try:
                    os.chmod(temporary, 0o600)
                except OSError:
                    pass
            temporary.replace(self.path)
        except OSError:
            logging.getLogger(__name__).warning("Snippets file could not be saved")
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def record_clip(self, text: str) -> bool:
        """记录一条普通剪贴板文本；自动去重并限制上限为最近 30 条。"""
        if not isinstance(text, str) or not text.strip() or "\0" in text:
            return False
        if len(text) > MAX_INCOMING_CHARS:
            return False
        normalized = text[:MAX_TEXT_CHARS]
        if self.history and self.history[0]["content"] == normalized:
            return False
        self.history = [item for item in self.history if item["content"] != normalized]
        self.history.insert(0, {
            "id": uuid4().hex[:16],
            "title": "",
            "content": normalized,
            "category": "",
            "pinned": False,
            "updated_at": _now(),
        })
        self.history = self.history[:HISTORY_LIMIT]
        self.save()
        return True

    def add_snippet(self, title: str, content: str, category: str = "") -> dict:
        clean_content = content[:MAX_TEXT_CHARS]
        clean_title = (title.strip() or clean_content.strip().splitlines()[0])[:60]
        item = {
            "id": uuid4().hex[:16],
            "title": clean_title,
            "content": clean_content,
            "category": category.strip()[:24],
            "pinned": True,
            "updated_at": _now(),
        }
        self.pinned.insert(0, item)
        self.pinned = self.pinned[:PINNED_LIMIT]
        self.save()
        return item

    def update_snippet(self, item_id: str, title: str, content: str, category: str = "") -> bool:
        for item in self.pinned:
            if item["id"] == item_id:
                clean_content = content[:MAX_TEXT_CHARS]
                item["title"] = (title.strip() or clean_content.strip().splitlines()[0])[:60]
                item["content"] = clean_content
                item["category"] = category.strip()[:24]
                item["updated_at"] = _now()
                self.save()
                return True
        return False

    def pin_from_history(self, item_id: str, title: str = "", category: str = "") -> dict | None:
        match = next((item for item in self.history if item["id"] == item_id), None)
        if match is None:
            return None
        created = self.add_snippet(title, match["content"], category)
        self.history = [item for item in self.history if item["id"] != item_id]
        self.save()
        return created

    def delete_item(self, item_id: str) -> bool:
        before_p, before_h = len(self.pinned), len(self.history)
        self.pinned = [item for item in self.pinned if item["id"] != item_id]
        self.history = [item for item in self.history if item["id"] != item_id]
        if len(self.pinned) != before_p or len(self.history) != before_h:
            self.save()
            return True
        return False

    def clear_history(self) -> int:
        count = len(self.history)
        if count:
            self.history.clear()
            self.save()
        return count

    def find(self, item_id: str) -> dict | None:
        for item in (*self.pinned, *self.history):
            if item["id"] == item_id:
                return item
        return None

    def query(self, search: str = "", *, mode: str = "all") -> list[dict]:
        if mode == "pinned":
            pool = list(self.pinned)
        elif mode == "history":
            pool = list(self.history)
        else:
            pool = [*self.pinned, *self.history]
        terms = search.strip().casefold().split()
        if not terms:
            return pool
        return [
            item for item in pool
            if all(term in f"{item['title']} {item['category']} {item['content']}".casefold() for term in terms)
        ]
