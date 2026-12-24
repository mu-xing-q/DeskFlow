import sqlite3
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QTextDocument
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem,
    QMessageBox, QTextBrowser, QVBoxLayout,
)

from app.database.workspace import WorkspaceError
from app.modules.browser_targets import browser_options, open_in_browser, register_browser
from app.modules.shortcut_targets import validate_target
from app.ui.components import ComboBox, button, label


FAILED = object()
ITEM_ID = Qt.ItemDataRole.UserRole


def perform(status, operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except WorkspaceError as error:
        status.setText(str(error))
    except sqlite3.IntegrityError:
        status.setText("无法保存，名称重复或数据已变化。")
    except (OSError, sqlite3.Error):
        status.setText("无法读写本地工作区，请稍后重试并检查磁盘与权限。")
    return FAILED


def confirm(parent, title, message, action):
    dialog = QMessageBox(parent)
    dialog.setWindowTitle(title)
    dialog.setIcon(QMessageBox.Icon.Warning)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText(message)
    proceed = dialog.addButton(action, QMessageBox.ButtonRole.DestructiveRole)
    cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
    dialog.setDefaultButton(cancel)
    dialog.setEscapeButton(cancel)
    dialog.exec()
    return dialog.clickedButton() is proceed


def choice(entries, parent=None):
    control = ComboBox(parent)
    for title, value in entries:
        control.addItem(title, value)
    return control


class BrowserChoice(ComboBox):
    PICK = "pick-browser-file"

    def __init__(self, selected="", parent=None, *, config: Path | None = None):
        super().__init__(parent)
        self.config = config
        self.selected = selected
        self._reload()
        self.activated.connect(self._activated)

    def _reload(self):
        self.clear()
        for name, key in browser_options(self.config, self.selected):
            self.addItem(name, key)
        if self.config is not None and sys.platform == "win32":
            self.addItem("选择本机浏览器…", self.PICK)
        self.setCurrentIndex(max(0, self.findData(self.selected)))

    def _activated(self, index):
        key = self.itemData(index)
        if key != self.PICK:
            self.selected = key
            return
        self.setCurrentIndex(max(0, self.findData(self.selected)))
        selected, _ = QFileDialog.getOpenFileName(
            self, "选择本机浏览器程序", "", "浏览器程序 (*.exe)",
        )
        if not selected:
            return
        try:
            self.selected = register_browser(self.config, Path(selected))
        except WorkspaceError as error:
            QMessageBox.warning(self, "无法添加浏览器", str(error))
        except OSError:
            QMessageBox.warning(self, "无法添加浏览器", "无法保存本机浏览器，请检查文件和应用目录权限。")
        self._reload()


def open_website(value: str, browser: str = "", config: Path | None = None) -> None:
    target = validate_target("website", value)
    if browser:
        open_in_browser(browser, target, config)
    elif not QDesktopServices.openUrl(QUrl(target)):
        raise WorkspaceError("无法打开网址。")


def set_categories(control, rows, first):
    selected = control.currentData()
    previous = control.blockSignals(True)
    control.clear()
    control.addItem(first, None)
    for row in rows:
        control.addItem(row["name"], row["id"])
    control.setCurrentIndex(max(0, control.findData(selected)))
    control.blockSignals(previous)


def row_item(text, identifier, icon=None):
    row = QListWidgetItem(text)
    row.setData(ITEM_ID, identifier)
    if icon is not None:
        row.setIcon(icon)
    return row


class MarkdownView(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setProperty("role", "noteBody")

    def loadResource(self, _kind, _url):
        return None

    def set_theme_css(self, css: str):
        self.document().setDefaultStyleSheet(css)

    def render(self, text: str):
        self.document().setMarkdown(
            text,
            QTextDocument.MarkdownFeature.MarkdownDialectGitHub
            | QTextDocument.MarkdownFeature.MarkdownNoHTML,
        )


class Categories(QDialog):
    def __init__(self, repository, module, parent):
        super().__init__(parent)
        self.repository = repository
        self.module = module
        self.changed = False
        self.setWindowTitle("管理分类")
        self.resize(385, 300)
        body = QVBoxLayout(self)
        self.list = QListWidget(self)
        body.addWidget(self.list)
        self.status = label("", "muted", wrap=True)
        body.addWidget(self.status)
        tools = QHBoxLayout()
        for title, action in (
            ("新增", lambda: self.edit(False)), ("重命名", lambda: self.edit(True)),
            ("删除分类", self.remove), ("完成", self.accept),
        ):
            control = button(title, "secondary", self)
            control.clicked.connect(action)
            tools.addWidget(control)
        body.addLayout(tools)
        self.refresh()

    def refresh(self):
        rows = perform(self.status, self.repository.categories, self.module)
        if rows is not FAILED:
            self.list.clear()
            for row in rows:
                self.list.addItem(row_item(row["name"], row["id"]))

    def edit(self, rename):
        item = self.list.currentItem()
        if rename and item is None:
            self.status.setText("请选择分类。")
            return
        prompt = QInputDialog(self)
        prompt.setWindowTitle("重命名分类" if rename else "新增分类")
        prompt.setLabelText("分类名称")
        prompt.setOkButtonText("保存")
        prompt.setCancelButtonText("取消")
        if rename:
            prompt.setTextValue(item.text())
        if not prompt.exec():
            return
        done = perform(
            self.status, self.repository.set_category, self.module,
            prompt.textValue(), item.data(ITEM_ID) if rename else None,
        )
        if done is not FAILED:
            self.changed = True
            self.status.clear()
            self.refresh()

    def remove(self):
        item = self.list.currentItem()
        if item is None:
            self.status.setText("请选择分类。")
            return
        if confirm(self, "删除分类", f"删除「{item.text()}」后，里面的记录会转为未分类。", "删除分类"):
            if perform(self.status, self.repository.remove_category, self.module, item.data(ITEM_ID)) is not FAILED:
                self.changed = True
                self.status.clear()
                self.refresh()
