"""桌宠陪伴功能：可爱冒泡气泡、轻量番茄钟、喝水/护眼定时提醒（Windows/macOS 通用）。"""

from datetime import date
from random import choice
import sys

from PySide6.QtCore import QObject, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from app.ui.theme import LIGHT, Theme


_WATER_LINES = {
    "mushroom": (
        "小红菇提醒你：喝口温水润润喉吧 ✦",
        "补水时间到！小小蘑菇也需要水分呀 ✦",
        "放下鼠标喝两口水，状态会更好哦 ✦",
    ),
    "sponge": (
        "咕噜咕噜～该喝口水补充泡泡啦 ○°",
        "我准备好了！你也快喝口水吧 ○°",
        "海底补水闹钟响啦，快喝一口水 ○°",
    ),
    "seal": (
        "糯糯拍拍你：记得喝口温水呀～",
        "补水时间到啦，喝完继续加油～",
        "小小海豹提醒你喝水，别渴着啦～",
    ),
}

_EYE_LINES = {
    "mushroom": (
        "看屏幕好久啦，远眺 20 秒歇歇眼睛吧 ✦",
        "眨眨眼、转转脖子，小红菇帮你看一会儿桌面 ✦",
    ),
    "sponge": (
        "眼睛累啦！看看窗外放松 20 秒吧 ○°",
        "伸个大懒腰，让眼睛歇一会儿再继续 ○°",
    ),
    "seal": (
        "糯糯提醒你：抬头看看远处，保护小眼睛～",
        "闭眼休息 20 秒，顺便活动下肩膀吧～",
    ),
}

_GREET_LINES = {
    "mushroom": (
        "小红菇一直陪着你呢，今天也要开心呀 ✦",
        "有灵感随时右键贴一张便利贴哦 ✦",
        "累了就开个 5 分钟休息番茄钟吧 ✦",
    ),
    "sponge": (
        "我准备好了！今天也要像泡泡一样元气满满 ○°",
        "随时可以找我贴便利贴或开番茄钟哦 ○°",
        "嘿嘿，被你戳到啦，好运 +1 ○°",
    ),
    "seal": (
        "糯糯在呢，摸摸头继续加油～",
        "记得按时喝水、早点休息呀～",
        "一切都在慢慢变好，今天也很棒～",
    ),
}


class PetBubble(QWidget):
    """悬浮在桌宠上方/下方的圆角对话气泡（点击即收起，不抢焦点）。"""

    def __init__(self):
        flags = (
            Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        if sys.platform == "darwin":
            self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme: Theme = LIGHT
        self._tail_down = True
        self._anchor_widget: QWidget | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 18)
        self.text_label = QLabel("", self)
        self.text_label.setWordWrap(True)
        self.text_label.setMaximumWidth(216)
        self.text_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.text_label)

        self._hide_timer = QTimer(self, singleShot=True)
        self._hide_timer.timeout.connect(self.hide)
        self.apply_theme(LIGHT)

    def apply_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.text_label.setStyleSheet(
            f"background: transparent; color: {theme.text}; font-size: 12.5px; font-weight: 500;"
        )
        self.update()

    def say(self, anchor: QWidget, text: str, *, duration_ms: int = 9000) -> None:
        if not anchor.isVisible():
            return
        self._anchor_widget = anchor
        self.text_label.setText(text)
        self.adjustSize()
        self.reposition()
        self.show()
        self.raise_()
        if duration_ms > 0:
            self._hide_timer.start(duration_ms)
        else:
            self._hide_timer.stop()

    def reposition(self) -> None:
        anchor = self._anchor_widget
        if anchor is None:
            return
        geo = anchor.geometry()
        screen = QGuiApplication.screenAt(geo.center()) or anchor.screen() or QGuiApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        w, h = self.width(), self.height()
        above_y = geo.top() - h - 2
        if above_y >= area.top() + 6:
            self._tail_down = True
            self.layout().setContentsMargins(16, 12, 16, 18)
            y = above_y
        else:
            self._tail_down = False
            self.layout().setContentsMargins(16, 18, 16, 12)
            y = min(geo.bottom() + 2, area.bottom() - h - 6)
        x = max(area.left() + 8, min(geo.center().x() - w // 2, area.right() - w - 8))
        self.move(QPoint(x, y))
        self.update()

    def mousePressEvent(self, event) -> None:
        self._hide_timer.stop()
        self.hide()
        event.accept()

    def paintEvent(self, _event) -> None:
        t = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        tail = 7.0
        body = QRectF(2.0, 2.0, w - 4.0, h - tail - 4.0) if self._tail_down else QRectF(2.0, tail + 2.0, w - 4.0, h - tail - 4.0)
        cx = w / 2.0
        border_w = 1.8 if t.hero_art != "clock" else 1.2

        path = QPainterPath()
        path.addRoundedRect(body, 13.0, 13.0)
        tri = QPainterPath()
        if self._tail_down:
            tri.moveTo(QPointF(cx - 6.0, body.bottom() - 1.0))
            tri.lineTo(QPointF(cx, body.bottom() + tail))
            tri.lineTo(QPointF(cx + 6.0, body.bottom() - 1.0))
        else:
            tri.moveTo(QPointF(cx - 6.0, body.top() + 1.0))
            tri.lineTo(QPointF(cx, body.top() - tail))
            tri.lineTo(QPointF(cx + 6.0, body.top() + 1.0))
        tri.closeSubpath()
        merged = path.united(tri)

        painter.setBrush(QColor(t.surface))
        painter.setPen(QPen(QColor(t.accent if t.hero_art != "clock" else t.line), border_w))
        painter.drawPath(merged)


class PetCompanion(QObject):
    """管理番茄钟倒计时与喝水/护眼定时提醒。"""

    pomodoro_changed = Signal(str, int, bool, int)  # (phase: idle/focus/break, remaining_sec, paused, done_today)
    speak_requested = Signal(str, int)              # (text, duration_ms)
    notify_requested = Signal(str, str)             # (title, body)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.appearance = "mushroom"
        self.phase = "idle"  # idle | focus | break
        self.remaining = 0
        self.paused = False
        self.total_minutes = 25
        self.done_today = 0
        self._done_date = date.today()

        self._pomo_timer = QTimer(self, interval=1000)
        self._pomo_timer.timeout.connect(self._tick_pomo)

        self._water_timer = QTimer(self)
        self._water_timer.timeout.connect(self._fire_water)
        self._eye_timer = QTimer(self)
        self._eye_timer.timeout.connect(self._fire_eye)
        self._water_cfg = (False, 45)
        self._eye_cfg = (False, 40)

    def set_appearance(self, appearance: str) -> None:
        self.appearance = appearance if appearance in _WATER_LINES else "mushroom"

    def configure_reminders(self, *, water_on: bool, water_min: int, eye_on: bool, eye_min: int) -> None:
        new_water = (bool(water_on), max(1, int(water_min)))
        if new_water != self._water_cfg:
            self._water_cfg = new_water
            if new_water[0]:
                self._water_timer.start(new_water[1] * 60 * 1000)
            else:
                self._water_timer.stop()
        new_eye = (bool(eye_on), max(1, int(eye_min)))
        if new_eye != self._eye_cfg:
            self._eye_cfg = new_eye
            if new_eye[0]:
                self._eye_timer.start(new_eye[1] * 60 * 1000)
            else:
                self._eye_timer.stop()

    def _sync_day(self) -> None:
        today = date.today()
        if today != self._done_date:
            self._done_date = today
            self.done_today = 0

    def _emit_pomo(self) -> None:
        self._sync_day()
        self.pomodoro_changed.emit(self.phase, self.remaining, self.paused, self.done_today)

    def start_focus(self, minutes: int = 25) -> None:
        self.phase = "focus"
        self.total_minutes = max(1, int(minutes))
        self.remaining = self.total_minutes * 60
        self.paused = False
        self._pomo_timer.start()
        self._emit_pomo()
        self.speak_requested.emit(f"开始 {self.total_minutes} 分钟专注，我陪着你一起加油！", 5000)

    def start_break(self, minutes: int = 5) -> None:
        self.phase = "break"
        self.total_minutes = max(1, int(minutes))
        self.remaining = self.total_minutes * 60
        self.paused = False
        self._pomo_timer.start()
        self._emit_pomo()
        self.speak_requested.emit(f"休息 {self.total_minutes} 分钟，喝口水伸个懒腰吧～", 5000)

    def toggle_pause(self) -> None:
        if self.phase == "idle":
            return
        self.paused = not self.paused
        if self.paused:
            self._pomo_timer.stop()
        else:
            self._pomo_timer.start()
        self._emit_pomo()

    def stop_timer(self) -> None:
        if self.phase == "idle":
            return
        self._pomo_timer.stop()
        self.phase = "idle"
        self.remaining = 0
        self.paused = False
        self._emit_pomo()

    def _tick_pomo(self) -> None:
        if self.phase == "idle" or self.paused:
            return
        self.remaining = max(0, self.remaining - 1)
        if self.remaining == 0:
            finished_phase = self.phase
            mins = self.total_minutes
            self._pomo_timer.stop()
            self.phase = "idle"
            self.paused = False
            self._sync_day()
            if finished_phase == "focus":
                self.done_today += 1
                msg = f"太棒啦！{mins} 分钟专注完成（今日第 {self.done_today} 个），休息 5 分钟吧！"
                self.speak_requested.emit(msg, 12_000)
                self.notify_requested.emit("DeskFlow · 番茄专注完成", msg)
            else:
                msg = f"{mins} 分钟休息结束啦，准备好开始下一轮了吗？"
                self.speak_requested.emit(msg, 10_000)
                self.notify_requested.emit("DeskFlow · 休息结束", msg)
        self._emit_pomo()

    def _fire_water(self) -> None:
        msg = choice(_WATER_LINES[self.appearance])
        self.speak_requested.emit(msg, 11_000)
        self.notify_requested.emit("DeskFlow · 喝水小提醒", msg)

    def _fire_eye(self) -> None:
        msg = choice(_EYE_LINES[self.appearance])
        self.speak_requested.emit(msg, 11_000)
        self.notify_requested.emit("DeskFlow · 护眼小提醒", msg)

    def greet(self) -> None:
        self.speak_requested.emit(choice(_GREET_LINES[self.appearance]), 7000)

    def stop_all(self) -> None:
        self._pomo_timer.stop()
        self._water_timer.stop()
        self._eye_timer.stop()

    @staticmethod
    def format_clock(seconds: int) -> str:
        mins, secs = divmod(max(0, int(seconds)), 60)
        return f"{mins:02d}:{secs:02d}"
