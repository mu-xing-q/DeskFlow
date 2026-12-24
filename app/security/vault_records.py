from dataclasses import dataclass
from datetime import date
import secrets
import string
from uuid import uuid4

from app.modules.browser_targets import valid_browser_key

class VaultError(Exception):
    """A fixed, user-facing error that never includes private data."""


@dataclass(frozen=True)
class Field:
    key: str
    title: str
    style: str = "text"


BUILTINS = {
    "account": ("账号密码", (
        Field("url", "登录网址"), Field("user", "用户名或邮箱"), Field("password", "密码", "secret"),
        Field("phone", "绑定手机号"), Field("notes", "备注", "multiline"),
    )),
    "api": ("API 密钥", (
        Field("api_key", "API Key", "secret"), Field("url", "Base URL"), Field("model", "模型名称"),
        Field("created", "创建日期", "date"), Field("expires", "到期日期", "date"),
        Field("notes", "备注", "multiline"),
    )),
    "license": ("软件授权", (
        Field("license", "激活码", "secret"), Field("user", "授权账号"),
        Field("created", "购买日期", "date"), Field("expires", "到期日期", "date"),
        Field("notes", "备注", "multiline"),
    )),
    "server": ("服务器", (
        Field("host", "IP 地址"), Field("port", "端口"), Field("user", "用户名"),
        Field("password", "密码", "secret"), Field("protocol", "连接方式"), Field("notes", "备注", "multiline"),
    )),
    "subscription": ("订阅服务", (
        Field("price", "订阅价格"), Field("currency", "币种"), Field("cycle", "订阅周期"),
        Field("expires", "到期日期", "date"), Field("renew", "自动续费", "bool"),
        Field("remind", "提醒到期", "bool"), Field("url", "网站"),
    )),
    "private": ("私密笔记", (Field("notes", "私密正文", "multiline"),)),
}


def empty_vault():
    return {"types": {}, "records": {}}


def available_types(state):
    result = dict(BUILTINS)
    for key, entry in state["types"].items():
        result[key] = (entry["title"], tuple(Field(**field) for field in entry["fields"]))
    return result


def normalize_tags(text):
    return list(dict.fromkeys(option.strip().lstrip("#").strip() for option in text.replace("，", ",").split(",") if option.strip().lstrip("#").strip()))


def new_record_id():
    return uuid4().hex


def strong_password():
    groups = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "!@#$%*-_+=?")
    symbols = "".join(groups)
    values = [secrets.choice(group) for group in groups]
    values.extend(secrets.choice(symbols) for _ in range(20))
    secrets.SystemRandom().shuffle(values)
    return "".join(values)


def _is_text(value, maximum):
    return isinstance(value, str) and len(value) <= maximum


def _is_id(value):
    return isinstance(value, str) and len(value) == 32 and all(char in string.hexdigits for char in value)


def validate_state(state):
    error = VaultError("加密保险库的数据结构无效。")
    if not isinstance(state, dict) or state.keys() != {"types", "records"}:
        raise error
    types, records = state["types"], state["records"]
    if not isinstance(types, dict) or len(types) > 100 or not isinstance(records, dict) or len(records) > 10_000:
        raise error
    for key, entry in types.items():
        if (
            not _is_id(key) or not isinstance(entry, dict) or entry.keys() != {"title", "fields"}
            or not _is_text(entry["title"], 100) or not entry["title"].strip()
            or not isinstance(entry["fields"], list) or not 1 <= len(entry["fields"]) <= 20
        ):
            raise error
        keys = set()
        for field in entry["fields"]:
            if (
                not isinstance(field, dict) or field.keys() != {"key", "title", "style"}
                or not _is_id(field["key"]) or field["key"] in keys
                or not _is_text(field["title"], 100) or not field["title"].strip()
                or field["style"] not in ("text", "secret", "multiline")
            ):
                raise error
            keys.add(field["key"])
    known = available_types(state)
    field_keys = {key: {field.key for field in value[1]} for key, value in known.items()}
    for key, row in records.items():
        if (
            not _is_id(key) or not isinstance(row, dict)
            or row.keys() - {"browser"} != {"title", "kind", "fields", "category", "tags", "favorite", "pinned", "notified"}
            or not _is_text(row["title"], 200) or not row["title"].strip()
            or not _is_text(row["kind"], 32) or row["kind"] not in known
            or not _is_text(row["category"], 100) or not isinstance(row["tags"], list)
            or len(row["tags"]) > 40 or any(not _is_text(item, 100) for item in row["tags"])
            or type(row["favorite"]) is not bool or type(row["pinned"]) is not bool
            or not _is_text(row["notified"], 10)
            or not isinstance(row["fields"], dict) or not row["fields"].keys() <= field_keys[row["kind"]]
            or any(not _is_text(value, 65_536) for value in row["fields"].values())
        ):
            raise error
        browser = row.get("browser", "")
        if not valid_browser_key(browser) or browser and "url" not in field_keys[row["kind"]]:
            raise error
    return state


def expired_unreported(state, today=None):
    today = today or date.today()
    due = []
    for identifier, entry in state["records"].items():
        fields = entry["fields"]
        if entry["kind"] != "subscription" or fields.get("remind") != "yes":
            continue
        expiration = fields.get("expires", "")
        try:
            due_day = date.fromisoformat(expiration)
        except ValueError:
            continue
        if due_day <= today and entry["notified"] != expiration:
            due.append((identifier, expiration))
    return due
