from PySide6.QtCore import QDateTime, QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDateTimeEdit, QDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
    QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from app.modules.workspace_data import day_bounds, display_time
from app.ui.components import SegmentedBar, button, label
from app.ui.delegates import META_ROLE, TaskRowDelegate
from app.ui.workspace_widgets import FAILED, ITEM_ID, choice, confirm, perform


PRIORITIES = (("低", 0), ("普通", 1), ("高", 2))
FILTERS = (("未完成", "all"), ("今日", "today"), ("未来七天", "soon"), ("已逾期", "overdue"), ("已完成", "done"))


class TaskEditor(QDialog):
    def __init__(self, row, repository, parent):
        super().__init__(parent)
        self.data = repository
        self.row = row or {}
        self.setWindowTitle("编辑待办" if row else "新建待办")
        self.resize(460, 270)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        form = QFormLayout()
        form.setSpacing(12)
        self.title_input = QLineEdit(self.row.get("title", ""))
        self.title_input.setPlaceholderText("输入待办事项标题")
        form.addRow("待办", self.title_input)
        self.priority = choice(PRIORITIES)
        self.priority.setCurrentIndex(self.row.get("priority", 1))
        form.addRow("优先级", self.priority)
        self.due = self.datetime_row(form, "截止时间", self.row.get("due_at"))
        self.reminder = self.datetime_row(form, "提醒时间", self.row.get("remind_at"))
        layout.addLayout(form)
        self.status = label("", "muted", wrap=True)
        layout.addWidget(self.status)
        layout.addStretch()
        actions = QHBoxLayout()
        actions.addStretch()
        cancel = button("取消", "secondary", self)
        cancel.clicked.connect(self.reject)
        save = button("保存待办", "primary", self)
        save.clicked.connect(self.save)
        actions.addWidget(cancel)
        actions.addWidget(save)
        layout.addLayout(actions)
        self.title_input.setFocus()

    @staticmethod
    def datetime_row(form, name, value):
        enabled = QCheckBox("启用")
        date = QDateTimeEdit(QDateTime.fromSecsSinceEpoch(value) if value is not None else QDateTime.currentDateTime())
        date.setMinimumDateTime(QDateTime.fromSecsSinceEpoch(0))
        date.setDisplayFormat("yyyy-MM-dd HH:mm")
        date.setCalendarPopup(True)
        date.setAccessibleName(name)
        enabled.setChecked(value is not None)
        date.setEnabled(enabled.isChecked())
        enabled.toggled.connect(date.setEnabled)
        row = QHBoxLayout()
        row.addWidget(enabled)
        row.addWidget(date, 1)
        form.addRow(name, row)
        return enabled, date

    @staticmethod
    def date_value(pair):
        enabled, date = pair
        return date.dateTime().toSecsSinceEpoch() if enabled.isChecked() else None

    def save(self):
        saved = perform(
            self.status, self.data.save_task, title=self.title_input.text(), priority=self.priority.currentData(),
            due_at=self.date_value(self.due), remind_at=self.date_value(self.reminder), task_id=self.row.get("id"),
        )
        if saved is not FAILED:
            self.accept()


class TasksPage(QWidget):
    changed = Signal()

    def __init__(self, repository, parent=None):
        super().__init__(parent)
        self.data = repository
        self.rows = {}
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)

        # 顶部悬浮感大圆角快速录入栏
        quick_bar = QFrame(self, objectName="QuickAddBar")
        top = QHBoxLayout(quick_bar)
        top.setContentsMargins(14, 7, 8, 7)
        top.setSpacing(8)
        plus = label("＋", "date", parent=quick_bar)
        plus.setFixedWidth(18)
        plus.setAlignment(Qt.AlignmentFlag.AlignCenter)
        top.addWidget(plus)
        self.quick = QLineEdit(placeholderText="添加一条新待办，按 Enter 立即保存…")
        self.quick.setProperty("role", "borderless")
        self.quick.returnPressed.connect(self.quick_add)
        top.addWidget(self.quick, 1)

        # 快捷日期小胶囊（不用每次设日期都弹窗翻日历）
        self.quick_today = QCheckBox("今天", quick_bar)
        self.quick_today.setProperty("role", "chip")
        self.quick_today.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_tomorrow = QCheckBox("明天", quick_bar)
        self.quick_tomorrow.setProperty("role", "chip")
        self.quick_tomorrow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quick_today.toggled.connect(lambda on: self.quick_tomorrow.setChecked(False) if on else None)
        self.quick_tomorrow.toggled.connect(lambda on: self.quick_today.setChecked(False) if on else None)
        top.addWidget(self.quick_today)
        top.addWidget(self.quick_tomorrow)

        detail = button("更多时间", "ghost", quick_bar)
        detail.clicked.connect(lambda: self.edit(None))
        top.addWidget(detail)
        add = button("添加", "primary", quick_bar)
        add.clicked.connect(self.quick_add)
        top.addWidget(add)
        body.addWidget(quick_bar)

        # 分段胶囊筛选条（与隐藏的 self.mode 双向同步，保证 API 与测试兼容）
        line = QHBoxLayout()
        self.mode = choice(FILTERS, self)
        self.mode.hide()
        self.mode_bar = SegmentedBar(tuple(title for title, _ in FILTERS), self)
        self.mode_bar.changed.connect(self.mode.setCurrentIndex)
        self.mode.currentIndexChanged.connect(self._on_mode_changed)
        line.addWidget(self.mode_bar)
        line.addStretch()
        self.status = label("", "muted", wrap=True)
        line.addWidget(self.status)
        body.addLayout(line)

        # Things 3 风格单列清单（保留 QTreeWidget 以兼容既有契约）
        self.list = QTreeWidget(self)
        self.list.setProperty("role", "modernList")
        self.list.setColumnCount(1)
        self.list.setHeaderHidden(True)
        self.list.setRootIsDecorated(False)
        self.list.setIndentation(0)
        self.list.setAlternatingRowColors(False)
        self.list.setMouseTracking(True)
        self.list.setVerticalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.list.setMinimumHeight(280)
        self.delegate = TaskRowDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.viewport().installEventFilter(self)
        self.list.itemDoubleClicked.connect(lambda *_: self.edit(self.selected()))
        body.addWidget(self.list, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.complete_button = button("标记完成", "primary", self)
        self.complete_button.clicked.connect(self.toggle_done)
        actions.addWidget(self.complete_button)
        self.edit_button = button("编辑", "secondary", self)
        self.edit_button.clicked.connect(lambda: self.edit(self.selected()))
        actions.addWidget(self.edit_button)
        self.delete_button = button("删除", "danger", self)
        self.delete_button.clicked.connect(self.remove)
        actions.addWidget(self.delete_button)
        actions.addStretch()
        actions.addWidget(label("点击左侧圆圈直接完成  ·  双击编辑详情", "muted"))
        body.addLayout(actions)

        self.list.currentItemChanged.connect(self.update_actions)
        self.update_actions()

    def set_theme(self, theme):
        self.delegate.theme = theme
        self.list.viewport().update()

    def _on_mode_changed(self, index: int):
        self.mode_bar.set_index(index)
        self.refresh()

    def eventFilter(self, watched, event):
        if watched is self.list.viewport():
            if event.type() == QEvent.Type.MouseMove:
                pos = event.position().toPoint()
                index = self.list.indexAt(pos)
                over_check = index.isValid() and TaskRowDelegate.check_hit_rect(self.list.visualRect(index)).contains(pos)
                self.list.viewport().setCursor(
                    Qt.CursorShape.PointingHandCursor if over_check else Qt.CursorShape.ArrowCursor
                )
            elif event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                pos = event.position().toPoint()
                index = self.list.indexAt(pos)
                if index.isValid() and TaskRowDelegate.check_hit_rect(self.list.visualRect(index)).contains(pos):
                    item = self.list.itemFromIndex(index)
                    if item is not None:
                        self.list.setCurrentItem(item)
                        self.toggle_done()
                        return True
        return super().eventFilter(watched, event)

    def refresh(self):
        current = self.selected()
        rows = perform(self.status, self.data.tasks, self.mode.currentData())
        if rows is FAILED:
            return
        if rows == list(self.rows.values()):
            if not self.status.text():
                self.status.setText(f"{len(rows)} 项待办" if rows else "当前没有待办")
            return
        self.rows = {row["id"]: row for row in rows}
        self.list.clear()
        for row in rows:
            item = QTreeWidgetItem((row["title"],))
            item.setData(0, ITEM_ID, row["id"])
            item.setData(0, META_ROLE, dict(row))
            tip_parts = [row["title"], f"优先级：{PRIORITIES[row['priority']][0]}"]
            if row["due_at"]:
                tip_parts.append(f"截止：{display_time(row['due_at'])}")
            if row["remind_at"]:
                tip_parts.append(f"提醒：{display_time(row['remind_at'])}")
            item.setToolTip(0, "\n".join(tip_parts))
            self.list.addTopLevelItem(item)
            if current and current["id"] == row["id"]:
                self.list.setCurrentItem(item)
        self.status.setText(f"{len(rows)} 项待办" if rows else "当前没有待办")
        self.update_actions()

    def selected(self):
        item = self.list.currentItem()
        return self.rows.get(item.data(0, ITEM_ID)) if item is not None else None

    def update_actions(self, *_):
        row = self.selected()
        self.complete_button.setText("恢复未完成" if row and row["completed_at"] is not None else "标记完成")
        for control in (self.complete_button, self.edit_button, self.delete_button):
            control.setEnabled(row is not None)

    def quick_add(self):
        _start, tomorrow, _following = day_bounds()
        in_today = self.mode.currentData() == "today"
        if self.quick_tomorrow.isChecked():
            due = tomorrow + 86400 - 60
        elif in_today or self.quick_today.isChecked():
            due = tomorrow - 60
        else:
            due = None
        result = perform(self.status, self.data.save_task, title=self.quick.text(), due_at=due)
        if result is not FAILED:
            self.quick.clear()
            self.quick_today.setChecked(False)
            self.quick_tomorrow.setChecked(False)
            self.mode.setCurrentIndex(1 if in_today else 0)
            self.refresh()
            self.changed.emit()

    def edit(self, row):
        dialog = TaskEditor(row, self.data, self)
        if dialog.exec():
            if row is None:
                self.mode.setCurrentIndex(0)
            self.refresh()
            self.changed.emit()

    def toggle_done(self):
        row = self.selected()
        if row and perform(self.status, self.data.complete_task, row["id"], row["completed_at"] is None) is not FAILED:
            self.refresh()
            self.changed.emit()

    def remove(self):
        row = self.selected()
        if row and confirm(self, "删除待办", f"删除「{row['title']}」？", "删除"):
            if perform(self.status, self.data.delete_task, row["id"]) is not FAILED:
                self.refresh()
                self.changed.emit()

    def open_task(self, row):
        mode = "done" if row["completed_at"] is not None else "all"
        self.mode.setCurrentIndex(self.mode.findData(mode))
        self.refresh()
        self.select_task(row["id"])

    def open_today(self, identifier=None):
        self.mode.setCurrentIndex(1)
        self.refresh()
        if identifier is not None:
            self.select_task(identifier)

    def select_task(self, identifier):
        for index in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(index)
            if item.data(0, ITEM_ID) == identifier:
                self.list.setCurrentItem(item)
                self.list.scrollToItem(item)
                break
