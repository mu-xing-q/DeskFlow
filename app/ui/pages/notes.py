from pathlib import Path
import re
import sys

from PySide6.QtCore import QPoint, QRect, QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QTextBlockFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QHBoxLayout, QLineEdit, QListWidget, QPlainTextEdit,
    QSplitter, QStackedWidget, QVBoxLayout, QWidget,
)

from app.modules.workspace_data import display_time
from app.ui.components import SegmentedBar, button, card, divider, label
from app.ui.delegates import META_ROLE, NoteCardDelegate
from app.ui.sticky_notes import (
    DEFAULT_COLOR, STICKY_PALETTES, StickyNoteWindow, StickyStore, layout_bookmarks,
)
from app.ui.theme import LIGHT, markdown_css
from app.ui.workspace_widgets import (
    Categories, FAILED, ITEM_ID, MarkdownView, choice, confirm, perform, row_item, set_categories,
)

_MD_STRIP = re.compile(r"[#>*`~_\[\]]+")


def _clean_excerpt(raw: str) -> str:
    if not raw:
        return ""
    lines = [line.strip().lstrip("-•0123456789. ") for line in raw.splitlines() if line.strip()]
    joined = " ".join(lines)
    return _MD_STRIP.sub("", joined).strip()[:80]


class NotesPage(QWidget):
    changed = Signal()
    todos_requested = Signal()
    sticky_open_main = Signal(int)

    def __init__(self, repository, parent=None):
        super().__init__(parent)
        self.data = repository
        self.theme = LIGHT
        self.note_id = None
        self.dirty = False
        self.loading = False
        self.trashed = False
        self.view_mode = 0
        self.floaters: dict[int, StickyNoteWindow] = {}
        self._sticky_store: StickyStore | None = None
        self._suppress_auto_open = False
        app = QApplication.instance()
        app.screenAdded.connect(self._watch_sticky_screen)
        app.screenRemoved.connect(self._reflow_stickies)
        for screen in app.screens():
            self._watch_sticky_screen(screen)

        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)

        # 顶部精简单行工具栏：分段胶囊 + 分类筛选 + 轻量辅助操作 + 主按钮
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.mode = choice((("全部", "all"), ("收藏", "favorite"), ("回收站", "trash")), self)
        self.mode.hide()
        self.mode_bar = SegmentedBar(("全部", "收藏", "回收站"), self)
        self.mode_bar.changed.connect(self.mode.setCurrentIndex)
        toolbar.addWidget(self.mode_bar)

        self.filter_category = choice((("全部分类", None),), self)
        self.filter_category.setMinimumWidth(112)
        toolbar.addWidget(self.filter_category)

        categories = button("管理分类", "ghost", self)
        categories.clicked.connect(self.manage_categories)
        toolbar.addWidget(categories)

        todos = button("前往待办 →", "ghost", self)
        todos.clicked.connect(self.todos_requested.emit)
        toolbar.addWidget(todos)

        toolbar.addStretch()
        self.status = label("", "muted")
        toolbar.addWidget(self.status)

        add = button("＋ 新建笔记", "primary", self)
        add.clicked.connect(self.create_note)
        toolbar.addWidget(add)
        body.addLayout(toolbar)

        # 双栏：左侧带内置搜索的卡片列表 + 右侧无边框纸张流编辑区
        split = QSplitter(Qt.Orientation.Horizontal, self)
        split.setChildrenCollapsible(False)

        list_card, list_layout = card(split, margin=10, spacing=8)
        list_card.setMinimumWidth(220)
        self.search = QLineEdit(placeholderText="搜索标题、正文或标签…")
        self.search.setClearButtonEnabled(True)
        list_layout.addWidget(self.search)

        self.list = QListWidget(list_card)
        self.list.setAccessibleName("备忘录列表")
        self.list.setMouseTracking(True)
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setStyleSheet("QListWidget { border: 0; padding: 0; background: transparent; }")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.delegate = NoteCardDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        list_layout.addWidget(self.list, 1)
        split.addWidget(list_card)

        self.editor, fields = card(split, margin=0, spacing=0)
        fields.setContentsMargins(28, 22, 28, 16)
        fields.setSpacing(10)

        self.title = QLineEdit(placeholderText="无标题备忘录")
        self.title.setProperty("role", "noteTitle")
        fields.addWidget(self.title)

        properties = QHBoxLayout()
        properties.setSpacing(8)
        self.category = choice((("未分类", None),), self.editor)
        self.category.setProperty("role", "chipCombo")
        self.category.setMinimumWidth(116)
        self.tags = QLineEdit(placeholderText="# 添加标签，用逗号分隔")
        self.tags.setProperty("role", "noteTags")
        self.favorite = QCheckBox("★ 收藏", self.editor)
        self.favorite.setProperty("role", "chipWarm")
        self.favorite.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pinned = QCheckBox("置顶", self.editor)
        self.pinned.setProperty("role", "chip")
        self.pinned.setCursor(Qt.CursorShape.PointingHandCursor)
        for field in (self.category, self.tags, self.favorite, self.pinned):
            properties.addWidget(field, 1 if field is self.tags else 0)
        fields.addLayout(properties)

        fields.addSpacing(2)
        fields.addWidget(divider(self.editor))

        # 不会 Markdown 也能直接点用的极简格式小工具条
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(2)
        self.fmt_buttons = []
        for title, tip, handler in (
            ("H 标题", "插入标题", lambda: self._insert_prefix("## ")),
            ("B 加粗", "加粗选中文字", lambda: self._wrap_selection("**", "**", "重点内容")),
            ("☑ 清单", "插入勾选清单项", lambda: self._insert_prefix("- [ ] ")),
            ("• 列表", "插入项目符号", lambda: self._insert_prefix("- ")),
        ):
            fb = button(title, "ghost", self.editor)
            fb.setToolTip(tip)
            fb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            fb.clicked.connect(handler)
            self.fmt_buttons.append(fb)
            fmt_row.addWidget(fb)
        fmt_row.addStretch()
        self.copy_all_btn = button("复制全文", "ghost", self.editor)
        self.copy_all_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.copy_all_btn.clicked.connect(self._copy_body)
        fmt_row.addWidget(self.copy_all_btn)
        fields.addLayout(fmt_row)

        self.content = QStackedWidget(self.editor)
        self.text = QPlainTextEdit(placeholderText="开始记录你的想法，支持 Markdown 语法…")
        self.text.setProperty("role", "noteBody")
        self.text.setMinimumHeight(210)
        self.text.document().setDocumentMargin(2)
        self.preview = MarkdownView(self.editor)
        self.preview.set_theme_css(markdown_css(self.theme))
        self.content.addWidget(self.text)
        self.content.addWidget(self.preview)
        fields.addWidget(self.content, 1)

        fields.addWidget(divider(self.editor))

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.dates = label("选择或新建一条备忘录", "muted")
        self.dates.setMinimumWidth(60)
        footer.addWidget(self.dates, 1)
        self.preview_button = button("预览", "ghost", self.editor)
        self.preview_button.clicked.connect(self.toggle_preview)
        footer.addWidget(self.preview_button)
        self.float_button = button("贴到桌面", "ghost", self.editor)
        self.float_button.setToolTip("变成可直接在桌面打字的彩色便利贴（重启自动恢复）")
        self.float_button.clicked.connect(self.float_note)
        footer.addWidget(self.float_button)
        self.restore_button = button("恢复", "secondary", self.editor)
        self.restore_button.clicked.connect(self.restore_note)
        footer.addWidget(self.restore_button)
        self.remove_button = button("移到回收站", "danger", self.editor)
        self.remove_button.clicked.connect(self.remove_note)
        footer.addWidget(self.remove_button)
        fields.addLayout(footer)

        self.editor.setMinimumWidth(360)
        split.addWidget(self.editor)
        split.setSizes((256, 560))
        split.setStretchFactor(1, 1)
        body.addWidget(split, 1)

        self.autosave = QTimer(self, interval=450, singleShot=True)
        self.autosave.timeout.connect(self.flush)
        self.search_timer = QTimer(self, interval=200, singleShot=True)
        self.search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.filter_category.currentIndexChanged.connect(self.refresh)
        self.list.currentItemChanged.connect(self.select_note)
        for field in (self.title, self.tags, self.text):
            field.textChanged.connect(self.mark_dirty)
        self.category.currentIndexChanged.connect(self.mark_dirty)
        self.favorite.toggled.connect(self.mark_dirty)
        self.pinned.toggled.connect(self.mark_dirty)
        self.load_note(None)

    def set_theme(self, theme):
        self.theme = theme
        self.delegate.theme = theme
        css = markdown_css(theme)
        self.preview.set_theme_css(css)
        if self.content.currentIndex() == 1:
            self.preview.render(self.text.toPlainText())
        for sticky in list(self.floaters.values()):
            sticky.apply_theme(theme)
        self.list.viewport().update()

    def _apply_line_height(self):
        """给正文编辑区设置柔和的 1.55 倍行距，提升阅读舒适度。"""
        cursor = self.text.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        fmt = QTextBlockFormat()
        fmt.setLineHeight(155, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cursor.mergeBlockFormat(fmt)

    def _format_footer(self, row):
        if not row:
            self.dates.setToolTip("")
            return "选择或新建一条备忘录"
        char_count = len(self.text.toPlainText().replace("\n", "").strip())
        full = f"创建 {display_time(row['created_at'])}  ·  修改 {display_time(row['updated_at'])}"
        self.dates.setToolTip(full)
        return f"{char_count} 字  ·  更新 {display_time(row['updated_at'])}"

    def change_mode(self, index):
        if not self.flush():
            with QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(self.view_mode)
            self.mode_bar.set_index(self.view_mode)
            return
        self.view_mode = index
        self.mode_bar.set_index(index)
        self._suppress_auto_open = False
        self.load_note(None)
        self.refresh()

    def refresh(self, *, reload_editor=False):
        rows = perform(self.status, self.data.categories, "notes")
        if rows is FAILED:
            return
        set_categories(self.filter_category, rows, "全部分类")
        set_categories(self.category, rows, "未分类")
        self.refresh_list()
        if reload_editor:
            self.load_note(self.note_id)

    def refresh_list(self):
        rows = perform(
            self.status, self.data.notes, self.search.text(),
            category=self.filter_category.currentData(), mode=self.mode.currentData(),
        )
        if rows is FAILED:
            return
        with QSignalBlocker(self.list):
            self.list.clear()
            for row in rows:
                flags = ("置顶  " if row["pinned"] else "") + ("收藏  " if row["favorite"] else "")
                name = flags + row["title"]
                item = row_item(name, row["id"])
                item.setData(META_ROLE, {
                    "title": row["title"],
                    "excerpt": _clean_excerpt(row.get("excerpt") or ""),
                    "category": row["category"] or "",
                    "tags": row["tags"] or "",
                    "favorite": bool(row["favorite"]),
                    "pinned": bool(row["pinned"]),
                    "updated_at": row["updated_at"],
                })
                item.setToolTip(" · ".join(filter(None, (row["category"], row["tags"], display_time(row["updated_at"])))))
                self.list.addItem(item)
                if row["id"] == self.note_id:
                    self.list.setCurrentItem(item)
        self._auto_open_latest()

    def load_note(self, identifier):
        row = perform(self.status, self.data.note, identifier) if identifier is not None else None
        if row is FAILED:
            return
        self.loading = True
        try:
            self.note_id = row["id"] if row else None
            self.dirty = False
            self.trashed = bool(row and row["deleted_at"] is not None)
            editable = row is not None and not self.trashed
            self.title.setText(row["title"] if row else "")
            self.text.setPlainText(row["body"] if row else "")
            if row:
                self._apply_line_height()
            self.tags.setText(row["tags"] if row else "")
            self.category.setCurrentIndex(max(0, self.category.findData(row["category_id"] if row else None)))
            self.favorite.setChecked(bool(row and row["favorite"]))
            self.pinned.setChecked(bool(row and row["pinned"]))
            for control in (self.title, self.text, self.tags, self.category, self.favorite, self.pinned, *self.fmt_buttons):
                control.setEnabled(editable)
            self.copy_all_btn.setEnabled(row is not None)
            self.preview_button.setEnabled(row is not None)
            self.preview_button.setVisible(not self.trashed)
            self.float_button.setEnabled(editable)
            self.restore_button.setVisible(self.trashed)
            self.remove_button.setEnabled(row is not None)
            self.remove_button.setText("永久删除" if self.trashed else "移到回收站")
            self.dates.setText(self._format_footer(row))
            self.content.setCurrentIndex(0)
            self.preview_button.setText("预览")
            if self.trashed:
                self.toggle_preview()
        finally:
            self.loading = False

    def select_note(self, item, _previous):
        if item is None:
            return
        identifier = item.data(ITEM_ID)
        if identifier != self.note_id:
            if self.flush():
                self._suppress_auto_open = False
                self.load_note(identifier)
                self.select_current_item()
            else:
                self.select_current_item()

    def select_current_item(self):
        with QSignalBlocker(self.list):
            self.list.setCurrentRow(next((
                index for index in range(self.list.count())
                if self.list.item(index).data(ITEM_ID) == self.note_id
            ), -1))

    def mark_dirty(self, *_):
        if not self.loading and self.note_id is not None and not self.trashed:
            self.dirty = True
            self.status.setText("待保存…")
            self.autosave.start()

    def flush(self):
        if not self.dirty:
            return True
        self.autosave.stop()
        done = perform(
            self.status, self.data.save_note, self.note_id,
            title=self.title.text(), body=self.text.toPlainText(), tags=self.tags.text(),
            category_id=self.category.currentData(), favorite=self.favorite.isChecked(), pinned=self.pinned.isChecked(),
        )
        if done is FAILED:
            # 写入失败时保留编辑器内容并延迟重试
            self.autosave.start(2500)
            return False
        self.autosave.setInterval(450)
        self.dirty = False
        self.status.setText("已自动保存")
        saved = perform(self.status, self.data.note, self.note_id)
        if saved is not FAILED and saved:
            self.dates.setText(self._format_footer(saved))
        if self.note_id in self.floaters:
            self.floaters[self.note_id].sync_content(self.title.text(), self.text.toPlainText())
        self.refresh_list()
        self.changed.emit()
        return True

    def create_note(self):
        if not self.flush():
            return
        identifier = perform(self.status, self.data.create_note)
        if identifier is not FAILED:
            self.mode.setCurrentIndex(0)
            self.filter_category.setCurrentIndex(0)
            self.search.clear()
            self.load_note(identifier)
            self.refresh_list()
            self.title.setFocus()
            self.title.selectAll()
            self.changed.emit()

    def _auto_open_latest(self):
        """页面可见且右侧为空时自动打开最新一条笔记（回收站与刚删除后除外）。"""
        if (
            self.isVisible()
            and self.note_id is None
            and not self._suppress_auto_open
            and self.mode.currentData() != "trash"
            and self.list.count() > 0
        ):
            first = self.list.item(0)
            if first is not None:
                self.load_note(first.data(ITEM_ID))
                self.select_current_item()

    def showEvent(self, event):
        super().showEvent(event)
        self._suppress_auto_open = False
        self._auto_open_latest()

    def _insert_prefix(self, prefix: str):
        if self.content.currentIndex() != 0 or not self.text.isEnabled():
            return
        cursor = self.text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.StartOfLine)
        cursor.insertText(prefix)
        self.text.setFocus()

    def _wrap_selection(self, left: str, right: str, placeholder: str):
        if self.content.currentIndex() != 0 or not self.text.isEnabled():
            return
        cursor = self.text.textCursor()
        selected = cursor.selectedText() or placeholder
        cursor.insertText(f"{left}{selected}{right}")
        self.text.setFocus()

    def _copy_body(self):
        text = self.text.toPlainText()
        if text:
            QApplication.clipboard().setText(text)
            self.status.setText("已复制正文到剪贴板")

    def toggle_preview(self):
        if self.content.currentIndex() == 0:
            self.preview.set_theme_css(markdown_css(self.theme))
            self.preview.render(self.text.toPlainText())
            self.content.setCurrentIndex(1)
            self.preview_button.setText("返回编辑")
        elif not self.trashed:
            self.content.setCurrentIndex(0)
            self.preview_button.setText("预览")

    def manage_categories(self):
        if not self.flush():
            return
        dialog = Categories(self.data, "notes", self)
        dialog.exec()
        if dialog.changed:
            self.refresh(reload_editor=True)
            self.changed.emit()

    def remove_note(self):
        if not self.flush():
            return
        if self.trashed and not confirm(self, "永久删除备忘录", "这条备忘录将从回收站删除。", "永久删除"):
            return
        action = self.data.delete_note if self.trashed else self.data.trash_note
        if perform(self.status, action, self.note_id) is not FAILED:
            floater = self.floaters.get(self.note_id)
            if floater:
                floater.dismiss(remove_from_persist=True)
            self._suppress_auto_open = True
            self.load_note(None)
            self.refresh_list()
            self.changed.emit()

    def restore_note(self):
        identifier = self.note_id
        if perform(self.status, self.data.trash_note, identifier, restore=True) is not FAILED:
            self.open_note(identifier)
            self.changed.emit()

    def open_note(self, identifier):
        if self.flush():
            self.mode.setCurrentIndex(0)
            self.filter_category.setCurrentIndex(0)
            self.search.clear()
            self.load_note(identifier)
            self.refresh()

    def set_sticky_store(self, path: Path) -> None:
        self._sticky_store = StickyStore(path)

    def _persist_stickies(self) -> None:
        if self._sticky_store is None:
            return
        self._sticky_store.save([win.snapshot() for win in self.floaters.values()])

    def _watch_sticky_screen(self, screen) -> None:
        screen.availableGeometryChanged.connect(self._reflow_stickies)
        self._reflow_stickies()

    def _reflow_stickies(self, *_args) -> None:
        layout_bookmarks(self.floaters.values())

    def _on_sticky_layout_changed(self) -> None:
        self._reflow_stickies()
        self._persist_stickies()

    def _default_sticky_color(self) -> str:
        # 随当前皮肤挑选和谐的默认纸色
        palette_order = list(STICKY_PALETTES)
        if self.theme.key == "mushroom":
            base = "peach"
        elif self.theme.key == "sponge":
            base = "cream"
        else:
            base = DEFAULT_COLOR
        offset = len(self.floaters) % len(palette_order)
        idx = (palette_order.index(base) + offset) % len(palette_order)
        return palette_order[idx]

    def _on_sticky_saved(self, identifier: int) -> None:
        if identifier == self.note_id and not self.dirty:
            self.load_note(identifier)
        self.refresh_list()
        self.changed.emit()

    def _on_sticky_dismissed(self, identifier: int, remove_from_persist: bool) -> None:
        self.floaters.pop(identifier, None)
        if remove_from_persist:
            self._on_sticky_layout_changed()

    def open_sticky(
        self,
        identifier: int,
        *,
        color: str | None = None,
        pinned: bool = True,
        geometry: QRect | None = None,
        edge: str | None = None,
        collapsed: bool = False,
        bookmark_top: int | None = None,
        bookmark_opacity: int = 100,
        anchor: QPoint | None = None,
        focus: bool = True,
        persist: bool = True,
    ) -> StickyNoteWindow | None:
        if identifier in self.floaters:
            existing = self.floaters[identifier]
            existing.reload_from_repo()
            if focus:
                existing.expand_bookmark()
            existing.show()
            existing.raise_()
            if focus:
                existing.activateWindow()
            return existing
        row = perform(self.status, self.data.note, identifier)
        if row is FAILED or not row or row["deleted_at"] is not None:
            return None
        if geometry is None:
            w, h = 300, 265
            if anchor is not None:
                geometry = QRect(anchor.x(), anchor.y(), w, h)
            else:
                screen = QGuiApplication.primaryScreen()
                area = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 800)
                step = (len(self.floaters) % 6) * 28
                geometry = QRect(area.right() - w - 36 - step, area.top() + 72 + step, w, h)
        sticky = StickyNoteWindow(
            self.data,
            identifier,
            theme=self.theme,
            color=color or self._default_sticky_color(),
            pinned=pinned,
            geometry=geometry,
            edge=edge,
            collapsed=collapsed,
            bookmark_top=bookmark_top,
            bookmark_opacity=bookmark_opacity,
        )
        sticky.saved.connect(self._on_sticky_saved)
        sticky.state_changed.connect(self._on_sticky_layout_changed)
        sticky.open_main_requested.connect(self.sticky_open_main.emit)
        sticky.new_sticky_requested.connect(lambda pos: self.create_sticky(anchor=pos))
        sticky.dismissed.connect(self._on_sticky_dismissed)
        self.floaters[identifier] = sticky
        sticky.show()
        sticky.raise_()
        self._reflow_stickies()
        if focus:
            sticky.activateWindow()
            sticky.body_edit.setFocus()
        if persist:
            self._persist_stickies()
        return sticky

    def create_sticky(self, *, anchor: QPoint | None = None) -> StickyNoteWindow | None:
        """直接新建一条备忘录并贴成桌面可编辑便利贴。"""
        identifier = perform(self.status, self.data.create_note, title="随手便利贴", body="")
        if identifier is FAILED:
            return None
        self.refresh_list()
        self.changed.emit()
        sticky = self.open_sticky(identifier, anchor=anchor, focus=True, persist=True)
        if sticky is not None:
            sticky.body_edit.setFocus()
        return sticky

    def restore_stickies(self) -> None:
        """启动或整包恢复后按上次位置自动恢复桌面便利贴。"""
        if self._sticky_store is None:
            return
        entries = self._sticky_store.load()
        if not entries:
            return
        valid = 0
        for item in entries:
            geo = QRect(item["x"], item["y"], item["w"], item["h"])
            if self.open_sticky(
                item["note_id"],
                color=item["color"],
                pinned=item["pinned"],
                geometry=geo,
                edge=item["edge"],
                collapsed=item["collapsed"],
                bookmark_top=item["bookmark_top"],
                bookmark_opacity=item["bookmark_opacity"],
                focus=False,
                persist=False,
            ) is not None:
                valid += 1
        if valid != len(entries):
            self._persist_stickies()

    def float_note(self):
        if self.note_id is None or self.trashed or not self.flush():
            return
        self.open_sticky(self.note_id, focus=True, persist=True)

    def flush_floaters(self) -> None:
        for sticky in list(self.floaters.values()):
            sticky.flush()

    def close_floaters(self, *, persist: bool = False, save_layout: bool = True):
        """关闭全部桌面便利贴。退出软件时保留布局供下次恢复；整包恢复前传 save_layout=False 避免覆盖新文件。"""
        if not persist and save_layout and self.floaters:
            self._persist_stickies()
        for sticky in list(self.floaters.values()):
            sticky.dismiss(remove_from_persist=persist)
        if persist and self._sticky_store is not None:
            self._sticky_store.save([])
