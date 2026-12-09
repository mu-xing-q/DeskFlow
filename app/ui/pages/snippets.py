"""常用语（已钉选）与轻量安全剪贴板历史页面（自动跳过保险库密码）。"""

from PySide6.QtCore import QRectF, QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit, QStyle, QStyledItemDelegate,
    QVBoxLayout, QWidget,
)

from app.modules.snippets import SnippetStore
from app.modules.workspace_data import display_time
from app.ui.components import SegmentedBar, button, card, label
from app.ui.theme import LIGHT, Theme
from app.ui.workspace_widgets import choice, confirm


_ITEM_ROLE = Qt.ItemDataRole.UserRole + 2


def _one_line(text: str) -> str:
    return " ".join(part.strip() for part in text.splitlines() if part.strip())[:110]


class SnippetRowDelegate(QStyledItemDelegate):
    """卡片式常用语 / 剪贴板历史行渲染器。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme: Theme = LIGHT

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), 68)

    def paint(self, painter: QPainter, option, index):
        item = index.data(_ITEM_ROLE)
        if not item:
            super().paint(painter, option, index)
            return
        t = self.theme
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        box = QRectF(option.rect).adjusted(4, 3, -4, -3)

        if selected:
            painter.setBrush(QColor(t.accent_bg))
            painter.setPen(QPen(QColor(t.accent), 1.3))
            painter.drawRoundedRect(box, 12, 12)
        elif hovered:
            painter.setBrush(QColor(t.hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(box, 12, 12)
        else:
            painter.setPen(QPen(QColor(t.divider), 0.9))
            painter.drawLine(
                int(box.left() + 14), int(box.bottom()),
                int(box.right() - 14), int(box.bottom()),
            )

        pinned = bool(item["pinned"])
        x = box.left() + 14
        right = box.right() - 14

        # 右侧时间与标签胶囊（统一用 pixelSize 避免 QSS px 字体下 pointSizeF == -1 的 Qt 警告）
        base_px = option.font.pixelSize() if option.font.pixelSize() > 0 else 13
        time_font = QFont(option.font)
        time_font.setPixelSize(max(10, base_px - 2))
        painter.setFont(time_font)
        time_text = display_time(item["updated_at"])
        tw = QFontMetrics(time_font).horizontalAdvance(time_text)
        painter.setPen(QColor(t.muted))
        painter.drawText(
            QRectF(right - tw - 2, box.top() + 12, tw + 2, 18),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            time_text,
        )

        # 左侧状态胶囊（常用语 / 最近复制）
        badge_text = item["category"] or "常用语" if pinned else "最近复制"
        bw = QFontMetrics(time_font).horizontalAdvance(badge_text) + 14
        badge_rect = QRectF(x, box.top() + 12, bw, 19)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent_bg if pinned else t.pill_bg))
        painter.drawRoundedRect(badge_rect, 6, 6)
        painter.setPen(QColor(t.accent if pinned else t.muted))
        painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        # 第一行标题（常用语显示标题；剪贴板历史显示首行摘要）
        title_font = QFont(option.font)
        title_font.setWeight(QFont.Weight.DemiBold if pinned else QFont.Weight.Medium)
        title_font.setPixelSize(base_px + (1 if pinned else 0))
        painter.setFont(title_font)
        title_x = badge_rect.right() + 8
        title_w = max(40.0, right - tw - 12 - title_x)
        headline = item["title"] if pinned else _one_line(item["content"])
        elided_title = QFontMetrics(title_font).elidedText(headline, Qt.TextElideMode.ElideRight, int(title_w))
        painter.setPen(QColor(t.accent if selected else t.text))
        painter.drawText(
            QRectF(title_x, box.top() + 10, title_w, 23),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided_title,
        )

        # 第二行正文预览 + 字数
        sub_font = QFont(option.font)
        sub_font.setPixelSize(max(11, base_px - 1))
        painter.setFont(sub_font)
        char_info = f"{len(item['content'])} 字"
        cw = QFontMetrics(sub_font).horizontalAdvance(char_info)
        painter.setPen(QColor(t.muted))
        painter.drawText(
            QRectF(right - cw - 2, box.top() + 36, cw + 2, 18),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            char_info,
        )
        preview_raw = _one_line(item["content"])
        if not pinned:
            lines = [ln.strip() for ln in item["content"].splitlines() if ln.strip()]
            preview_raw = (" ".join(lines[1:])[:100]) if len(lines) > 1 else "双击或点「一键复制」可快速粘贴"
        preview_w = max(40.0, right - cw - 16 - x)
        elided_sub = QFontMetrics(sub_font).elidedText(preview_raw, Qt.TextElideMode.ElideRight, int(preview_w))
        painter.drawText(
            QRectF(x, box.top() + 36, preview_w, 19),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            elided_sub,
        )
        painter.restore()


class SnippetEditor(QDialog):
    """新增或编辑常用语弹窗。"""

    def __init__(self, parent, *, title="", content="", category="", heading="新增常用语"):
        super().__init__(parent)
        self.setWindowTitle(heading)
        self.resize(460, 310)
        body = QVBoxLayout(self)
        body.setSpacing(10)
        form = QFormLayout()
        self.title_edit = QLineEdit(title, self)
        self.title_edit.setPlaceholderText("例如：收货地址、发票抬头、常用邮箱（留空自动取首行）")
        self.category_edit = QLineEdit(category, self)
        self.category_edit.setPlaceholderText("可选，例如：地址 / 工作 / 客服")
        self.content_edit = QPlainTextEdit(content, self)
        self.content_edit.setPlaceholderText("粘贴或输入需要反复复制的文本…")
        self.content_edit.setMinimumHeight(130)
        form.addRow("名称", self.title_edit)
        form.addRow("分组", self.category_edit)
        form.addRow("内容", self.content_edit)
        body.addLayout(form, 1)
        self.error = label("", "error")
        body.addWidget(self.error)
        row = QHBoxLayout()
        row.addStretch()
        cancel = button("取消", "secondary", self)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        save = button("保存常用语", "primary", self)
        save.setDefault(True)
        save.clicked.connect(self._accept)
        row.addWidget(save)
        body.addLayout(row)

    def _accept(self):
        if not self.content_edit.toPlainText().strip():
            self.error.setText("请先输入内容。")
            return
        self.accept()

    def values(self) -> tuple[str, str, str]:
        return (
            self.title_edit.text().strip(),
            self.content_edit.toPlainText(),
            self.category_edit.text().strip(),
        )


class SnippetsPage(QWidget):
    """常用语与轻量剪贴板历史页面。"""

    def __init__(self, store: SnippetStore, parent=None):
        super().__init__(parent)
        self.store = store
        self.theme = LIGHT
        self._vault_clipboard = None
        self._paused = False
        self._ignore_next_text: str | None = None
        self._last_sequence: int | None = None
        self._watching = False

        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(11)

        # 顶部工具栏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.mode = choice((("全部", "all"), ("常用语", "pinned"), ("最近复制", "history")), self)
        self.mode.hide()
        self.mode_bar = SegmentedBar(("全部", "常用语", "最近复制"), self)
        self.mode_bar.changed.connect(self.mode.setCurrentIndex)
        self.mode.currentIndexChanged.connect(lambda idx: (self.mode_bar.set_index(idx), self.refresh()))
        toolbar.addWidget(self.mode_bar)

        self.pause_check = QCheckBox("暂停记录", self)
        self.pause_check.setToolTip("暂停后不再自动收录新复制的内容，已存的常用语不受影响")
        self.pause_check.toggled.connect(self._set_paused)
        toolbar.addWidget(self.pause_check)

        clear_btn = button("清空历史", "ghost", self)
        clear_btn.setToolTip("只清空「最近复制」，不会删除已钉选的常用语")
        clear_btn.clicked.connect(self.clear_history)
        toolbar.addWidget(clear_btn)

        toolbar.addStretch()
        add_btn = button("＋ 新增常用语", "primary", self)
        add_btn.clicked.connect(self.add_snippet)
        toolbar.addWidget(add_btn)
        body.addLayout(toolbar)

        # 搜索栏 + 安全说明
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("搜索常用语名称、分组或复制过的文本…")
        self.search.setClearButtonEnabled(True)
        self.search_timer = QTimer(self, interval=160, singleShot=True)
        self.search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        body.addWidget(self.search)

        # 卡片列表
        frame, layout = card(self, margin=8, spacing=6)
        self.list = QListWidget(frame)
        self.list.setAccessibleName("常用语与剪贴板历史列表")
        self.list.setMouseTracking(True)
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setStyleSheet("QListWidget { border: 0; padding: 0; background: transparent; }")
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.list.setMinimumHeight(290)
        self.delegate = SnippetRowDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        self.list.currentItemChanged.connect(lambda *_: self._update_controls())
        self.list.itemDoubleClicked.connect(lambda *_: self.copy_selected())
        layout.addWidget(self.list, 1)
        body.addWidget(frame, 1)

        # 底部操作条
        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.copy_btn = button("一键复制", "primary", self)
        self.copy_btn.clicked.connect(self.copy_selected)
        actions.addWidget(self.copy_btn)
        self.pin_btn = button("钉选为常用语", "secondary", self)
        self.pin_btn.clicked.connect(self.pin_selected)
        actions.addWidget(self.pin_btn)
        self.edit_btn = button("编辑", "secondary", self)
        self.edit_btn.clicked.connect(self.edit_selected)
        actions.addWidget(self.edit_btn)
        self.delete_btn = button("删除", "danger", self)
        self.delete_btn.clicked.connect(self.delete_selected)
        actions.addWidget(self.delete_btn)
        actions.addStretch()
        self.status = label("已自动跳过保险库密码 · 仅保留本机最近 30 条", "muted")
        actions.addWidget(self.status)
        body.addLayout(actions)

        # macOS 切到外部应用复制时 Qt dataChanged 可能延迟，配一个极轻整数序号轮询
        self._poll_timer = QTimer(self, interval=1200)
        self._poll_timer.timeout.connect(self._poll_clipboard)
        self.refresh()

    def attach_clipboard(self, app: QApplication, vault_clipboard) -> None:
        if self._watching:
            return
        self._watching = True
        self._vault_clipboard = vault_clipboard
        self._last_sequence = vault_clipboard.current_sequence()
        app.clipboard().dataChanged.connect(self._on_clipboard_changed)
        self._poll_timer.start()

    def stop_watching(self) -> None:
        self._poll_timer.stop()
        if not self._watching:
            return
        self._watching = False
        app = QApplication.instance()
        if app is not None:
            try:
                app.clipboard().dataChanged.disconnect(self._on_clipboard_changed)
            except (RuntimeError, TypeError):
                pass

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.delegate.theme = theme
        self.list.viewport().update()

    def _set_paused(self, paused: bool) -> None:
        self._paused = paused
        self.status.setText("已暂停自动记录剪贴板" if paused else "已恢复自动记录 · 自动跳过保险库密码")

    def _poll_clipboard(self) -> None:
        if self._paused or self._vault_clipboard is None:
            return
        seq = self._vault_clipboard.current_sequence()
        if seq is None or seq == self._last_sequence:
            return
        self._last_sequence = seq
        self._capture_current_clipboard()

    def _on_clipboard_changed(self) -> None:
        if self._paused:
            return
        if self._vault_clipboard is not None:
            self._last_sequence = self._vault_clipboard.current_sequence()
        self._capture_current_clipboard()

    def _capture_current_clipboard(self) -> None:
        if self._paused:
            return
        if self._vault_clipboard is not None and self._vault_clipboard.is_sensitive():
            return
        cb = QApplication.clipboard()
        if cb is None:
            return
        text = cb.text()
        if not text or not text.strip():
            return
        if self._ignore_next_text is not None and text == self._ignore_next_text:
            self._ignore_next_text = None
            return
        if self._vault_clipboard is not None and self._vault_clipboard.is_sensitive(text):
            return
        if self.store.record_clip(text):
            self.refresh()

    def reload_from_disk(self) -> None:
        self.store.load()
        self.refresh()

    def refresh(self) -> None:
        current = self._selected_id()
        mode = self.mode.currentData() or "all"
        items = self.store.query(self.search.text(), mode=mode)
        with QSignalBlocker(self.list):
            self.list.clear()
            for row in items:
                entry = QListWidgetItem(row["title"] or _one_line(row["content"]))
                entry.setData(_ITEM_ROLE, row)
                entry.setToolTip(row["content"][:400])
                self.list.addItem(entry)
                if row["id"] == current:
                    self.list.setCurrentItem(entry)
        self._update_controls()

    def _selected(self) -> dict | None:
        item = self.list.currentItem()
        return item.data(_ITEM_ROLE) if item is not None else None

    def _selected_id(self) -> str | None:
        row = self._selected()
        return row["id"] if row else None

    def _update_controls(self) -> None:
        row = self._selected()
        has_row = row is not None
        pinned = bool(row and row["pinned"])
        self.copy_btn.setEnabled(has_row)
        self.delete_btn.setEnabled(has_row)
        self.pin_btn.setVisible(not pinned)
        self.pin_btn.setEnabled(has_row and not pinned)
        self.edit_btn.setVisible(pinned)
        self.edit_btn.setEnabled(pinned)

    def copy_selected(self) -> None:
        row = self._selected()
        if not row:
            return
        text = row["content"]
        self._ignore_next_text = text
        QApplication.clipboard().setText(text)
        if self._vault_clipboard is not None:
            self._last_sequence = self._vault_clipboard.current_sequence()
        label_name = row["title"] if row["pinned"] else "该条记录"
        self.status.setText(f"已复制「{label_name[:18]}」，可直接粘贴")

    def add_snippet(self) -> None:
        dialog = SnippetEditor(self, heading="新增常用语")
        if dialog.exec() == QDialog.DialogCode.Accepted:
            title, content, category = dialog.values()
            created = self.store.add_snippet(title, content, category)
            self.refresh()
            self._select_by_id(created["id"])
            self.status.setText("已保存常用语")
        dialog.deleteLater()

    def edit_selected(self) -> None:
        row = self._selected()
        if not row or not row["pinned"]:
            return
        dialog = SnippetEditor(
            self, title=row["title"], content=row["content"], category=row["category"], heading="编辑常用语",
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            title, content, category = dialog.values()
            self.store.update_snippet(row["id"], title, content, category)
            self.refresh()
            self._select_by_id(row["id"])
            self.status.setText("已更新常用语")
        dialog.deleteLater()

    def pin_selected(self) -> None:
        row = self._selected()
        if not row or row["pinned"]:
            return
        default_title = _one_line(row["content"])[:24]
        dialog = SnippetEditor(
            self, title=default_title, content=row["content"], heading="钉选为常用语",
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            title, content, category = dialog.values()
            created = self.store.pin_from_history(row["id"], title, category)
            if created and content != created["content"]:
                self.store.update_snippet(created["id"], title, content, category)
            self.refresh()
            if created:
                self._select_by_id(created["id"])
            self.status.setText("已钉选到常用语")
        dialog.deleteLater()

    def delete_selected(self) -> None:
        row = self._selected()
        if not row:
            return
        if row["pinned"] and not confirm(self, "删除常用语", f"确定删除常用语「{row['title']}」吗？", "删除"):
            return
        if self.store.delete_item(row["id"]):
            self.refresh()
            self.status.setText("已删除")

    def clear_history(self) -> None:
        if not self.store.history:
            self.status.setText("最近复制本来就是空的")
            return
        if not confirm(self, "清空剪贴板历史", "将清空全部「最近复制」记录，已钉选的常用语会保留。", "清空历史"):
            return
        removed = self.store.clear_history()
        self.refresh()
        self.status.setText(f"已清空 {removed} 条复制历史")

    def _select_by_id(self, item_id: str) -> None:
        for idx in range(self.list.count()):
            data = self.list.item(idx).data(_ITEM_ROLE)
            if data and data["id"] == item_id:
                self.list.setCurrentRow(idx)
                break
