import logging
import sqlite3
import sys

from PySide6.QtCore import QEvent, QObject, QPoint, QRunnable, QSize, QThreadPool, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPlainTextEdit, QVBoxLayout,
)

from app.modules.cross_search import KINDS, Match, process_matches, ranked, running_processes, title_score, workspace_matches
from app.ui.components import button, label
from app.ui.delegates import META_ROLE, SearchRowDelegate
from app.ui.icons import icon
from app.ui.theme import LIGHT
from app.ui.window import activate_macos_app
from app.ui.workspace_widgets import choice


DEFAULT_ACTIONS = (
    Match("quick_note", "快速记一笔", "note", 0),
    Match("quick_task", "快速添加待办", "task", 0),
)


def center_panel(widget):
    screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
    if screen is None:
        return
    area = screen.availableGeometry()
    widget.move(QPoint(area.center().x() - widget.width() // 2, area.top() + area.height() // 6))


class ResultSignal(QObject):
    ready = Signal(str, int, object, bool)


class QueryJob(QRunnable):
    def __init__(self, kind, revision, operation, *args):
        super().__init__()
        self.output = ResultSignal()
        self.kind, self.revision = kind, revision
        self.operation, self.args = operation, args

    def run(self):
        try:
            result = self.operation(*self.args)
        except (OSError, sqlite3.Error, RuntimeError) as error:
            logging.getLogger(__name__).warning("Local search failed (%s)", type(error).__name__)
            self.output.ready.emit(self.kind, self.revision, (), False)
        else:
            self.output.ready.emit(self.kind, self.revision, result, True)


class SearchDialog(QDialog):
    submitted = Signal(object)
    cleared = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("DeskFlow · 全局搜索")
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.resize(620, 420)
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 16, 16, 13)
        body.setSpacing(10)

        bar = QFrame(self, objectName="SearchBar")
        bar_row = QHBoxLayout(bar)
        bar_row.setContentsMargins(13, 4, 10, 4)
        bar_row.setSpacing(8)
        self.search_icon = QLabel(bar)
        self.search_icon.setFixedSize(20, 20)
        self.search_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar_row.addWidget(self.search_icon)
        self.query = QLineEdit(placeholderText="搜索备忘录、待办、快捷入口、进程…")
        self.query.setProperty("role", "searchInput")
        self.query.setClearButtonEnabled(True)
        self.query.setMaxLength(160)
        self.query.installEventFilter(self)
        bar_row.addWidget(self.query, 1)
        body.addWidget(bar)

        self.results = QListWidget(self)
        self.results.setProperty("role", "searchList")
        self.results.setAccessibleName("搜索结果")
        self.results.setMouseTracking(True)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.delegate = SearchRowDelegate(self.results)
        self.results.setItemDelegate(self.delegate)
        self.results.installEventFilter(self)
        self.results.itemDoubleClicked.connect(self._submit)
        body.addWidget(self.results, 1)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.status = label("↑ ↓ 选择  ·  Enter 打开  ·  Esc 关闭", "muted")
        footer.addWidget(self.status)
        footer.addStretch()
        for key_cap in ("↑↓", "Enter", "Esc"):
            footer.addWidget(label(key_cap, "kbd", parent=self))
        body.addLayout(footer)
        self.set_theme(LIGHT)

    def set_theme(self, theme):
        self.delegate.theme = theme
        self.search_icon.setPixmap(icon("search", theme.accent, 18).pixmap(QSize(18, 18), self.search_icon.devicePixelRatioF()))
        self.results.viewport().update()

    def display(self, rows, message=""):
        current = self.results.currentItem()
        selected = current.data(Qt.ItemDataRole.UserRole) if current else None
        selected_row = 0
        self.results.clear()
        for index, result in enumerate(rows):
            secondary = f" · {result.detail}" if result.detail else ""
            badge = f"{KINDS[result.kind]}{secondary}"
            item = QListWidgetItem(f"{result.title}\n{badge}")
            item.setData(Qt.ItemDataRole.UserRole, result)
            item.setData(META_ROLE, {
                "kind": result.kind,
                "title": result.title,
                "badge": badge,
            })
            self.results.addItem(item)
            if selected is not None and (result.kind, result.target) == (selected.kind, selected.target):
                selected_row = index
        if rows:
            self.results.setCurrentRow(selected_row)
        self.status.setText(message or "↑ ↓ 选择  ·  Enter 打开  ·  Esc 关闭")

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                current = self.results.currentRow()
                offset = 1 if key == Qt.Key.Key_Down else -1
                if self.results.count():
                    self.results.setCurrentRow((current + offset) % self.results.count())
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._submit(self.results.currentItem())
                return True
            if key == Qt.Key.Key_Escape:
                self.hide()
                return True
        return super().eventFilter(watched, event)

    def _submit(self, item):
        if item is not None:
            self.submitted.emit(item.data(Qt.ItemDataRole.UserRole))

    def hideEvent(self, event):
        super().hideEvent(event)
        self.results.clear()
        self.query.clear()
        self.cleared.emit()


class DesktopSearch(QObject):
    def __init__(self, workspace, vault, parent=None):
        super().__init__(parent)
        self.workspace = workspace
        self.vault = vault
        self.dialog = SearchDialog()
        self.dialog.query.textChanged.connect(self.changed)
        self.dialog.cleared.connect(self.reset)
        self.vault.state_changed.connect(self.vault_changed)
        self.timer = QTimer(self, singleShot=True, interval=160)
        self.timer.timeout.connect(self.search)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.revision = 0
        self.open_revision = 0
        self.query_job = None
        self.process_job = None
        self.results = ()
        self.processes = ()
        self.loading_results = False

    def set_theme(self, theme):
        self.dialog.set_theme(theme)

    def show(self):
        self.open_revision += 1
        self.processes = ()
        center_panel(self.dialog)
        self.dialog.display(DEFAULT_ACTIONS)
        activate_macos_app()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()
        self.dialog.query.setFocus()
        self._load_processes()

    def _load_processes(self):
        if self.process_job is None:
            self.process_job = QueryJob("process", self.open_revision, running_processes)
            self.process_job.output.ready.connect(self.receive)
            self.pool.start(self.process_job)

    def reset(self):
        self.revision += 1
        self.open_revision += 1
        self.results = self.processes = ()
        self.loading_results = False
        self.timer.stop()

    def changed(self):
        self.revision += 1
        self.results = ()
        self.loading_results = bool(self.dialog.query.text().strip())
        if self.dialog.isVisible():
            self.timer.start()
            self.refresh()

    @Slot()
    def search(self):
        query = self.dialog.query.text().strip()
        if not query or self.query_job is not None or not self.dialog.isVisible():
            return
        self.query_job = QueryJob("workspace", self.revision, workspace_matches, self.workspace, query)
        self.query_job.output.ready.connect(self.receive)
        self.pool.start(self.query_job)

    @Slot(str, int, object, bool)
    def receive(self, kind, revision, results, okay):
        if kind == "process":
            self.process_job = None
            if revision != self.open_revision:
                if self.dialog.isVisible():
                    self._load_processes()
                return
            self.processes = results
        else:
            self.query_job = None
            if revision != self.revision:
                if not self.timer.isActive():
                    self.search()
                return
            self.loading_results = False
            self.results = results
        if self.dialog.isVisible():
            self.refresh(error=not okay)

    @Slot()
    def vault_changed(self):
        if self.vault.state is None and self.dialog.isVisible():
            self.dialog.query.clear()
        self.refresh()

    def refresh(self, *, error=False):
        if not self.dialog.isVisible():
            return
        query = self.dialog.query.text().strip()
        if not query:
            self.dialog.display(DEFAULT_ACTIONS)
            return
        secret_titles = self.vault.search_titles()
        vault = []
        for identifier, title in secret_titles:
            score = title_score(query, title)
            if score:
                vault.append(Match("vault", title, identifier, score - 5))
        rows = ranked([*self.results, *process_matches(self.processes, query), *vault])
        message = "部分本地来源暂时不可用。" if error else ""
        if not rows and not message:
            message = "正在搜索…" if self.loading_results or self.process_job else "没有找到匹配结果。"
        self.dialog.display(rows, message)

    def close(self):
        self.dialog.hide()
        self.pool.waitForDone()
        self.dialog.deleteLater()


class CaptureDialog(QDialog):
    def __init__(self, default_kind):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("DeskFlow · 快速记录")
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.resize(390, 245)
        layout = QVBoxLayout(self)
        self.kind = choice((("备忘录", "note"), ("今日待办", "task")), self)
        self.kind.setCurrentIndex(self.kind.findData(default_kind))
        layout.addWidget(self.kind)
        self.input = QPlainTextEdit(placeholderText="输入要记录的内容")
        layout.addWidget(self.input, 1)
        self.status = label("", "muted", wrap=True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        row.addStretch()
        cancel = button("取消", "secondary", self)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self.save = button("保存", "primary", self)
        row.addWidget(self.save)
        layout.addLayout(row)
        self.input.setFocus()
        center_panel(self)
