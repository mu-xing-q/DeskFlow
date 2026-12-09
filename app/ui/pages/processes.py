import os
from pathlib import Path
import subprocess
import sys
import time

from PySide6.QtCore import QFileInfo, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QDialog, QFileIconProvider, QHBoxLayout, QHeaderView, QLineEdit, QListWidget, QMenu, QMessageBox,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from app.modules.metrics import format_bytes, format_duration
from app.modules.processes import path_key
from app.ui.components import SegmentedBar, button, label
from app.ui.icons import icon


UID = Qt.ItemDataRole.UserRole
STATES = {
    "observed": "运行中", "limited": "系统后台", "running": "运行中", "sleeping": "休眠", "stopped": "暂停",
    "idle": "空闲", "dead": "已结束", "zombie": "已退出",
}
_HELPER_TOKENS = (
    "helper", "renderer", "gpu", "xpc", "agent", "daemon", "extension",
    "plugin", "crashpad", "broker", "updater", "host", "service", "worker",
    "language_server", "lsp", "conhost", "svchost",
)
_MAC_WS_CACHE: tuple | None = None
_OWN_PID = os.getpid()


def _macos_regular_apps() -> dict[int, str]:
    """返回 macOS 程序坞（Dock）可见的常规前台应用 {pid: 本地化名称}。"""
    global _MAC_WS_CACHE
    try:
        if _MAC_WS_CACHE is None:
            import ctypes

            ctypes.CDLL("/System/Library/Frameworks/AppKit.framework/AppKit")
            objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")
            objc.objc_getClass.restype = ctypes.c_void_p
            objc.objc_getClass.argtypes = (ctypes.c_char_p,)
            objc.sel_registerName.restype = ctypes.c_void_p
            objc.sel_registerName.argtypes = (ctypes.c_char_p,)
            msg_ptr = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
            msg_ulong = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
            msg_ptr_idx = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong)(("objc_msgSend", objc))
            msg_int = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
            msg_long = ctypes.CFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
            msg_cstr = ctypes.CFUNCTYPE(ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p)(("objc_msgSend", objc))
            ws_cls = objc.objc_getClass(b"NSWorkspace")
            _MAC_WS_CACHE = (
                msg_ptr, msg_ulong, msg_ptr_idx, msg_int, msg_long, msg_cstr, ws_cls,
                objc.sel_registerName(b"sharedWorkspace"),
                objc.sel_registerName(b"runningApplications"),
                objc.sel_registerName(b"count"),
                objc.sel_registerName(b"objectAtIndex:"),
                objc.sel_registerName(b"activationPolicy"),
                objc.sel_registerName(b"processIdentifier"),
                objc.sel_registerName(b"localizedName"),
                objc.sel_registerName(b"UTF8String"),
            )
        (
            msg_ptr, msg_ulong, msg_ptr_idx, msg_int, msg_long, msg_cstr, ws_cls,
            sel_ws, sel_apps, sel_count, sel_obj, sel_pol, sel_pid, sel_name, sel_utf8,
        ) = _MAC_WS_CACHE
        ws = msg_ptr(ws_cls, sel_ws)
        apps = msg_ptr(ws, sel_apps) if ws else None
        if not apps:
            return {}
        total = msg_ulong(apps, sel_count)
        result: dict[int, str] = {}
        for idx in range(total):
            app = msg_ptr_idx(apps, sel_obj, idx)
            # NSApplicationActivationPolicyRegular == 0（仅 Dock 常规应用，排除菜单栏代理与后台进程）
            if app and msg_long(app, sel_pol) == 0:
                pid = msg_int(app, sel_pid)
                if pid <= 0:
                    continue
                if pid == _OWN_PID:
                    result[pid] = "DeskFlow"
                    continue
                ns_name = msg_ptr(app, sel_name)
                raw = msg_cstr(ns_name, sel_utf8) if ns_name else b""
                result[pid] = raw.decode("utf-8", "ignore") if raw else ""
        return result
    except (OSError, AttributeError, ValueError):
        return {}


def _windows_visible_pids() -> set[int]:
    """返回 Windows 任务栏/桌面可见顶层窗口对应的进程 PID 集合。"""
    try:
        import pywintypes
        import win32con
        import win32gui
        import win32process

        pids: set[int] = set()

        def collect(hwnd, _extra):
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                if not win32gui.GetWindowText(hwnd).strip():
                    return True
                ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
                if ex_style & win32con.WS_EX_TOOLWINDOW:
                    return True
                owner = win32gui.GetWindow(hwnd, win32con.GW_OWNER)
                if owner and not (ex_style & win32con.WS_EX_APPWINDOW):
                    return True
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if pid > 0:
                    pids.add(pid)
            except pywintypes.error:
                pass
            return True

        win32gui.EnumWindows(collect, None)
        return pids
    except (ImportError, OSError):
        return set()


def _desktop_apps() -> tuple[set[int], dict[int, str]]:
    """跨平台获取当前真正打开的桌面软件 PID 集合与友好显示名。"""
    if sys.platform == "darwin":
        labels = _macos_regular_apps()
        return set(labels), labels
    if sys.platform == "win32":
        pids = _windows_visible_pids()
        return pids, {_OWN_PID: "DeskFlow"}
    return set(), {_OWN_PID: "DeskFlow"}


def _is_friendly_app(row) -> bool:
    """静态路径兜底：判断是否为普通用户能看懂的常用软件（过滤系统后台与 Helper 子进程）。"""
    if row.status == "limited" or not row.path:
        return False
    low_name = row.name.casefold()
    if any(token in low_name for token in _HELPER_TOKENS):
        return False
    low_path = row.path.casefold()
    if sys.platform == "darwin":
        if ".app/contents/macos/" not in low_path:
            return False
        if "/system/library/privateframeworks/" in low_path or "/system/library/frameworks/" in low_path:
            return False
        if "/system/library/coreservices/" in low_path and "finder.app" not in low_path:
            return False
        # 排除嵌套在主 App 内部的子 Helper .app
        if low_path.count(".app/") > 1:
            return False
        return True
    if sys.platform == "win32":
        if "\\windows\\system32\\" in low_path or "\\windows\\syswow64\\" in low_path:
            return False
        return low_path.endswith(".exe")
    return True


def _group_is_friendly(group, visible_pids: set[int]) -> bool:
    """优先依据系统前台窗口/Dock 列表判断，无结果时回退路径规则。"""
    if visible_pids:
        return any(member.identity.pid in visible_pids for member in group.members)
    return _is_friendly_app(group.root)


class ProcessItem(QTreeWidgetItem):
    def __lt__(self, other):
        column = self.treeWidget().sortColumn()
        if column in (1, 2, 3, 4):
            left, right = self.data(column, UID), other.data(column, UID)
            lv = -1 if left is None else left
            rv = -1 if right is None else right
            if lv != rv:
                return lv < rv
            # 首次采样 CPU 尚不可用时，优先展示可读的用户进程与高内存进程，避免满屏「读取受限」
            if column == 2:
                lr = self.data(3, UID)
                rr = other.data(3, UID)
                return (-1 if lr is None else lr) < (-1 if rr is None else rr)
            return False
        return self.text(column).casefold() < other.text(column).casefold()


class ProcessPage(QWidget):
    request = Signal(str, object)
    protection_change = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(10)
        self.store = {}
        self.fallback = QIcon()
        self.pixmaps = {}
        self._icon_provider = QFileIconProvider() if sys.platform == "darwin" else None
        self._icon_misses = set()
        self.protected = ()
        self.pending = False
        self.only_apps = True
        self.base_status = "正在获取运行中的软件…"
        self.top = {}
        self._visible_pids: set[int] = set()
        self._app_labels: dict[int, str] = {}

        head_bar = QHBoxLayout()
        head_bar.setSpacing(10)
        self.scope_bar = SegmentedBar(("打开的软件", "全部后台"), self)
        self.scope_bar.changed.connect(self._set_scope)
        head_bar.addWidget(self.scope_bar)
        head_bar.addStretch()
        self.state = label("正在获取运行中的软件…", "muted")
        head_bar.addWidget(self.state)
        body.addLayout(head_bar)

        topbar = QHBoxLayout()
        self.search = QLineEdit(self)
        self.search.setPlaceholderText("搜索软件名称（输入关键词自动搜全部后台）…")
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName("搜索进程")
        topbar.addWidget(self.search, 1)
        body.addLayout(topbar)
        self.debounce = QTimer(self, interval=180, singleShot=True)
        self.debounce.timeout.connect(self._filter)
        self.search.textChanged.connect(lambda _text: self.debounce.start())

        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels(("软件名称", "PID", "CPU", "内存占用", "已运行", "状态"))
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setMinimumHeight(290)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 65), (2, 72), (3, 96), (4, 102), (5, 84)):
            self.tree.setColumnWidth(column, width)
        # 默认隐藏专业编号 PID（可在「查看详情」中看到）
        self.tree.setColumnHidden(1, True)
        self.tree.header().setStretchLastSection(False)
        self.tree.setSortingEnabled(True)
        self.tree.sortItems(2, Qt.SortOrder.DescendingOrder)
        self.tree.currentItemChanged.connect(self._update_actions)
        self.tree.itemDoubleClicked.connect(lambda *_: self._details())
        body.addWidget(self.tree, 1)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.commands = {}
        close_btn = button("退出软件", "primary", self)
        close_btn.setToolTip("像平时点 × 一样正常退出，会提醒保存文件")
        close_btn.clicked.connect(self._close)
        self.commands["close"] = close_btn
        actions.addWidget(close_btn)

        force_btn = button("强行关掉", "danger", self)
        force_btn.setToolTip("软件卡死不动时再用，未保存的内容可能丢失")
        force_btn.clicked.connect(self._force)
        self.commands["force"] = force_btn
        actions.addWidget(force_btn)

        self.more_button = button("更多", "secondary", self)
        self.more_menu = QMenu(self.more_button)
        self.commands["tree"] = self.more_menu.addAction("彻底关闭（连带后台）", self._tree)
        self.commands["protect"] = self.more_menu.addAction("防止误关", self._toggle_protection)
        self.more_menu.addSeparator()
        self.commands["folder"] = self.more_menu.addAction("打开软件位置", self._open_folder)
        self.commands["details"] = self.more_menu.addAction("查看详情", self._details)
        self.more_menu.addSeparator()
        self.more_menu.addAction("管理防误关名单…", self._manage_protection)
        self.more_button.setMenu(self.more_menu)
        actions.addWidget(self.more_button)

        actions.addStretch()
        actions.addWidget(label("正常关闭优先点「退出软件」，卡死再点「强行关掉」", "muted"))
        body.addLayout(actions)
        self.outcome = label("", "muted", wrap=True)
        body.addWidget(self.outcome)
        self._update_actions()

    def _set_scope(self, index: int):
        self.only_apps = index == 0
        self.tree.setColumnHidden(1, self.only_apps)
        self._filter()

    def set_theme(self, theme):
        self.fallback = icon("processes", theme.muted, 18)
        for item in self.store.values():
            row = item.data(0, UID)
            if row is not None:
                item.setIcon(0, self.pixmaps.get(row.path, self.fallback))

    def update_protection(self, protected):
        self.protected = protected
        self._update_actions()

    @staticmethod
    def _mac_bundle_path(path: str) -> str:
        """将 .app/Contents/MacOS/... 路径向上解析为 .app 应用包路径。"""
        parts = Path(path).parts
        for index in range(len(parts) - 1, 0, -1):
            if parts[index].endswith(".app"):
                return str(Path(*parts[:index + 1]))
        return path

    def _display_name(self, row) -> str:
        """优先返回系统本地化应用名（如 微信/飞书/访达/DeskFlow），否则回退进程名。"""
        label_name = self._app_labels.get(row.identity.pid)
        return label_name if label_name else row.name

    def _populate_mac_icons(self, groups):
        if self._icon_provider is None:
            return
        budget = 20
        ordered = sorted(
            groups,
            key=lambda item: (item.root.identity.pid in self._visible_pids, item.cpu or 0, item.rss or 0),
            reverse=True,
        )
        for group in ordered:
            if budget <= 0:
                break
            path = group.root.path
            if not path or path in self.pixmaps or path in self._icon_misses:
                continue
            target = self._mac_bundle_path(path)
            if not target.endswith(".app"):
                self._icon_misses.add(path)
                continue
            budget -= 1
            loaded = self._icon_provider.icon(QFileInfo(target))
            if not loaded.isNull():
                self.pixmaps[path] = loaded
            else:
                self._icon_misses.add(path)
        if len(self._icon_misses) > 512:
            self._icon_misses.clear()

    def render(self, groups, images, status):
        self.base_status = status
        self.state.setText(status)
        self._visible_pids, self._app_labels = _desktop_apps()
        for path, image in images.items():
            if path not in self.pixmaps:
                self.pixmaps[path] = QIcon(QPixmap.fromImage(image))
        self._populate_mac_icons(groups)
        if len(self.pixmaps) > 256:
            active_paths = {group.root.path for group in groups if group.root.path} | set(images)
            self.pixmaps = {path: icon_obj for path, icon_obj in self.pixmaps.items() if path in active_paths}

        next_top, active = {}, set()
        # 批量更新期间暂停排序与重绘，避免 600+ 后台项逐行触发上千次无效重排（Windows/macOS 共用）
        was_sorting = self.tree.isSortingEnabled()
        self.tree.setUpdatesEnabled(False)
        self.tree.setSortingEnabled(False)
        try:
            for group in groups:
                row = group.root
                key = ("root", row.identity)
                item = self.store.get(key)
                if item is None:
                    item = ProcessItem(self.tree)
                    self.store[key] = item
                next_top[key] = group
                active.add(key)
                grouped = len(group.members) > 1
                self._fill(item, row, group.cpu, group.rss, len(group.members) if grouped else 0)
                if grouped:
                    for leaf in group.members:
                        child_key = (row.identity, leaf.identity)
                        child = self.store.get(child_key)
                        if child is None:
                            child = ProcessItem(item)
                            self.store[child_key] = child
                        active.add(child_key)
                        self._fill(child, leaf, leaf.cpu, leaf.rss, 0)

            # Detach leaves before their parents so the keyed items stay coherent.
            removed = self.store.keys() - active
            for key in sorted(removed, key=lambda key: key[0] == "root"):
                item = self.store.pop(key)
                parent = item.parent()
                if parent is not None:
                    parent.removeChild(item)
                else:
                    self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(item))
            self.top = next_top
            self._filter()
        finally:
            self.tree.setSortingEnabled(was_sorting)
            self.tree.setUpdatesEnabled(True)
        self._update_actions()

    def _fill(self, item, row, cpu, rss, count):
        previous = item.data(0, UID)
        if previous is None or row.path != previous.path or (row.path in self.pixmaps and item.icon(0).cacheKey() != self.pixmaps[row.path].cacheKey()):
            item.setIcon(0, self.pixmaps.get(row.path, self.fallback))
        if row != previous:
            item.setData(0, UID, row)
            item.setToolTip(0, row.path)
        age = time.time() - row.identity.created if row.identity.created is not None else None
        display = self._display_name(row)
        values = (
            f"{display}  ·  {count} 个进程" if count else display,
            str(row.identity.pid), f"{cpu:.2f}%" if cpu is not None else "—",
            format_bytes(rss), format_duration(age), "合计" if count else STATES.get(row.status, "未知"),
        )
        for column, value in enumerate(values):
            if item.text(column) != value:
                item.setText(column, value)
        for column, number in ((1, row.identity.pid), (2, cpu), (3, rss), (4, int(age // 60) if age is not None else None)):
            raw = number if number is not None else -1
            if item.data(column, UID) != raw:
                item.setData(column, UID, raw)

    def _filter(self):
        term = self.search.text().strip().casefold()
        friendly_map = (
            {key: _group_is_friendly(group, self._visible_pids) for key, group in self.top.items()}
            if self.only_apps and not term else {}
        )
        apply_scope = bool(friendly_map) and any(friendly_map.values())
        visible_count = 0
        for key, group in self.top.items():
            item = self.store[key]
            if apply_scope and not friendly_map[key]:
                item.setHidden(True)
                continue
            if not term:
                item.setHidden(False)
                visible_count += 1
                for index in range(item.childCount()):
                    item.child(index).setHidden(False)
                continue
            matches = {
                row.identity for row in group.members
                if term in f"{self._display_name(row)} {row.name} {row.path} {row.identity.pid}".casefold()
            }
            hidden = not matches
            item.setHidden(hidden)
            if not hidden:
                visible_count += 1
            for index in range(item.childCount()):
                child = item.child(index)
                child.setHidden(child.data(0, UID).identity not in matches)
            if matches and item.childCount():
                item.setExpanded(True)
        if self.top and apply_scope:
            self.state.setText(f"{visible_count} 个打开的软件  ·  {self.base_status}")
        else:
            self.state.setText(self.base_status)
        self._update_actions()

    def _selected(self):
        item = self.tree.currentItem()
        return item.data(0, UID) if item is not None and not item.isHidden() else None

    def _update_actions(self, *_):
        row = self._selected()
        min_pid = 4 if sys.platform == "win32" else 1
        permitted = bool(row and row.identity.pid > min_pid and row.identity.created is not None and not self.pending)
        protected = bool(row and path_key(row.path) in self.protected)
        for action in ("close", "force", "tree"):
            self.commands[action].setEnabled(permitted and not protected)
        self.commands["details"].setEnabled(row is not None)
        self.commands["folder"].setEnabled(bool(row and row.path))
        self.commands["protect"].setEnabled(bool(row and row.path and not self.pending))
        self.commands["protect"].setText("取消防误关" if protected else "防止误关")

    def _details(self):
        row = self._selected()
        if row is None:
            return
        age = time.time() - row.identity.created if row.identity.created is not None else None
        cpu = f"{row.cpu:.2f}%" if row.cpu is not None else "—"
        display = self._display_name(row)
        title = f"{display}（{row.name}）" if display != row.name else row.name
        message = (
            f"{title}\nPID  {row.identity.pid}\nCPU  {cpu}\n内存  {format_bytes(row.rss)}\n"
            f"状态  {STATES.get(row.status, '未知')}\n已运行  {format_duration(age)}\n"
            f"路径  {row.path or '不可读取'}"
        )
        self._message("进程详情", message)

    def _open_folder(self):
        row = self._selected()
        if not (row and row.path):
            return
        if sys.platform == "darwin":
            target = self._mac_bundle_path(row.path)
            try:
                subprocess.Popen(["/usr/bin/open", "-R", target])
                return
            except OSError:
                pass
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(row.path))):
            self.outcome.setText("无法打开程序所在文件夹。")

    def _toggle_protection(self):
        row = self._selected()
        if row and row.path:
            key = path_key(row.path)
            self.protection_change.emit(key, key not in self.protected)

    def _manage_protection(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("进程保护名单")
        dialog.resize(560, 260)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label("名单按可执行文件的完整路径匹配。", "muted"))
        paths = QListWidget(dialog)
        paths.addItems(self.protected)
        layout.addWidget(paths)
        actions = QHBoxLayout()
        remove = button("移除选中项", "secondary", dialog)
        remove.setEnabled(False)
        paths.currentTextChanged.connect(lambda path: remove.setEnabled(bool(path)))

        def remove_selected():
            item = paths.currentItem()
            if item is None:
                return
            path = item.text()
            self.protection_change.emit(path, False)
            if path not in self.protected:
                paths.takeItem(paths.row(item))

        remove.clicked.connect(remove_selected)
        actions.addWidget(remove)
        actions.addStretch()
        close = button("关闭", "secondary", dialog)
        close.clicked.connect(dialog.accept)
        actions.addWidget(close)
        layout.addLayout(actions)
        dialog.exec()

    def _send(self, operation, target):
        self.pending = True
        self.outcome.setText("正在校验并请求系统执行…")
        self._update_actions()
        self.request.emit(operation, target)

    def _close(self):
        row = self._selected()
        if row is not None:
            self._send("close", row.identity)

    def _force(self):
        row = self._selected()
        if row is not None and self._message(
            "确认强行关掉软件", f"{self._display_name(row)}\n\n软件将立即退出，未保存的内容可能丢失。如未卡死，建议先点「退出软件」。",
            confirm="强行关掉",
        ):
            self._send("force", row.identity)

    def _tree(self):
        row = self._selected()
        if row is not None:
            self._send("inspect", row.identity)

    def confirm_tree(self, plan):
        if not self.isVisible():
            self.complete("窗口已隐藏，请重新确认。")
            return
        pids = ", ".join(str(target.pid) for target in plan.targets)
        count = len(plan.targets)
        confirmed = self._message(
            "确认彻底关闭（连带后台）",
            f"将一并关闭该软件及其关联的 {count} 个后台任务，未保存的内容可能丢失。",
            confirm="彻底关闭", details=f"关联编号（PID）：{pids}",
        )
        if confirmed:
            self._send("tree", plan)
        else:
            self.complete("已取消操作。")

    def complete(self, outcome):
        self.pending = False
        self.outcome.setText(outcome)
        self._update_actions()

    def _message(self, title, text, *, confirm=None, details=None):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(text)
        if confirm:
            dialog.setIcon(QMessageBox.Icon.Warning)
            accepted = dialog.addButton(confirm, QMessageBox.ButtonRole.DestructiveRole)
            cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(cancel)
            dialog.setEscapeButton(cancel)
        else:
            accepted = dialog.addButton("关闭", QMessageBox.ButtonRole.AcceptRole)
        if details:
            # Full PID list is shown before confirmation, including unrelated executable names.
            dialog.setInformativeText(details)
        dialog.exec()
        return dialog.clickedButton() is accepted
