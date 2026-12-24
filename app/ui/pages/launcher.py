from pathlib import Path
import sys
from urllib.parse import urlsplit

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
    QLineEdit, QListWidget, QPlainTextEdit, QVBoxLayout, QWidget,
)

from app.database.workspace import WorkspaceError
from app.modules.shortcut_targets import KINDS, validate_target, windows_open
from app.modules.workspace_data import display_time
from app.ui.components import SegmentedBar, button, label
from app.ui.delegates import LauncherRowDelegate, META_ROLE
from app.ui.icons import icon
from app.ui.workspace_widgets import (
    BrowserChoice, Categories, FAILED, ITEM_ID, choice, confirm, open_website, perform, row_item, set_categories,
)


class ShortcutEditor(QDialog):
    def __init__(self, row, repository, parent, *, browser_config=None):
        super().__init__(parent)
        self.data = repository
        self.row = row or {}
        self.setWindowTitle("编辑快捷入口" if row else "新建快捷入口")
        self.resize(550, 410)
        body = QVBoxLayout(self)
        self.form = QFormLayout()
        self.title = QLineEdit(self.row.get("title", ""))
        self.kind = choice(tuple((title, key) for key, title in KINDS.items()))
        self.kind.setCurrentIndex(self.kind.findData(self.row.get("kind", "website")))
        self.category = choice((("未分类", None),))
        self.target = QLineEdit(self.row.get("target", ""))
        self.browser = BrowserChoice(self.row.get("browser", ""), self, config=browser_config)
        self.browse = button("选择…", "secondary", self)
        self.browse.clicked.connect(self.browse_target)
        target = QHBoxLayout()
        target.addWidget(self.target, 1)
        target.addWidget(self.browse)
        self.args = QPlainTextEdit(self.row.get("arguments", ""))
        self.args.setPlaceholderText("可选，每行一个参数")
        self.args.setMaximumHeight(72)
        self.description = QLineEdit(self.row.get("description", ""))
        self.tags = QLineEdit(self.row.get("tags", ""))
        self.tags.setPlaceholderText("用逗号分隔")
        for title, field in (
            ("名称", self.title), ("类型", self.kind), ("地址或路径", target),
            ("打开浏览器", self.browser), ("参数", self.args),
            ("分类", self.category), ("标签", self.tags), ("用途", self.description),
        ):
            self.form.addRow(title, field)
        body.addLayout(self.form)
        flags = QHBoxLayout()
        self.favorite = QCheckBox("收藏")
        self.favorite.setChecked(bool(self.row.get("favorite")))
        self.pinned = QCheckBox("置顶")
        self.pinned.setChecked(bool(self.row.get("pinned")))
        flags.addWidget(self.favorite)
        flags.addWidget(self.pinned)
        flags.addStretch()
        body.addLayout(flags)
        self.status = label("", "muted", wrap=True)
        body.addWidget(self.status)
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = button("取消", "secondary", self)
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        save = button("保存入口", "primary", self)
        save.clicked.connect(self.save)
        actions.addWidget(save)
        body.addLayout(actions)
        self.kind.currentIndexChanged.connect(self.update_kind)
        self.update_kind()
        categories = perform(self.status, self.data.categories, "launcher")
        if categories is not FAILED:
            set_categories(self.category, categories, "未分类")
            self.category.setCurrentIndex(max(0, self.category.findData(self.row.get("category_id"))))

    def update_kind(self):
        kind = self.kind.currentData()
        self.browse.setEnabled(kind != "website")
        self.args.setEnabled(kind == "command")
        self.form.setRowVisible(self.browser, kind == "website")
        self.target.setPlaceholderText("https://example.com" if kind == "website" else "本地绝对路径")

    def browse_target(self):
        kind = self.kind.currentData()
        if kind == "folder":
            selected = QFileDialog.getExistingDirectory(self, "选择文件夹")
        else:
            if sys.platform == "win32":
                start_dir = ""
                formats = {
                    "application": "可执行程序 (*.exe)", "command": "命令或脚本 (*.exe *.bat *.cmd *.ps1)",
                }
            elif sys.platform == "darwin":
                start_dir = "/Applications" if kind == "application" else ""
                formats = {
                    "application": "应用程序 (*.app);;所有文件 (*)",
                    "command": "命令或脚本 (*.sh *.zsh *.bash *.command *.py *.rb *.pl);;所有文件 (*)",
                }
            else:
                start_dir = ""
                formats = {"application": "所有文件 (*)", "command": "所有文件 (*)"}
            selected, _ = QFileDialog.getOpenFileName(
                self, "选择入口", start_dir, formats.get(kind, "所有文件 (*)"),
            )
        if selected:
            self.target.setText(selected)

    def save(self):
        kind = self.kind.currentData()
        target = perform(self.status, validate_target, kind, self.target.text())
        if target is FAILED:
            return
        title = self.title.text().strip()
        if not title:
            if kind == "website":
                title = (urlsplit(target).hostname or target).removeprefix("www.")
            else:
                p = Path(target)
                title = p.stem if p.suffix.casefold() in (".app", ".exe") else (p.name or target)
        result = perform(
            self.status, self.data.save_shortcut, title=title, kind=kind, target=target,
            arguments=self.args.toPlainText() if kind == "command" else "",
            description=self.description.text(), tags=self.tags.text(), category_id=self.category.currentData(),
            favorite=self.favorite.isChecked(), pinned=self.pinned.isChecked(), shortcut_id=self.row.get("id"),
            browser=self.browser.currentData() if kind == "website" else "",
        )
        if result is not FAILED:
            self.accept()


class ReorderList(QListWidget):
    reordered = Signal()
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event):
        if event.mimeData().hasUrls():
            local = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
            if local:
                event.acceptProposedAction()
                self.files_dropped.emit(local)
                return
        super().dropEvent(event)
        if event.isAccepted():
            self.reordered.emit()


class LauncherPage(QWidget):
    changed = Signal()

    def __init__(self, repository, parent=None, *, browser_config=None):
        super().__init__(parent)
        self.browser_config = browser_config
        self.data = repository
        self.rows = {}
        self.icons = {}
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.mode = choice((("全部", "all"), ("收藏", "favorite"), ("最近访问", "recent")), self)
        self.mode.hide()
        self.mode_bar = SegmentedBar(("全部", "收藏", "最近访问"), self)
        self.mode_bar.changed.connect(self.mode.setCurrentIndex)
        top.addWidget(self.mode_bar)
        self.category = choice((("全部分组", None),), self)
        self.category.setMinimumWidth(112)
        top.addWidget(self.category)
        manage = button("管理分组", "ghost", self)
        manage.clicked.connect(self.manage)
        top.addWidget(manage)
        top.addStretch()
        self.status = label("", "muted", wrap=True)
        top.addWidget(self.status)
        add = button("＋ 新建入口", "primary", self)
        add.clicked.connect(lambda: self.edit(None))
        top.addWidget(add)
        body.addLayout(top)

        self.search = QLineEdit(placeholderText="搜索名称、标签、网址或路径…")
        self.search.setClearButtonEnabled(True)
        body.addWidget(self.search)

        self.list = ReorderList(self)
        self.list.setProperty("role", "cardList")
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setMinimumHeight(285)
        self.list.setSpacing(1)
        self.delegate = LauncherRowDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.reordered.connect(lambda: QTimer.singleShot(0, self.reorder))
        self.list.files_dropped.connect(self._import_dropped)
        self.list.itemDoubleClicked.connect(lambda *_: self.open_entry(self.selected()))
        self.list.currentItemChanged.connect(self.update_actions)
        body.addWidget(self.list, 1)

        footer = QHBoxLayout()
        self.open_button = button("打开", "primary", self)
        self.open_button.clicked.connect(lambda: self.open_entry(self.selected()))
        footer.addWidget(self.open_button)
        self.edit_button = button("编辑", "secondary", self)
        self.edit_button.clicked.connect(lambda: self.edit(self.selected()))
        footer.addWidget(self.edit_button)
        self.delete_button = button("删除", "danger", self)
        self.delete_button.clicked.connect(self.remove)
        footer.addWidget(self.delete_button)
        footer.addStretch()
        body.addLayout(footer)
        self.hint = label("", "muted", wrap=True)
        body.addWidget(self.hint)
        self.debounce = QTimer(self, interval=200, singleShot=True)
        self.debounce.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda: self.debounce.start())
        self.mode.currentIndexChanged.connect(self._on_mode_changed)
        self.category.currentIndexChanged.connect(self.refresh)
        self.update_actions()

    def _on_mode_changed(self, index: int):
        self.mode_bar.set_index(index)
        self.refresh()

    def set_theme(self, theme):
        self.delegate.theme = theme
        mapping = {"website": "launcher", "application": "monitor", "file": "notes", "folder": "launcher", "command": "processes"}
        self.icons = {key: icon(symbol, theme.accent, 19) for key, symbol in mapping.items()}
        for index in range(self.list.count()):
            item = self.list.item(index)
            item.setIcon(self.icons[self.rows[item.data(ITEM_ID)]["kind"]])
        self.list.viewport().update()

    def refresh(self):
        cats = perform(self.status, self.data.categories, "launcher")
        if cats is FAILED:
            return
        set_categories(self.category, cats, "全部分组")
        rows = perform(
            self.status, self.data.shortcuts, self.search.text(),
            category=self.category.currentData(), mode=self.mode.currentData(),
        )
        if rows is FAILED:
            return
        current = self.selected()
        self.rows = {row["id"]: row for row in rows}
        with QSignalBlocker(self.list):
            self.list.clear()
            for row in rows:
                facts = [KINDS[row["kind"]], row["category"], row["tags"]]
                if row["last_used_at"] and self.mode.currentData() == "recent":
                    facts.append(display_time(row["last_used_at"]))
                flags = ("置顶 · " if row["pinned"] else "") + ("收藏 · " if row["favorite"] else "")
                text = f"{flags}{row['title']}\n" + "  ·  ".join(filter(None, facts))
                item = row_item(text, row["id"], self.icons.get(row["kind"]))
                item.setData(META_ROLE, {
                    "title": row["title"],
                    "kind": row["kind"],
                    "kind_label": KINDS[row["kind"]],
                    "category": row["category"] or "",
                    "tags": row["tags"] or "",
                    "target": row["target"] or "",
                    "favorite": bool(row["favorite"]),
                    "pinned": bool(row["pinned"]),
                })
                item.setToolTip("\n".join(filter(None, (row["target"], row["description"]))))
                self.list.addItem(item)
                if current and current["id"] == row["id"]:
                    self.list.setCurrentItem(item)
        sortable = not self.search.text().strip() and self.category.currentData() is None and self.mode.currentData() == "all"
        self.list.setDragDropMode(
            QAbstractItemView.DragDropMode.InternalMove if sortable else QAbstractItemView.DragDropMode.NoDragDrop
        )
        self.list.setDragDropOverwriteMode(False)
        self.hint.setText(
            "小技巧：可直接把 App、文件或文件夹拖进这里快速添加  ·  双击打开  ·  拖动排序"
            if sortable else "小技巧：可直接把 App、文件或文件夹拖进这里快速添加  ·  双击打开"
        )
        self.status.setText(f"{len(rows)} 个入口" if rows else "还没有入口，点右上角新建或直接拖入文件")
        self.update_actions()

    def selected(self):
        item = self.list.currentItem()
        return self.rows.get(item.data(ITEM_ID)) if item is not None else None

    def update_actions(self, *_):
        for control in (self.open_button, self.edit_button, self.delete_button):
            control.setEnabled(self.selected() is not None)

    def edit(self, row):
        editor = ShortcutEditor(row, self.data, self, browser_config=self.browser_config)
        if editor.exec():
            self.refresh()
            self.changed.emit()

    def remove(self):
        row = self.selected()
        if row and confirm(self, "删除快捷入口", f"删除「{row['title']}」入口？", "删除"):
            if perform(self.status, self.data.delete_shortcut, row["id"]) is not FAILED:
                self.refresh()
                self.changed.emit()

    def manage(self):
        dialog = Categories(self.data, "launcher", self)
        dialog.exec()
        if dialog.changed:
            self.refresh()
            self.changed.emit()

    def _import_dropped(self, file_paths: list[str]):
        added = 0
        for raw in file_paths:
            path = Path(raw)
            suffix = path.suffix.casefold()
            if (sys.platform == "darwin" and suffix == ".app" and path.is_dir()) or (
                sys.platform == "win32" and suffix == ".exe" and path.is_file()
            ):
                kind = "application"
                title = path.stem
            elif path.is_dir():
                kind = "folder"
                title = path.name or str(path)
            else:
                kind = "file"
                title = path.name
            try:
                validated = validate_target(kind, str(path))
            except WorkspaceError:
                continue
            done = perform(
                self.status, self.data.save_shortcut,
                title=title, kind=kind, target=validated, arguments="",
                description="", tags="", category_id=None, favorite=False, pinned=False,
            )
            if done is not FAILED:
                added += 1
        if added:
            self.refresh()
            self.status.setText(f"已拖入添加 {added} 个快捷入口")
            self.changed.emit()
        else:
            self.status.setText("未添加有效入口（脚本文件请通过「新建入口」确认后添加）。")

    def reorder(self):
        identifiers = [self.list.item(index).data(ITEM_ID) for index in range(self.list.count())]
        if perform(self.status, self.data.reorder_shortcuts, identifiers) is not FAILED:
            self.refresh()
            self.changed.emit()

    def open_entry(self, row):
        if row is None:
            return True
        if row["kind"] == "website":
            if perform(self.status, open_website, row["target"], row.get("browser", ""), self.browser_config) is FAILED:
                return False
        else:
            target = perform(self.status, validate_target, row["kind"], row["target"])
            if target is FAILED:
                return False
            if row["kind"] == "command" and not confirm(
                self, "确认执行命令或脚本",
                f"{row['title']}\n{target}\n{row['arguments']}", "执行",
            ):
                return True
            if perform(self.status, windows_open, row["kind"], target, row["arguments"]) is FAILED:
                return False
        if perform(self.status, self.data.mark_opened, row["id"]) is not FAILED:
            if self.isVisible():
                self.refresh()
            self.changed.emit()
            return True
        return False
