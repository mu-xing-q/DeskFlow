from dataclasses import dataclass
import sys

from app.modules.windows_processes import sample_process_table


@dataclass(frozen=True)
class Match:
    kind: str
    title: str
    target: int | str
    weight: int
    detail: str = ""


KINDS = {
    "note": "备忘录", "task": "待办", "shortcut": "快捷入口",
    "process": "运行进程", "vault": "保险库", "quick_note": "操作", "quick_task": "操作",
}


def title_score(query: str, title: str, extra: str = "") -> int:
    query = query.strip().casefold()
    name = title.casefold()
    if name == query:
        return 120
    if name.startswith(query):
        return 100
    if query in name:
        return 80
    words = query.split()
    if all(word in name for word in words):
        return 65
    combined = f"{name} {extra.casefold()}"
    return 45 if all(word in combined for word in words) else 0


def ranked(matches, limit=16):
    return sorted(matches, key=lambda item: (-item.weight, item.title.casefold(), item.kind))[:limit]


def workspace_matches(workspace, query):
    results = []
    for row in workspace.notes(query):
        score = title_score(query, row["title"], f"{row['tags']} {row['category'] or ''}")
        results.append(Match("note", row["title"], row["id"], score or 30))
    for mode in ("all", "done"):
        for row in workspace.tasks(mode):
            score = title_score(query, row["title"])
            if score:
                results.append(Match("task", row["title"], row["id"], score, "已完成" if mode == "done" else "待完成"))
    for row in workspace.shortcuts(query):
        score = title_score(query, row["title"], f"{row['target']} {row['tags']}")
        results.append(Match("shortcut", row["title"], row["id"], score or 30))
    return ranked(results, 24)


def running_processes():
    min_pid = 4 if sys.platform == "win32" else 1
    return tuple((row.pid, row.name) for row in sample_process_table({}) if row.pid > min_pid and row.name)


def process_matches(rows, query):
    matches = []
    for pid, name in rows:
        score = 120 if query == str(pid) else title_score(query, name, str(pid))
        if score:
            matches.append(Match("process", name, pid, score - 5, f"PID {pid}"))
    return ranked(matches, 8)
