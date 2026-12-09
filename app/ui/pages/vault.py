from PySide6.QtCore import QSignalBlocker, QSize, QTimer, Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QLabel, QMenu, QStackedWidget, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from app.security.vault_records import available_types
from app.ui.components import button, card, label
from app.ui.icons import icon
from app.ui.pages.vault_editor import VaultLine
from app.ui.workspace_widgets import ITEM_ID, choice


class VaultPage(QWidget):
    action = Signal(str)
    filter_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.initialized = False
        self.busy = False
        self.current_dialog = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        self.stack = QStackedWidget(self)
        self.make_locked()
        self.make_open()
        layout.addWidget(self.stack, 1)
        self.status = label("", "muted", wrap=True)
        layout.addWidget(self.status)
        self.set_state(initialized=False, unlocked=False)

    def make_locked(self):
        pane = QWidget(self.stack)
        body = QVBoxLayout(pane)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        body.addSpacing(22)
        center_row = QHBoxLayout()
        center_row.addStretch()
        surface, contents = card(pane, margin=34, spacing=14)
        surface.setMinimumWidth(460)
        surface.setMaximumWidth(560)
        self.mark = QLabel(surface)
        self.mark.setProperty("role", "vaultMark")
        self.mark.setFixedSize(58, 58)
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark_row = QHBoxLayout()
        mark_row.addStretch()
        mark_row.addWidget(self.mark)
        mark_row.addStretch()
        contents.addLayout(mark_row)

        self.heading = label("个人保险库", "title")
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.heading.setStyleSheet("font-size: 20px;")
        contents.addWidget(self.heading)

        self.description = label("", "muted", wrap=True)
        self.description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        contents.addWidget(self.description)

        badges = QHBoxLayout()
        badges.setSpacing(6)
        badges.addStretch()
        for tag in ("本地高强度加密", "不上传云端", "仅本机可看"):
            badges.addWidget(label(tag, "badge", parent=surface))
        badges.addStretch()
        contents.addLayout(badges)
        contents.addSpacing(4)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addStretch()
        self.primary = button("设置主密码", "primary", pane)
        self.primary.clicked.connect(lambda: self.action.emit("unlock" if self.initialized else "initialize"))
        actions.addWidget(self.primary)
        self.bio_button = button("指纹解锁", "secondary", pane)
        self.bio_button.setToolTip("使用 Mac Touch ID 快速解锁保险库")
        self.bio_button.clicked.connect(lambda: self.action.emit("bio_unlock"))
        self.bio_button.hide()
        actions.addWidget(self.bio_button)
        self.pin_button = button("PIN 解锁", "secondary", pane)
        self.pin_button.clicked.connect(lambda: self.action.emit("pin_unlock"))
        self.pin_button.hide()
        actions.addWidget(self.pin_button)
        self.restore = button("恢复加密备份", "secondary", pane)
        self.restore.clicked.connect(lambda: self.action.emit("restore"))
        actions.addWidget(self.restore)
        actions.addStretch()
        contents.addLayout(actions)

        tip_box, tip_layout = card(surface, margin=11, spacing=2, role="noticeBanner")
        self.locked_backup_tip = label(
            "小提醒：主密码最低 4 位即可设置，请另记在安全处并定期导出备份。",
            "muted", wrap=True, parent=tip_box,
        )
        self.locked_backup_tip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tip_layout.addWidget(self.locked_backup_tip)
        contents.addSpacing(4)
        contents.addWidget(tip_box)

        center_row.addWidget(surface, 1)
        center_row.addStretch()
        body.addLayout(center_row)
        body.addStretch()
        self.stack.addWidget(pane)

    def make_open(self):
        pane = QWidget(self.stack)
        body = QVBoxLayout(pane)
        body.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        self.search = VaultLine()
        self.search.setPlaceholderText("搜索名称、分类或标签")
        self.search.setMaxLength(500)
        self.search.setClearButtonEnabled(True)
        controls.addWidget(self.search, 1)
        self.types = choice((("全部类型", None),))
        controls.addWidget(self.types)
        self.categories = choice((("全部分类", None),))
        controls.addWidget(self.categories)
        self.view = choice((("全部记录", "all"), ("仅收藏", "favorite")))
        controls.addWidget(self.view)
        body.addLayout(controls)
        create = QHBoxLayout()
        self.kind = choice(())
        create.addWidget(self.kind)
        self.open_buttons = {}
        for key, title, style in (
            ("new", "新建记录", "primary"), ("type", "新建类型", "secondary"),
            ("lock", "锁定", "secondary"),
        ):
            control = button(title, style, pane)
            control.clicked.connect(lambda _selected=False, name=key: self.action.emit(name))
            self.open_buttons[key] = control
            create.addWidget(control)
        create.addStretch()
        body.addLayout(create)

        self.rows = QTreeWidget()
        self.rows.setHeaderLabels(("名称", "类型", "分类", "标签"))
        self.rows.setRootIsDecorated(False)
        self.rows.setAlternatingRowColors(False)
        self.rows.setIndentation(0)
        self.rows.header().setStretchLastSection(False)
        self.rows.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 86), (2, 84), (3, 105)):
            self.rows.setColumnWidth(column, width)
        self.rows.setMinimumHeight(254)
        self.rows.currentItemChanged.connect(self.update_controls)
        self.rows.itemDoubleClicked.connect(lambda *_: self.action.emit("edit"))
        body.addWidget(self.rows, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        for key, title, style in (
            ("edit", "查看或编辑", "primary"),
            ("copy_user", "复制账号", "secondary"),
            ("copy_secret", "复制密码", "secondary"),
            ("website", "打开网址", "secondary"),
            ("delete", "删除", "danger"),
        ):
            control = button(title, style, pane)
            control.clicked.connect(lambda _selected=False, name=key: self.action.emit(name))
            self.open_buttons[key] = control
            actions.addWidget(control)
        actions.addStretch()
        # 将低频的备份、改主密码与本机 PIN 管理收纳进下拉菜单，避免底部堆三排按钮
        self.security_button = button("安全与备份", "secondary", pane)
        self.security_menu = QMenu(self.security_button)
        for key, title in (("export", "导出加密备份"), ("restore", "恢复加密备份"), ("rotate", "修改主密码")):
            act = self.security_menu.addAction(title, lambda name=key: self.action.emit(name))
            self.open_buttons[key] = act
        self.security_menu.addSeparator()
        for key, title in (("bio_setup", "开启 Touch ID 指纹解锁"), ("bio_remove", "关闭 Touch ID 指纹解锁")):
            act = self.security_menu.addAction(title, lambda name=key: self.action.emit(name))
            act.setVisible(False)
            self.open_buttons[key] = act
        for key, title in (("pin_setup", "设置本机 PIN"), ("pin_remove", "移除本机 PIN")):
            act = self.security_menu.addAction(title, lambda name=key: self.action.emit(name))
            self.open_buttons[key] = act
        self.security_button.setMenu(self.security_menu)
        actions.addWidget(self.security_button)
        body.addLayout(actions)
        self.backup_hint = label("", "muted", wrap=True)
        body.addWidget(self.backup_hint)
        body.addWidget(label("复制的密码会在倒计时后自动清空。系统剪贴板历史或第三方剪贴板工具仍可能保留副本。", "muted", wrap=True))

        self.debounce = QTimer(self, interval=180, singleShot=True)
        self.debounce.timeout.connect(self.filter_changed)
        self.search.textChanged.connect(lambda: self.debounce.start())
        for control in (self.types, self.categories, self.view):
            control.currentIndexChanged.connect(self.filter_changed)
        self.stack.addWidget(pane)

    def set_theme(self, theme):
        self.mark.setPixmap(icon("vault", theme.accent, 27).pixmap(QSize(27, 27), self.mark.devicePixelRatioF()))

    def set_state(self, *, initialized, unlocked):
        self.initialized = initialized
        self.stack.setCurrentIndex(1 if unlocked else 0)
        if initialized:
            self.heading.setText("保险库已锁定")
            self.description.setText("输入独立主密码，解锁此设备上的加密记录。")
            self.primary.setText("解锁保险库")
        else:
            self.heading.setText("设置本地保险库")
            self.description.setText("请设置独立主密码。保险库内容仅保存在此设备，遗忘主密码后可能无法恢复。")
            self.primary.setText("设置主密码")
        self.update_controls()

    def indicate_pin(self, paired):
        self.pin_button.setVisible(paired)
        self.open_buttons["pin_remove"].setVisible(paired)

    def indicate_touch_id(self, *, supported: bool, enabled: bool):
        self.bio_button.setVisible(supported and enabled)
        self.open_buttons["bio_setup"].setVisible(supported and not enabled)
        self.open_buttons["bio_remove"].setVisible(supported and enabled)

    def update_controls(self, *_):
        enabled = not self.busy
        self.primary.setEnabled(enabled)
        self.bio_button.setEnabled(enabled)
        self.pin_button.setEnabled(enabled)
        self.restore.setEnabled(enabled)
        self.security_button.setEnabled(enabled)
        for key, control in self.open_buttons.items():
            valid_selection = key not in ("edit", "copy_user", "copy_secret", "website", "delete") or self.selected() is not None
            control.setEnabled(key == "lock" or (enabled and valid_selection))

    def selected(self):
        row = self.rows.currentItem()
        return row.data(0, ITEM_ID) if row is not None else None

    def set_busy(self, busy):
        self.busy = busy
        self.update_controls()

    @staticmethod
    def reset_choices(control, entries):
        active = control.currentData()
        with QSignalBlocker(control):
            control.clear()
            for title, value in entries:
                control.addItem(title, value)
            control.setCurrentIndex(max(0, control.findData(active)))

    def render(self, data):
        types = available_types(data)
        options = [(title, key) for key, (title, _fields) in types.items()]
        self.reset_choices(self.types, [("全部类型", None), *options])
        self.reset_choices(self.kind, options)
        categories = sorted({record["category"] for record in data["records"].values() if record["category"]})
        self.reset_choices(self.categories, [("全部分类", None), *((tag, tag) for tag in categories)])
        terms = self.search.text().casefold().split()
        current = self.selected()
        records = sorted(
            data["records"].items(),
            key=lambda item: (not item[1]["pinned"], not item[1]["favorite"], item[1]["title"].casefold()),
        )
        with QSignalBlocker(self.rows):
            self.rows.clear()
            for identifier, row in records:
                if self.types.currentData() not in (None, row["kind"]):
                    continue
                if self.categories.currentData() not in (None, row["category"]):
                    continue
                if self.view.currentData() == "favorite" and not row["favorite"]:
                    continue
                kind_name, fields = types[row["kind"]]
                searchable = [
                    row["title"], kind_name, row["category"], *row["tags"],
                    *(row["fields"].get(field.key, "") for field in fields if field.style != "secret"),
                ]
                haystack = " ".join(searchable).casefold() if terms else ""
                if not all(term in haystack for term in terms):
                    continue
                mark = ("置顶 · " if row["pinned"] else "") + ("收藏 · " if row["favorite"] else "")
                item = QTreeWidgetItem((mark + row["title"], kind_name, row["category"], "，".join(row["tags"])))
                item.setData(0, ITEM_ID, identifier)
                self.rows.addTopLevelItem(item)
                if identifier == current:
                    self.rows.setCurrentItem(item)
        self.update_controls()

    def wipe(self):
        if self.current_dialog is not None:
            self.current_dialog.wipe()
            self.current_dialog.reject()
        with QSignalBlocker(self.search):
            self.search.setText("")
        self.debounce.stop()
        self.rows.clear()
        self.reset_choices(self.types, [("全部类型", None)])
        self.reset_choices(self.categories, [("全部分类", None)])
        self.reset_choices(self.kind, [])
        self.view.setCurrentIndex(0)
        self.status.clear()
