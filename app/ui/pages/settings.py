from dataclasses import replace
from pathlib import Path
import sys

from PySide6.QtCore import QSignalBlocker, QTimer, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFormLayout, QGridLayout, QHBoxLayout, QKeySequenceEdit,
    QLabel, QSpinBox, QVBoxLayout, QWidget,
)

from app.core.settings import (
    HOTKEY_ACTIONS, PAGES, PET_SIZE_MAX, PET_SIZE_MIN, PET_STYLES,
    SKIN_OPTIONS, THEME_OPTIONS, Settings,
)
from app.ui.components import ComboBox, SpinBox, button, card, label
from app.ui.skin_art import SkinThumb
from app.ui.theme import SKINS


class SettingsPage(QWidget):
    save_requested = Signal(Settings)
    skin_selected = Signal(str)
    open_data_requested = Signal()
    workspace_transfer_requested = Signal(str)
    full_backup_requested = Signal(str)
    vault_requested = Signal(str)

    def __init__(self, settings: Settings, data_root: Path, parent=None):
        super().__init__(parent)
        self.saved = settings
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(16)

        appearance, appearance_layout = card(self, margin=20, spacing=12)
        appearance_layout.addWidget(label("外观与皮肤", "section"))
        self.theme = self._combo(THEME_OPTIONS, settings.theme, appearance)
        # 保留隐藏的皮肤下拉框与 3 张主题大卡双向同步，兼容既有测试与外部调用
        self.skin = self._combo(SKIN_OPTIONS, settings.skin, appearance)
        self.skin.hide()
        form = self._form()
        form.addRow("明暗模式", self.theme)
        appearance_layout.addLayout(form)

        # 3 张带真实迷你场景缩略图的主题卡（点击立即切换并保存）
        skin_grid = QGridLayout()
        skin_grid.setSpacing(10)
        self.skin_group = QButtonGroup(appearance)
        self.skin_group.setExclusive(True)
        self.skin_cards = {}
        skin_briefs = {
            "paper": ("暖纸手账", "简约基础 · 纯净耐看"),
            "mushroom": ("森林小红菇", "全站红菇插画 · 雏菊草地"),
            "sponge": ("海绵海底", "菠萝屋 · 粉海星 · 满屏泡泡"),
        }
        for idx, skin_key in enumerate(SKIN_OPTIONS):
            name, brief = skin_briefs[skin_key]
            btn = button("", "skinCard", appearance)
            btn.setCheckable(True)
            btn.setChecked(skin_key == settings.skin)
            btn.setFixedHeight(132)
            col = QVBoxLayout(btn)
            col.setContentsMargins(10, 10, 10, 10)
            col.setSpacing(6)
            col.addWidget(SkinThumb(skin_key, SKINS[skin_key]["light"], btn))
            t_lbl = label(name, "cardTitle", parent=btn)
            b_lbl = label(brief, "muted", parent=btn)
            t_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            b_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            col.addWidget(t_lbl)
            col.addWidget(b_lbl)
            col.addStretch()
            btn.clicked.connect(lambda _checked=False, selected=skin_key: self._pick_skin(selected))
            self.skin_group.addButton(btn)
            self.skin_cards[skin_key] = btn
            skin_grid.addWidget(btn, 0, idx)
            skin_grid.setColumnStretch(idx, 1)
        appearance_layout.addLayout(skin_grid)
        appearance_layout.addWidget(
            label("切换「森林小红菇」或「海绵海底」会自动搭配对应桌宠，也可在桌宠右键菜单随时单独更换。", "muted", wrap=True)
        )
        self.skin.currentIndexChanged.connect(self._on_skin_combo)
        body.addWidget(appearance)

        pet, pet_layout = card(self, margin=20, spacing=12)
        pet_layout.addWidget(label("桌宠", "section"))
        self.pet_visible = QCheckBox("在桌面显示桌宠", pet)
        self.pet_visible.setChecked(settings.pet_visible)
        pet_layout.addWidget(self.pet_visible)
        self.pet_style = self._combo(PET_STYLES, settings.pet_style, pet)
        self.pet_size = self._spin(PET_SIZE_MIN, PET_SIZE_MAX, settings.pet_size, "%", pet)
        self.pet_opacity = self._spin(55, 100, settings.pet_opacity, "%", pet)
        pet_form = self._form()
        pet_form.addRow("造型", self.pet_style)
        pet_form.addRow("大小", self.pet_size)
        pet_form.addRow("不透明度", self.pet_opacity)
        pet_layout.addLayout(pet_form)

        # 喝水 / 护眼健康小提醒（由桌宠冒泡提醒，也可在桌宠右键快速开关）
        care_water = QHBoxLayout()
        care_water.setSpacing(8)
        self.water_reminder = QCheckBox("桌宠定时提醒喝水，每", pet)
        self.water_reminder.setChecked(settings.water_reminder)
        self.water_interval = self._spin(15, 180, settings.water_interval, " 分钟", pet)
        care_water.addWidget(self.water_reminder)
        care_water.addWidget(self.water_interval)
        care_water.addStretch()
        pet_layout.addLayout(care_water)

        care_eye = QHBoxLayout()
        care_eye.setSpacing(8)
        self.eye_reminder = QCheckBox("桌宠定时提醒护眼，每", pet)
        self.eye_reminder.setChecked(settings.eye_reminder)
        self.eye_interval = self._spin(15, 180, settings.eye_interval, " 分钟", pet)
        care_eye.addWidget(self.eye_reminder)
        care_eye.addWidget(self.eye_interval)
        care_eye.addStretch()
        pet_layout.addLayout(care_eye)

        body.addWidget(pet)
        self.pet_visible.toggled.connect(self._clear_status)
        self.pet_style.currentIndexChanged.connect(self._clear_status)
        self.pet_size.valueChanged.connect(self._clear_status)
        self.pet_opacity.valueChanged.connect(self._clear_status)
        self.water_reminder.toggled.connect(self._clear_status)
        self.water_interval.valueChanged.connect(self._clear_status)
        self.eye_reminder.toggled.connect(self._clear_status)
        self.eye_interval.valueChanged.connect(self._clear_status)

        general, general_layout = card(self, margin=20, spacing=12)
        general_layout.addWidget(label("通用", "section"))
        self.startup = self._combo(PAGES, settings.startup_page, general)
        form = self._form()
        form.addRow("默认启动页面", self.startup)
        general_layout.addLayout(form)
        tray_name = "菜单栏（系统托盘）" if sys.platform == "darwin" else "系统托盘"
        autostart_label = (
            "登录 macOS 后在菜单栏启动" if sys.platform == "darwin"
            else ("登录 Windows 后在托盘启动" if sys.platform == "win32" else "登录后在托盘启动")
        )
        self.close_to_tray = QCheckBox(f"关闭主窗口时隐藏到{tray_name}", general)
        self.close_to_tray.setChecked(settings.close_to_tray)
        general_layout.addWidget(self.close_to_tray)
        general_layout.addWidget(label(f"{tray_name}不可用时，关闭窗口会退出应用。", "muted"))
        self.autostart = QCheckBox(autostart_label, general)
        self.autostart.setChecked(settings.autostart)
        self.autostart.toggled.connect(self._clear_status)
        general_layout.addWidget(self.autostart)
        body.addWidget(general)

        # 将低频专业参数折叠进「高级设置」，让设置首屏更清爽
        self.advanced_toggle = button("高级设置（快捷键、刷新频率、安全时长） ▸", "ghost", self)
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setChecked(False)
        self.advanced_toggle.setStyleSheet("text-align: left; font-weight: 600; padding: 6px 4px;")
        body.addWidget(self.advanced_toggle)

        self.advanced_box = QWidget(self)
        adv_layout = QVBoxLayout(self.advanced_box)
        adv_layout.setContentsMargins(0, 0, 0, 0)
        adv_layout.setSpacing(14)

        keyboard, keyboard_layout = card(self.advanced_box, margin=20, spacing=12)
        keyboard_layout.addWidget(label("全局快捷键", "section"))
        keyboard_layout.addWidget(label("点击输入框后按下组合键，清除输入框可关闭对应快捷键。", "muted", wrap=True))
        keyboard_form = self._form()
        self.hotkey_editors = {}
        for name, shortcut in settings.hotkeys:
            editor = QKeySequenceEdit(QKeySequence.fromString(shortcut, QKeySequence.SequenceFormat.PortableText))
            editor.setMaximumSequenceLength(1)
            editor.setClearButtonEnabled(True)
            editor.setAccessibleName(HOTKEY_ACTIONS[name])
            editor.keySequenceChanged.connect(self._clear_status)
            self.hotkey_editors[name] = editor
            keyboard_form.addRow(HOTKEY_ACTIONS[name], editor)
        keyboard_layout.addLayout(keyboard_form)
        self.hotkey_status = label("", "muted", wrap=True)
        keyboard_layout.addWidget(self.hotkey_status)
        adv_layout.addWidget(keyboard)

        performance, performance_layout = card(self.advanced_box, margin=20, spacing=12)
        performance_layout.addWidget(label("性能采集", "section"))
        perf_form = self._form()
        self.system_interval = self._spin(1, 15, settings.system_interval, " 秒", performance)
        self.process_interval = self._spin(3, 30, settings.process_interval, " 秒", performance)
        self.cpu_threshold = self._spin(50, 100, settings.cpu_threshold, "%", performance)
        self.alert_duration = self._spin(5, 300, settings.alert_duration, " 秒", performance)
        self.monitor_paused = QCheckBox("暂停性能采集", performance)
        self.monitor_paused.setChecked(settings.monitor_paused)
        self.hidden_sampling = QCheckBox("隐藏或最小化时低频采集，暂停进程扫描", performance)
        self.hidden_sampling.setChecked(settings.hidden_sampling)
        self.cpu_alert = QCheckBox("启用持续高 CPU 占用提醒", performance)
        self.cpu_alert.setChecked(settings.cpu_alert)
        for title, control in (
            ("系统刷新间隔", self.system_interval), ("进程刷新间隔", self.process_interval),
            ("CPU 提醒阈值", self.cpu_threshold), ("提醒持续时间", self.alert_duration),
        ):
            perf_form.addRow(title, control)
            control.valueChanged.connect(self._clear_status)
        performance_layout.addLayout(perf_form)
        for check in (self.monitor_paused, self.hidden_sampling, self.cpu_alert):
            check.toggled.connect(self._clear_status)
            performance_layout.addWidget(check)
        adv_layout.addWidget(performance)

        security, security_layout = card(self.advanced_box, margin=20, spacing=12)
        security_layout.addWidget(label("保险库安全", "section"))
        self.vault_lock_minutes = self._spin(1, 120, settings.vault_lock_minutes, " 分钟", security)
        self.vault_clip_seconds = self._spin(5, 120, settings.vault_clip_seconds, " 秒", security)
        security_form = self._form()
        security_form.addRow("空闲自动锁定", self.vault_lock_minutes)
        security_form.addRow("剪贴板清除时间", self.vault_clip_seconds)
        security_layout.addLayout(security_form)
        self.vault_lock_minutes.valueChanged.connect(self._clear_status)
        self.vault_clip_seconds.valueChanged.connect(self._clear_status)
        security_actions = QHBoxLayout()
        for title, key in (("打开保险库", "open"), ("锁定", "lock"),
                           ("修改主密码", "rotate"), ("导出加密备份", "export")):
            control = button(title, "secondary", security)
            control.clicked.connect(lambda _checked=False, operation=key: self.vault_requested.emit(operation))
            security_actions.addWidget(control)
        security_actions.addStretch()
        security_layout.addLayout(security_actions)
        adv_layout.addWidget(security)
        self.advanced_box.hide()
        self.advanced_toggle.toggled.connect(self._toggle_advanced)
        body.addWidget(self.advanced_box)

        local, local_layout = card(self, margin=20, spacing=12)
        local_layout.addWidget(label("本地数据目录", "section"))
        path = label(str(data_root), "muted", wrap=True)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        directory = QHBoxLayout()
        directory.addWidget(path, 1)
        open_data = button("打开文件夹", "secondary", local)
        open_data.clicked.connect(self.open_data_requested)
        directory.addWidget(open_data)
        local_layout.addLayout(directory)
        local_layout.addWidget(label(
            "推荐：一键整包备份会一次打包备忘录、待办、快捷导航、常用语、桌面便利贴、皮肤偏好和加密保险库（密码仍保持加密，Windows / Mac 通用）。",
            "muted", wrap=True,
        ))
        full_row = QHBoxLayout()
        full_row.setSpacing(8)
        full_export = button("一键整包备份", "primary", local)
        full_export.clicked.connect(lambda: self.full_backup_requested.emit("export"))
        full_restore = button("从整包恢复", "secondary", local)
        full_restore.clicked.connect(lambda: self.full_backup_requested.emit("restore"))
        full_row.addWidget(full_export)
        full_row.addWidget(full_restore)
        full_row.addStretch()
        local_layout.addLayout(full_row)

        local_layout.addWidget(label("或仅单独备份普通工作区（备忘录、待办和快捷导航）：", "muted", wrap=True))
        transfers = QHBoxLayout()
        for title, key in (("导出备份", "export"), ("合并导入", "merge"), ("恢复备份", "restore")):
            control = button(title, "ghost", local)
            control.clicked.connect(lambda _checked=False, operation=key: self.workspace_transfer_requested.emit(operation))
            transfers.addWidget(control)
        transfers.addStretch()
        local_layout.addLayout(transfers)
        body.addWidget(local)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.status = label("", "muted", wrap=True)
        actions.addWidget(self.status, 1)
        actions.addWidget(label("外观、桌宠与常用开关修改后自动生效", "muted"))
        save = button("保存设置", "primary", self)
        save.clicked.connect(self._save)
        actions.addWidget(save)
        body.addLayout(actions)
        body.addStretch()

        self._spin_save_timer = QTimer(self, interval=280, singleShot=True)
        self._spin_save_timer.timeout.connect(self._save)
        self.theme.currentIndexChanged.connect(self._clear_status)
        self.startup.currentIndexChanged.connect(self._clear_status)
        self.close_to_tray.toggled.connect(self._clear_status)
        # 仅在用户主动交互时自动保存生效，不干扰程序同步赋值与单元测试
        self.theme.activated.connect(lambda _idx: self._save())
        self.pet_style.activated.connect(lambda _idx: self._save())
        self.startup.activated.connect(lambda _idx: self._save())
        self.pet_visible.clicked.connect(lambda _checked: self._save())
        self.close_to_tray.clicked.connect(lambda _checked: self._save())
        self.autostart.clicked.connect(lambda _checked: self._save())
        self.pet_size.valueChanged.connect(lambda _v: self._schedule_spin_save(self.pet_size))
        self.pet_opacity.valueChanged.connect(lambda _v: self._schedule_spin_save(self.pet_opacity))
        self.water_reminder.clicked.connect(lambda _checked: self._save())
        self.eye_reminder.clicked.connect(lambda _checked: self._save())
        self.water_interval.valueChanged.connect(lambda _v: self._schedule_spin_save(self.water_interval))
        self.eye_interval.valueChanged.connect(lambda _v: self._schedule_spin_save(self.eye_interval))

    @staticmethod
    def _form() -> QFormLayout:
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        form.setHorizontalSpacing(24)
        return form

    @staticmethod
    def _combo(options, active, parent) -> ComboBox:
        choice = ComboBox(parent)
        choice.setMinimumWidth(165)
        for key, title in options.items():
            choice.addItem(title, key)
        choice.setCurrentIndex(choice.findData(active))
        return choice

    @staticmethod
    def _spin(low, high, value, suffix, parent):
        control = SpinBox(parent)
        control.setRange(low, high)
        control.setSuffix(suffix)
        control.setValue(value)
        return control

    def _schedule_spin_save(self, control: QSpinBox) -> None:
        if control.hasFocus():
            self._spin_save_timer.start()

    def _toggle_advanced(self, opened: bool) -> None:
        self.advanced_box.setVisible(opened)
        arrow = "▾" if opened else "▸"
        self.advanced_toggle.setText(f"高级设置（快捷键、刷新频率、安全时长） {arrow}")

    def _pick_skin(self, skin_key: str) -> None:
        self.sync_skin_ui(skin_key)
        self.skin_selected.emit(skin_key)

    def _on_skin_combo(self) -> None:
        skin_key = self.skin.currentData()
        if skin_key:
            self.sync_skin_ui(skin_key)
        self._clear_status()

    def sync_skin_ui(self, skin_key: str) -> None:
        with QSignalBlocker(self.skin):
            idx = self.skin.findData(skin_key)
            if idx >= 0:
                self.skin.setCurrentIndex(idx)
        card_btn = self.skin_cards.get(skin_key)
        if card_btn is not None:
            with QSignalBlocker(self.skin_group):
                card_btn.setChecked(True)

    def _save(self) -> None:
        keys = tuple((name, editor.keySequence().toString(QKeySequence.SequenceFormat.PortableText))
                     for name, editor in self.hotkey_editors.items())
        self.save_requested.emit(replace(
            self.saved,
            autostart=self.autostart.isChecked(),
            hotkeys=keys,
            theme=self.theme.currentData(),
            skin=self.skin.currentData(),
            startup_page=self.startup.currentData(),
            close_to_tray=self.close_to_tray.isChecked(),
            pet_visible=self.pet_visible.isChecked(),
            pet_style=self.pet_style.currentData(),
            pet_size=self.pet_size.value(),
            pet_opacity=self.pet_opacity.value(),
            water_reminder=self.water_reminder.isChecked(),
            water_interval=self.water_interval.value(),
            eye_reminder=self.eye_reminder.isChecked(),
            eye_interval=self.eye_interval.value(),
            vault_lock_minutes=self.vault_lock_minutes.value(),
            vault_clip_seconds=self.vault_clip_seconds.value(),
            system_interval=self.system_interval.value(),
            process_interval=self.process_interval.value(),
            monitor_paused=self.monitor_paused.isChecked(),
            hidden_sampling=self.hidden_sampling.isChecked(),
            cpu_alert=self.cpu_alert.isChecked(),
            cpu_threshold=self.cpu_threshold.value(),
            alert_duration=self.alert_duration.value(),
        ))

    def sync_reminders_ui(self, settings: Settings) -> None:
        with QSignalBlocker(self.water_reminder), QSignalBlocker(self.eye_reminder):
            self.water_reminder.setChecked(settings.water_reminder)
            self.eye_reminder.setChecked(settings.eye_reminder)
        with QSignalBlocker(self.water_interval), QSignalBlocker(self.eye_interval):
            self.water_interval.setValue(settings.water_interval)
            self.eye_interval.setValue(settings.eye_interval)

    def sync_all_ui(self, settings: Settings) -> None:
        """整包恢复后将设置页控件同步到最新配置（不触发保存信号）。"""
        self.saved = settings
        for combo, value in (
            (self.theme, settings.theme), (self.startup, settings.startup_page),
            (self.pet_style, settings.pet_style),
        ):
            with QSignalBlocker(combo):
                idx = combo.findData(value)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
        self.sync_skin_ui(settings.skin)
        for box, flag in (
            (self.pet_visible, settings.pet_visible), (self.close_to_tray, settings.close_to_tray),
            (self.autostart, settings.autostart), (self.monitor_paused, settings.monitor_paused),
            (self.hidden_sampling, settings.hidden_sampling), (self.cpu_alert, settings.cpu_alert),
        ):
            with QSignalBlocker(box):
                box.setChecked(flag)
        for spin, val in (
            (self.pet_size, settings.pet_size), (self.pet_opacity, settings.pet_opacity),
            (self.system_interval, settings.system_interval), (self.process_interval, settings.process_interval),
            (self.cpu_threshold, settings.cpu_threshold), (self.alert_duration, settings.alert_duration),
            (self.vault_lock_minutes, settings.vault_lock_minutes), (self.vault_clip_seconds, settings.vault_clip_seconds),
        ):
            with QSignalBlocker(spin):
                spin.setValue(val)
        self.sync_reminders_ui(settings)

    def _clear_status(self) -> None:
        self.status.clear()

    def show_status(self, text: str, *, error: bool = False) -> None:
        self.status.setProperty("role", "error" if error else "muted")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(text)
