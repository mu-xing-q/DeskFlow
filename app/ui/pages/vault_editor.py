from datetime import date

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QScrollArea,
    QVBoxLayout, QWidget,
)

from app.security.vault_records import VaultError, new_record_id, normalize_tags, strong_password
from app.security.vault_store import require_password, require_pin
from app.ui.components import button, label
from app.ui.workspace_widgets import BrowserChoice


class VaultLine(QLineEdit):
    def __init__(self, value="", parent=None):
        super().__init__(value, parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setDragEnabled(False)
        self.setAcceptDrops(False)
        self.setInputMethodHints(
            Qt.InputMethodHint.ImhNoPredictiveText | Qt.InputMethodHint.ImhNoAutoUppercase
            | Qt.InputMethodHint.ImhSensitiveData
        )

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy) or event.matches(QKeySequence.StandardKey.Cut):
            event.accept()
            return
        super().keyPressEvent(event)


class VaultText(QPlainTextEdit):
    def __init__(self, value="", parent=None):
        super().__init__(value, parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)
        self.setInputMethodHints(Qt.InputMethodHint.ImhNoPredictiveText | Qt.InputMethodHint.ImhSensitiveData)

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.StandardKey.Copy) or event.matches(QKeySequence.StandardKey.Cut):
            event.accept()
            return
        super().keyPressEvent(event)


class MasterDialog(QDialog):
    FIELDS = {
        "initialize": (("new", "主密码"), ("check", "确认主密码")),
        "unlock": (("current", "主密码"),),
        "rotate": (("current", "当前主密码"), ("new", "新主密码"), ("check", "确认新主密码")),
        "restore": (("current", "备份的主密码"),),
        "pin_setup": (("current", "保险库主密码"), ("pin", "四位本机 PIN"), ("pin_check", "确认 PIN")),
        "pin_unlock": (("pin", "本机 PIN"),),
        "bio_setup": (("current", "保险库主密码"),),
    }

    def __init__(self, parent, operation):
        super().__init__(parent)
        self.operation = operation
        self.setWindowTitle({
            "initialize": "设置保险库主密码", "unlock": "解锁保险库",
            "rotate": "修改主密码", "restore": "验证加密备份",
            "pin_setup": "设置本机 PIN", "pin_unlock": "使用本机 PIN",
            "bio_setup": "开启 Touch ID 指纹解锁",
        }[operation])
        self.setMinimumWidth(380)
        body = QVBoxLayout(self)
        if operation == "initialize":
            body.addWidget(label("主密码至少 4 位（支持数字、字母或符号，最多 64 位）。请妥善记住，忘记后加密内容无法找回。", "muted", wrap=True))
        elif operation == "rotate":
            body.addWidget(label(
                "新主密码至少 4 位（最多 64 位），日常也可配合 4 位 PIN 或 Mac 指纹快速解锁。",
                "muted", wrap=True,
            ))
        elif operation == "pin_setup":
            body.addWidget(label("本机 PIN 仅在当前电脑有效，导出备份后仍需用主密码恢复。", "muted", wrap=True))
        elif operation == "bio_setup":
            body.addWidget(label("验证一次主密码即可开启 Mac Touch ID 指纹解锁（导出备份仍需用主密码）。", "muted", wrap=True))
        form = QFormLayout()
        self.inputs = {}
        self.browser = None
        for key, title in self.FIELDS[operation]:
            edit = VaultLine(parent=self)
            max_len = 4 if key.startswith("pin") else (64 if key in ("new", "check") else 256)
            edit.setMaxLength(max_len)
            edit.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(title, edit)
            self.inputs[key] = edit
        body.addLayout(form)
        self.status = label("", "error", wrap=True)
        body.addWidget(self.status)
        actions(body, self, "继续", self.check)
        next(iter(self.inputs.values())).setFocus()

    def check(self):
        values = {name: edit.text() for name, edit in self.inputs.items()}
        if not all(values.values()):
            self.status.setText("请填写所有密码。")
            return
        if "new" in values:
            if values["new"] != values["check"]:
                self.status.setText("两次输入的新主密码不一致。")
                return
            try:
                require_password(values["new"])
            except VaultError as error:
                self.status.setText(str(error))
                return
        if "pin" in values:
            if "pin_check" in values and values["pin"] != values["pin_check"]:
                self.status.setText("两次输入的 PIN 不一致。")
                return
            try:
                require_pin(values["pin"])
            except VaultError as error:
                self.status.setText(str(error))
                return
        self.accept()

    def passwords(self):
        return tuple(self.inputs[key].text() for key in ("current", "new", "pin") if key in self.inputs)

    def wipe(self):
        for edit in self.inputs.values():
            edit.setText("")


def actions(layout, dialog, action, connect):
    row = QHBoxLayout()
    row.addStretch()
    cancel = button("取消", "secondary", dialog)
    cancel.clicked.connect(dialog.reject)
    okay = button(action, "primary", dialog)
    okay.setDefault(True)
    okay.clicked.connect(connect)
    row.addWidget(cancel)
    row.addWidget(okay)
    layout.addLayout(row)


class RecordEditor(QDialog):
    copy_requested = Signal(str)

    def __init__(self, parent, kind, description, row=None, *, browser_config=None):
        super().__init__(parent)
        self.kind = kind
        self.schema = description[1]
        self.original = row or {}
        self.value = None
        self.secret_fields = {}
        self.setWindowTitle(("编辑" if row else "新建") + description[0])
        self.resize(570, 530)
        body = QVBoxLayout(self)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        interior = QWidget(scroll)
        form = QFormLayout(interior)
        self.title = self.line(self.original.get("title", ""), 200)
        self.category = self.line(self.original.get("category", ""), 100)
        self.tags = self.line("，".join(self.original.get("tags", [])), 2000)
        self.tags.setPlaceholderText("用逗号分隔")
        form.addRow("名称", self.title)
        form.addRow("分类", self.category)
        form.addRow("标签", self.tags)
        self.inputs = {}
        for field in self.schema:
            saved = self.original.get("fields", {}).get(field.key, "")
            if field.style == "bool":
                edit = QCheckBox()
                edit.setChecked(saved == "yes")
            elif field.style == "multiline":
                edit = VaultText(saved)
                edit.setMinimumHeight(100)
            else:
                edit = self.line(saved, 4096)
                if field.style == "date":
                    edit.setPlaceholderText("YYYY-MM-DD")
            self.inputs[field.key] = edit
            if field.style == "secret" or field.key in ("user", "phone"):
                options = QHBoxLayout()
                options.addWidget(edit, 1)
                if field.style == "secret":
                    edit.setEchoMode(QLineEdit.EchoMode.Password)
                    show = button("显示 12 秒", "secondary", self)
                    show.clicked.connect(lambda _checked=False, key=field.key: self.reveal(key))
                    options.addWidget(show)
                    alarm = QTimer(self, interval=12000, singleShot=True)
                    alarm.timeout.connect(lambda line=edit: line.setEchoMode(QLineEdit.EchoMode.Password))
                    self.secret_fields[field.key] = (edit, alarm)
                    if field.key == "password":
                        generate = button("生成", "secondary", self)
                        generate.clicked.connect(lambda _checked=False, line=edit: line.setText(strong_password()))
                        options.addWidget(generate)
                copy = button("复制", "secondary", self)
                copy.setAccessibleName(f"复制{field.title}")
                copy.clicked.connect(lambda _checked=False, line=edit: self.copy_requested.emit(line.text()))
                options.addWidget(copy)
                form.addRow(field.title, options)
            else:
                form.addRow(field.title, edit)
            if field.key == "url":
                self.browser = BrowserChoice(self.original.get("browser", ""), self, config=browser_config)
                form.addRow("打开浏览器", self.browser)
        flags = QHBoxLayout()
        self.favorite = QCheckBox("收藏")
        self.pinned = QCheckBox("置顶")
        self.favorite.setChecked(self.original.get("favorite", False))
        self.pinned.setChecked(self.original.get("pinned", False))
        flags.addWidget(self.favorite)
        flags.addWidget(self.pinned)
        flags.addStretch()
        form.addRow(flags)
        scroll.setWidget(interior)
        body.addWidget(scroll, 1)
        self.status = label("", "muted", wrap=True)
        body.addWidget(self.status)
        actions(body, self, "保存", self.save)
        self.title.setFocus()

    @staticmethod
    def line(text, maximum):
        edit = VaultLine(text)
        edit.setMaxLength(maximum)
        return edit

    def reveal(self, key):
        edit, alarm = self.secret_fields[key]
        edit.setEchoMode(QLineEdit.EchoMode.Normal)
        alarm.start()

    def save(self):
        title = self.title.text().strip()
        tags = normalize_tags(self.tags.text())
        if not title:
            self.status.setText("请输入记录名称。")
            return
        if len(tags) > 40 or any(len(tag) > 100 for tag in tags):
            self.status.setText("最多添加 40 个标签，每个标签最多 100 个字符。")
            return
        values = {}
        for field in self.schema:
            edit = self.inputs[field.key]
            if field.style == "bool":
                value = "yes" if edit.isChecked() else "no"
            elif field.style == "multiline":
                value = edit.toPlainText()
            else:
                value = edit.text()
            if len(value) > 65536:
                self.status.setText("正文超过 65,536 个字符。")
                return
            if field.style == "date" and value:
                try:
                    if date.fromisoformat(value).isoformat() != value:
                        raise ValueError
                except ValueError:
                    self.status.setText(f"{field.title}应使用 YYYY-MM-DD 格式。")
                    return
            values[field.key] = value
        notified = self.original.get("notified", "")
        if self.original.get("fields", {}).get("expires") != values.get("expires"):
            notified = ""
        self.value = {
            "kind": self.kind, "title": title, "fields": values,
            "category": self.category.text().strip(), "tags": tags,
            "favorite": self.favorite.isChecked(), "pinned": self.pinned.isChecked(), "notified": notified,
        }
        if self.browser is not None and self.browser.currentData():
            self.value["browser"] = self.browser.currentData()
        self.accept()

    def wipe(self):
        self.original = {}
        self.value = None
        for edit, alarm in self.secret_fields.values():
            alarm.stop()
            edit.setEchoMode(QLineEdit.EchoMode.Password)
        for edit in (self.title, self.category, self.tags, *self.inputs.values()):
            if isinstance(edit, VaultText):
                edit.setPlainText("")
            elif isinstance(edit, VaultLine):
                edit.setText("")


class TypeEditor(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("新建自定义类型")
        self.resize(430, 290)
        self.value = None
        body = QVBoxLayout(self)
        form = QFormLayout()
        self.title = VaultLine()
        self.title.setMaxLength(100)
        self.fields = VaultText()
        self.fields.setPlaceholderText("每行一个字段，如：\n客户编号\n!私密口令")
        form.addRow("类型名称", self.title)
        form.addRow("字段", self.fields)
        body.addLayout(form)
        body.addWidget(label("字段名前加 !，内容将在界面默认遮挡。", "muted", wrap=True))
        self.status = label("", "error", wrap=True)
        body.addWidget(self.status)
        actions(body, self, "保存类型", self.save)

    def save(self):
        title = self.title.text().strip()
        text = self.fields.toPlainText().splitlines()
        rows = []
        for line in text:
            name = line.strip()
            if not name:
                continue
            secret = name.startswith("!")
            name = name[1:].strip() if secret else name
            if not 1 <= len(name) <= 100 or any(row["title"] == name for row in rows):
                self.status.setText("字段名称须唯一，每个名称为 1–100 个字符。")
                return
            rows.append({"key": new_record_id(), "title": name, "style": "secret" if secret else "text"})
        if not title or not 1 <= len(rows) <= 20:
            self.status.setText("请填写类型名称及 1–20 个字段。")
            return
        self.value = {"title": title, "fields": rows}
        self.accept()

    def wipe(self):
        self.value = None
        self.title.setText("")
        self.fields.setPlainText("")
