from random import randint
import sys

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QMenu, QProgressBar, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from app.core.settings import PET_SIZE_DEFAULT, PET_SIZE_MAX, PET_SIZE_MIN, PET_STYLES
from app.ui.components import SpinBox, button, card, divider, label
from app.ui.pet_art import ART_HEIGHT, ART_WIDTH, paint_mushroom, paint_seal, paint_sponge
from app.ui.pet_companion import PetBubble, PetCompanion
from app.ui.theme import LIGHT


WINDOW_FLAGS = (
    Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
)
EDGE_MARGIN = 6
SNAP_DISTANCE = 22


def fit_position(position: QPoint, size: QSize, area: QRect, *, snap=False) -> QPoint:
    def fit(value, low, high):
        high = max(low, high)
        value = max(low, min(value, high))
        if snap:
            if value - low <= SNAP_DISTANCE:
                return low
            if high - value <= SNAP_DISTANCE:
                return high
        return value

    return QPoint(
        fit(position.x(), area.left() + EDGE_MARGIN, area.right() + 1 - size.width() - EDGE_MARGIN),
        fit(position.y(), area.top() + EDGE_MARGIN, area.bottom() + 1 - size.height() - EDGE_MARGIN),
    )


class PetSizeDialog(QDialog):
    def __init__(self, pet, percent):
        super().__init__(pet, Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("调整桌宠大小")
        self.setFixedWidth(320)
        body = QVBoxLayout(self)
        body.setContentsMargins(16, 14, 16, 14)
        body.setSpacing(12)

        heading = QHBoxLayout()
        heading.addWidget(label("缩放比例", "cardTitle"))
        heading.addStretch()
        self.percent = SpinBox(self)
        self.percent.setAccessibleName("桌宠缩放比例")
        self.percent.setRange(PET_SIZE_MIN, PET_SIZE_MAX)
        self.percent.setSuffix("%")
        self.percent.setValue(percent)
        heading.addWidget(self.percent)
        body.addLayout(heading)

        self.slider = QSlider(Qt.Orientation.Horizontal, self)
        self.slider.setAccessibleName("调整桌宠大小")
        self.slider.setRange(PET_SIZE_MIN, PET_SIZE_MAX)
        self.slider.setValue(percent)
        self.slider.valueChanged.connect(self.percent.setValue)
        self.percent.valueChanged.connect(self.slider.setValue)
        body.addWidget(self.slider)
        ends = QHBoxLayout()
        ends.addWidget(label(f"{PET_SIZE_MIN}%", "muted"))
        ends.addStretch()
        ends.addWidget(label(f"{PET_SIZE_MAX}%", "muted"))
        body.addLayout(ends)

        controls = QHBoxLayout()
        reset = button("恢复默认", "secondary", self)
        reset.clicked.connect(lambda: self.slider.setValue(PET_SIZE_DEFAULT))
        controls.addWidget(reset)
        controls.addStretch()
        cancel = button("取消", "secondary", self)
        cancel.clicked.connect(self.reject)
        controls.addWidget(cancel)
        save = button("保存", "primary", self)
        save.setDefault(True)
        save.clicked.connect(self.accept)
        controls.addWidget(save)
        body.addLayout(controls)
        self.slider.setFocus()


class PetPanel(QWidget):
    visibility_changed = Signal()
    search_requested = Signal()
    capture_requested = Signal()
    sticky_requested = Signal()
    pomodoro_focus_requested = Signal(int)
    pomodoro_break_requested = Signal(int)
    pomodoro_pause_requested = Signal()
    pomodoro_stop_requested = Signal()
    task_requested = Signal(int)
    website_requested = Signal(int)
    process_requested = Signal(int)
    content_resized = Signal()
    open_workbench = Signal()
    open_monitor = Signal()

    def __init__(self):
        super().__init__(None, WINDOW_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        if sys.platform == "darwin":
            # 防止切换到其他应用时 macOS 自动隐藏 Tool 类型的悬浮面板
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.theme = LIGHT
        self.setWindowTitle("桌宠 · DeskFlow")
        self.setFixedWidth(308)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, contents = card(self, margin=16, spacing=10, role="petCard")
        outer.addWidget(frame)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.heading = label("", "section")
        header.addWidget(self.heading)
        self.status = label("等待采样", "muted")
        self.status.setAccessibleName("性能采集状态")
        header.addWidget(self.status)
        header.addStretch()
        close = button("×", "petClose", frame)
        close.setAccessibleName("收起桌宠面板")
        close.clicked.connect(self.hide)
        header.addWidget(close)
        contents.addLayout(header)

        stats = QHBoxLayout()
        stats.setSpacing(8)
        self.cpu, self.cpu_bar = self._metric(stats, "CPU 使用率", frame)
        self.memory, self.memory_bar = self._metric(stats, "内存使用率", frame)
        contents.addLayout(stats)

        # 轻量番茄专注条
        pomo_box, pomo_col = card(frame, margin=9, spacing=6, role="subtleCard")
        pomo_row = QHBoxLayout()
        pomo_row.setSpacing(6)
        self.pomo_label = label("番茄专注 · 今日 0 个", "muted", parent=pomo_box)
        pomo_row.addWidget(self.pomo_label, 1)
        self.pomo_focus_btn = button("25分", "quiet", pomo_box)
        self.pomo_focus_btn.setToolTip("开始 25 分钟专注番茄钟")
        self.pomo_focus_btn.clicked.connect(lambda: self.pomodoro_focus_requested.emit(25))
        pomo_row.addWidget(self.pomo_focus_btn)
        self.pomo_break_btn = button("5分休", "quiet", pomo_box)
        self.pomo_break_btn.setToolTip("开始 5 分钟短休息")
        self.pomo_break_btn.clicked.connect(lambda: self.pomodoro_break_requested.emit(5))
        pomo_row.addWidget(self.pomo_break_btn)
        self.pomo_pause_btn = button("暂停", "quiet", pomo_box)
        self.pomo_pause_btn.clicked.connect(self.pomodoro_pause_requested.emit)
        self.pomo_pause_btn.hide()
        pomo_row.addWidget(self.pomo_pause_btn)
        self.pomo_stop_btn = button("结束", "quiet", pomo_box)
        self.pomo_stop_btn.clicked.connect(self.pomodoro_stop_requested.emit)
        self.pomo_stop_btn.hide()
        pomo_row.addWidget(self.pomo_stop_btn)
        pomo_col.addLayout(pomo_row)
        contents.addWidget(pomo_box)

        contents.addWidget(divider(frame))
        self.today = label("今日待办 —", "muted")
        contents.addWidget(self.today)
        self.task_rows = self._quick_rows(contents, self.task_requested, 2)
        self.website_rows = self._quick_rows(contents, self.website_requested, 1)
        self.process_title = label("最占性能的软件", "muted")
        self.process_title.hide()
        contents.addWidget(self.process_title)
        self.process_rows = self._quick_rows(contents, self.process_requested, 5)

        contents.addWidget(divider(frame))
        actions = QHBoxLayout()
        actions.setSpacing(8)
        monitor = button("系统监控", "secondary", frame)
        monitor.clicked.connect(self.open_monitor)
        workbench = button("打开工作台", "primary", frame)
        workbench.clicked.connect(self.open_workbench)
        actions.addWidget(monitor)
        actions.addWidget(workbench)
        contents.addLayout(actions)
        capture_tools = QHBoxLayout()
        capture_tools.setSpacing(6)
        capture = button("快速记一笔", "secondary", frame)
        capture.clicked.connect(self.capture_requested.emit)
        capture_tools.addWidget(capture)
        sticky = button("贴便利贴", "secondary", frame)
        sticky.setToolTip("直接在桌面贴一张可打字的彩色便利贴")
        sticky.clicked.connect(self.sticky_requested.emit)
        capture_tools.addWidget(sticky)
        search = button("搜索", "secondary", frame)
        search.setToolTip("打开全局搜索")
        search.clicked.connect(self.search_requested.emit)
        capture_tools.addWidget(search)
        contents.addLayout(capture_tools)

    def render_pomodoro(self, phase: str, remaining: int, paused: bool, done_today: int) -> None:
        running = phase != "idle"
        self.pomo_focus_btn.setVisible(not running)
        self.pomo_break_btn.setVisible(not running)
        self.pomo_pause_btn.setVisible(running)
        self.pomo_stop_btn.setVisible(running)
        if not running:
            self.pomo_label.setText(f"番茄专注 · 今日 {done_today} 个")
            return
        clock = PetCompanion.format_clock(remaining)
        tag = "专注中" if phase == "focus" else "休息中"
        state = "（已暂停）" if paused else ""
        self.pomo_label.setText(f"{tag}  {clock}{state}")
        self.pomo_pause_btn.setText("继续" if paused else "暂停")

    def _quick_rows(self, layout, signal, count):
        controls = []
        for _ in range(count):
            control = button("", "quietEntry", self)
            control.clicked.connect(lambda _checked=False, entry=control: signal.emit(entry.property("target")))
            control.hide()
            controls.append(control)
            layout.addWidget(control)
        return controls

    def _set_quick_rows(self, controls, rows):
        changed = False
        for index, control in enumerate(controls):
            changed |= control.isHidden() == (index < len(rows))
            if index >= len(rows):
                control.hide()
                continue
            identifier, title = rows[index]
            display = title if len(title) <= 24 else title[:23] + "…"
            control.setText(display.replace("&", "&&"))
            control.setToolTip(title)
            control.setProperty("target", identifier)
            control.show()
        if changed and self.isVisible():
            self.adjustSize()
            self.content_resized.emit()

    def set_workspace(self, today, count, websites):
        self.today.setText(f"今日待办  {count} 项")
        self._set_quick_rows(self.task_rows, [(row['id'], row['title']) for row in today])
        self._set_quick_rows(self.website_rows, [(row['id'], f"打开 {row['title']}") for row in websites])

    def set_processes(self, groups):
        ranked = sorted((group for group in groups if group.cpu is not None), key=lambda group: group.cpu, reverse=True)
        self.process_title.setVisible(bool(ranked))
        self._set_quick_rows(self.process_rows, [
            (group.root.identity.pid, f"{group.root.name}  {group.cpu:.1f}%") for group in ranked[:5]
        ])

    def showEvent(self, event):
        super().showEvent(event)
        self.visibility_changed.emit()

    def hideEvent(self, event):
        super().hideEvent(event)
        self.visibility_changed.emit()

    @staticmethod
    def _metric(stats, title, parent):
        box, column = card(parent, margin=10, spacing=4, role="subtleCard")
        column.addWidget(label(title, "muted", parent=box))
        value = label("—", "petValue", parent=box)
        value.setAccessibleName(title)
        column.addWidget(value)
        bar = QProgressBar(box)
        bar.setProperty("role", "mini")
        bar.setRange(0, 100)
        bar.setTextVisible(False)
        bar.setValue(0)
        column.addWidget(bar)
        stats.addWidget(box, 1)
        return value, bar

    def _update_bar(self, bar: QProgressBar, percent: float | None):
        if percent is None:
            bar.setValue(0)
            return
        clamped = max(0, min(100, int(round(percent))))
        bar.setValue(clamped)
        color = self.theme.danger if clamped >= 85 else (self.theme.warn if clamped >= 65 else self.theme.accent)
        bar.setStyleSheet(
            f"QProgressBar {{ background: {self.theme.pill_bg}; border: 0; border-radius: 3px; "
            f"max-height: 5px; min-height: 5px; }}"
            f"QProgressBar::chunk {{ background: {color}; border-radius: 3px; }}"
        )

    def render(self, sample, status):
        for element, text in (
            (self.status, status),
            (self.cpu, f"{sample.cpu:.1f}%" if sample is not None and sample.cpu is not None else "—"),
            (self.memory, f"{sample.memory:.1f}%" if sample is not None else "—"),
        ):
            if element.text() != text:
                element.setText(text)
        self._update_bar(self.cpu_bar, sample.cpu if sample is not None else None)
        self._update_bar(self.memory_bar, sample.memory if sample is not None else None)


class DesktopPet(QWidget):
    open_workbench = Signal()
    open_monitor = Signal()
    hide_requested = Signal()
    position_changed = Signal(QPoint)
    size_requested = Signal()
    style_requested = Signal(str)
    sticky_requested = Signal(object)
    reminder_toggled = Signal(str, bool)
    notify_requested = Signal(str, str)

    def __init__(self):
        super().__init__(None, WINDOW_FLAGS)
        self.setWindowTitle("DeskFlow 桌宠")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        if sys.platform == "darwin":
            # 防止切换到其他应用时 macOS 自动隐藏桌宠
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.panel = PetPanel()
        self.bubble = PetBubble()
        self.companion = PetCompanion(self)
        self.companion.pomodoro_changed.connect(self._on_pomodoro_changed)
        self.companion.speak_requested.connect(lambda text, ms: self.bubble.say(self, text, duration_ms=ms))
        self.companion.notify_requested.connect(self.notify_requested.emit)
        self.panel.open_workbench.connect(self.open_workbench)
        self.panel.open_monitor.connect(self.open_monitor)
        self.panel.sticky_requested.connect(lambda: (self.panel.hide(), self.sticky_requested.emit(self.pos() - QPoint(310, 120))))
        self.panel.pomodoro_focus_requested.connect(self.companion.start_focus)
        self.panel.pomodoro_break_requested.connect(self.companion.start_break)
        self.panel.pomodoro_pause_requested.connect(self.companion.toggle_pause)
        self.panel.pomodoro_stop_requested.connect(self.companion.stop_timer)
        self.panel.content_resized.connect(self._place_panel)

        self.menu = QMenu(self)
        self.menu.addAction("打开工作台", self.open_workbench.emit)
        self.menu.addAction("贴一张便利贴", lambda: self.sticky_requested.emit(self.pos() - QPoint(310, 120)))
        self.menu.addSeparator()
        pomo_menu = self.menu.addMenu("专注番茄钟")
        pomo_menu.addAction("开始专注（25 分钟）", lambda: self.companion.start_focus(25))
        pomo_menu.addAction("短专注（15 分钟）", lambda: self.companion.start_focus(15))
        pomo_menu.addAction("短休息（5 分钟）", lambda: self.companion.start_break(5))
        pomo_menu.addSeparator()
        self.pomo_pause_action = pomo_menu.addAction("暂停 / 继续", self.companion.toggle_pause)
        self.pomo_stop_action = pomo_menu.addAction("结束番茄钟", self.companion.stop_timer)
        self.pomo_pause_action.setEnabled(False)
        self.pomo_stop_action.setEnabled(False)

        care_menu = self.menu.addMenu("健康小提醒")
        self.water_action = care_menu.addAction("喝水提醒")
        self.water_action.setCheckable(True)
        self.water_action.triggered.connect(lambda checked: self.reminder_toggled.emit("water", checked))
        self.eye_action = care_menu.addAction("护眼提醒")
        self.eye_action.setCheckable(True)
        self.eye_action.triggered.connect(lambda checked: self.reminder_toggled.emit("eye", checked))
        care_menu.addSeparator()
        care_menu.addAction("戳一下打招呼", self.companion.greet)

        self.menu.addSeparator()
        self.menu.addAction("调整大小…", self.size_requested.emit)
        styles = self.menu.addMenu("换造型")
        group = QActionGroup(styles)
        group.setExclusive(True)
        self.style_actions = {}
        for key, title in PET_STYLES.items():
            action = styles.addAction(title)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked=False, selected=key: self.style_requested.emit(selected))
            group.addAction(action)
            self.style_actions[key] = action
        self.menu.addAction("隐藏桌宠", self.hide_requested.emit)
        self.press_point = None
        self.press_position = QPoint()
        self.dragging = False
        self.initialized = False
        self.dark = False
        self.appearance = None
        self.blinking = False
        self.blink = QTimer(self, singleShot=True)
        self.blink.timeout.connect(self._blink)

        app = QApplication.instance()
        app.screenRemoved.connect(self._reposition)
        app.screenAdded.connect(self._screen_added)
        for screen in app.screens():
            screen.availableGeometryChanged.connect(self._reposition)
        app.primaryScreenChanged.connect(self._reposition)

    def apply_preferences(self, settings):
        self.set_appearance(settings.pet_style)
        self.water_action.setChecked(settings.water_reminder)
        self.water_action.setText(f"喝水提醒（每 {settings.water_interval} 分钟）")
        self.eye_action.setChecked(settings.eye_reminder)
        self.eye_action.setText(f"护眼提醒（每 {settings.eye_interval} 分钟）")
        self.companion.configure_reminders(
            water_on=settings.water_reminder,
            water_min=settings.water_interval,
            eye_on=settings.eye_reminder,
            eye_min=settings.eye_interval,
        )
        size = self._size_at(settings.pet_size)
        size_changed = size != self.size()
        if size_changed:
            self.setFixedSize(size)
        opacity = settings.pet_opacity / 100
        if self.windowOpacity() != opacity:
            self.setWindowOpacity(opacity)
        if not self.initialized or size_changed:
            target = QPoint(*settings.pet_position) if settings.pet_position else None
            if target is None and self.initialized:
                target = self.pos()
            self._place(target)
            self.initialized = True

    def set_appearance(self, appearance):
        self.style_actions[appearance].setChecked(True)
        if self.appearance == appearance:
            return
        self.appearance = appearance
        self.companion.set_appearance(appearance)
        names = {"mushroom": "小红菇", "seal": "糯糯", "sponge": "泡泡宝"}
        name = names.get(appearance, "小红菇")
        self.panel.heading.setText(name)
        self.panel.setWindowTitle(f"{name} · DeskFlow")
        self.setAccessibleName(f"{name}。拖动移动，点击打开面板。")
        self.setToolTip(f"{name} · 拖动移动，点击打开面板")
        self.update()

    @staticmethod
    def _size_at(percent):
        return QSize(ART_WIDTH * percent // 100, ART_HEIGHT * percent // 100)

    def resized_geometry(self, percent, reference=None):
        if reference is None:
            reference = self.geometry()
        size = self._size_at(percent)
        screen = QGuiApplication.screenAt(reference.center()) or self.screen()
        if screen is None:
            return QRect(reference.topLeft(), size)

        area = screen.availableGeometry()
        target = reference.topLeft()
        # Keep the right and bottom margins when resizing next to a screen edge.
        if area.right() - reference.right() <= SNAP_DISTANCE + EDGE_MARGIN:
            target.setX(reference.right() + 1 - size.width())
        if area.bottom() - reference.bottom() <= SNAP_DISTANCE + EDGE_MARGIN:
            target.setY(reference.bottom() + 1 - size.height())
        return QRect(fit_position(target, size, area), size)

    def choose_size(self, percent):
        self.panel.hide()
        original = QRect(self.geometry())
        dialog = PetSizeDialog(self, percent)
        dialog.adjustSize()
        screen = QGuiApplication.screenAt(original.center()) or self.screen()
        if screen is not None:
            area = screen.availableGeometry()
            bounds = original.united(self.resized_geometry(PET_SIZE_MAX, original))
            x = bounds.left() - dialog.width() - 12
            if x < area.left():
                x = bounds.right() + 12
            target = QPoint(x, original.center().y() - dialog.height() // 2)
            dialog.move(fit_position(target, dialog.size(), area))

        def preview(value):
            geometry = self.resized_geometry(value, original)
            self.setFixedSize(geometry.size())
            self.move(geometry.topLeft())

        dialog.slider.valueChanged.connect(preview)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected = dialog.slider.value()
        dialog.deleteLater()
        self.setFixedSize(original.size())
        self._place(original.topLeft())
        return selected if accepted else None

    def _place(self, target=None):
        screen = QGuiApplication.screenAt(target + self.rect().center()) if target is not None else None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
            if screen is None:
                return
            area = screen.availableGeometry()
            target = QPoint(area.right() - self.width() - 22, area.bottom() - self.height() - 13)
        self.move(fit_position(target, self.size(), screen.availableGeometry()))
        if self.panel.isVisible():
            self._place_panel()
        if self.bubble.isVisible():
            self.bubble.reposition()

    def _screen_added(self, screen):
        screen.availableGeometryChanged.connect(self._reposition)
        self._reposition(screen)

    def _reposition(self, _change):
        if self.initialized and not self.dragging:
            self._place(self.pos())

    def _blink(self):
        if not self.isVisible():
            return
        self.blinking = not self.blinking
        self.update()
        self.blink.start(145 if self.blinking else randint(3300, 6800))

    def _on_pomodoro_changed(self, phase: str, remaining: int, paused: bool, done_today: int) -> None:
        self.panel.render_pomodoro(phase, remaining, paused, done_today)
        running = phase != "idle"
        self.pomo_pause_action.setEnabled(running)
        self.pomo_stop_action.setEnabled(running)
        self.pomo_pause_action.setText("继续番茄钟" if paused else "暂停番茄钟")
        names = {"mushroom": "小红菇", "seal": "糯糯", "sponge": "泡泡宝"}
        name = names.get(self.appearance, "小红菇")
        if running:
            tag = "专注中" if phase == "focus" else "休息中"
            self.setToolTip(f"{name} · {tag} {PetCompanion.format_clock(remaining)}")
        else:
            self.setToolTip(f"{name} · 拖动移动，点击打开面板")

    def set_theme(self, theme):
        self.panel.theme = theme
        self.panel.update()
        self.bubble.apply_theme(theme)

    def set_dark(self, dark):
        self.dark = dark
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.blink.start(randint(3000, 5300))

    def hideEvent(self, event):
        self.blink.stop()
        self.blinking = False
        self.panel.hide()
        self.bubble.hide()
        self.menu.hide()
        super().hideEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.scale(self.width() / ART_WIDTH, self.height() / ART_HEIGHT)
        if self.appearance == "mushroom":
            paint_mushroom(painter, blinking=self.blinking, hovering=self.underMouse())
        elif self.appearance == "sponge":
            paint_sponge(painter, blinking=self.blinking, hovering=self.underMouse(), dark=self.dark)
        else:
            paint_seal(painter, blinking=self.blinking, hovering=self.underMouse(), dark=self.dark)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.press_point = event.globalPosition().toPoint()
            self.press_position = self.pos()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.press_point is None:
            return
        delta = event.globalPosition().toPoint() - self.press_point
        if not self.dragging and delta.manhattanLength() >= QApplication.startDragDistance():
            self.dragging = True
            self.panel.hide()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if self.dragging:
            self.move(self.press_position + delta)
            if self.bubble.isVisible():
                self.bubble.reposition()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.press_point is None:
            return super().mouseReleaseEvent(event)
        dragging = self.dragging
        self.press_point = None
        self.dragging = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        if dragging:
            screen = QGuiApplication.screenAt(event.globalPosition().toPoint()) or self.screen()
            if screen is not None:
                self.move(fit_position(self.pos(), self.size(), screen.availableGeometry(), snap=True))
            self.position_changed.emit(self.pos())
        else:
            self.toggle_panel()
        event.accept()

    def contextMenuEvent(self, event):
        self.panel.hide()
        self.menu.popup(event.globalPos())
        event.accept()

    def toggle_panel(self):
        if self.panel.isVisible():
            self.panel.hide()
            return
        self.panel.adjustSize()
        self._place_panel()
        self.panel.show()
        self.panel.raise_()

    def _place_panel(self):
        screen = QGuiApplication.screenAt(self.geometry().center()) or self.screen()
        if screen is None:
            return
        area = screen.availableGeometry()
        y = self.y() - self.panel.height() - 4
        if y < area.top():
            y = self.geometry().bottom() + 4
        x = self.geometry().center().x() - self.panel.width() // 2
        self.panel.move(fit_position(QPoint(x, y), self.panel.size(), area))

    def dispose(self):
        self.companion.stop_all()
        self.hide()
        self.bubble.deleteLater()
        self.panel.deleteLater()
        self.deleteLater()
