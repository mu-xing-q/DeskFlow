from datetime import datetime
from math import cos, pi, sin

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from app.core.settings import PAGES
from app.modules.metrics import format_bytes
from app.ui.components import button, card, label
from app.ui.icons import icon, rounded_pen
from app.ui.skin_art import paint_hero_scene
from app.ui.theme import LIGHT, Theme


METRICS = (("cpu", "CPU 使用率"), ("memory", "内存使用率"), ("disk", "可用空间"))
LINKS = (
    ("notes", "整理备忘录与待办"),
    ("launcher", "集中管理网站与本地入口"),
    ("processes", "查看运行中的程序"),
    ("vault", "保存需要加密的个人信息"),
)


class ClockDecoration(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.color = QColor()
        self.theme: Theme = LIGHT
        self.minute = -1
        self.hour = -1
        self._hero_cache: QPixmap | None = None
        self._hero_cache_key: tuple | None = None
        self.setFixedWidth(270)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_time(self, now: datetime) -> None:
        if (now.hour, now.minute) != (self.hour, self.minute):
            self.hour, self.minute = now.hour, now.minute
            # 卡通主题显示静态全景插画，无需随分钟重绘
            if self.theme.hero_art not in ("mushroom", "sponge"):
                self.update()

    def apply_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.color = QColor(theme.art)
        self._hero_cache = None
        self._hero_cache_key = None
        # 卡通主题展宽为全景插画舞台
        self.setFixedWidth(346 if theme.hero_art in ("mushroom", "sponge") else 260)
        self.update()

    def paintEvent(self, event):
        if self.theme.hero_art in ("mushroom", "sponge"):
            w, h = self.width(), self.height()
            if w <= 0 or h <= 0:
                return
            dpr = max(1.0, self.devicePixelRatioF())
            key = (w, h, round(dpr, 2), self.theme.key, self.theme.is_dark)
            if self._hero_cache is None or self._hero_cache_key != key:
                pix = QPixmap(int(round(w * dpr)), int(round(h * dpr)))
                pix.setDevicePixelRatio(dpr)
                pix.fill(Qt.GlobalColor.transparent)
                cache_painter = QPainter(pix)
                cache_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                paint_hero_scene(cache_painter, w, h, self.theme)
                cache_painter.end()
                self._hero_cache = pix
                self._hero_cache_key = key
            painter = QPainter(self)
            painter.drawPixmap(0, 0, self._hero_cache)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_clock(painter)

    def _paint_clock(self, painter: QPainter):
        x = self.width() - 118
        y = self.height() / 2
        for radius in (30, 51, 72, 93):
            c = QColor(self.color)
            c.setAlpha(155 if radius <= 51 else 90)
            painter.setPen(QPen(c, 1.15))
            painter.drawEllipse(QRectF(x - radius, y - radius, 2 * radius, 2 * radius))
        axis = QColor(self.color)
        axis.setAlpha(95)
        painter.setPen(QPen(axis, 1.0))
        painter.drawLine(x - 108, int(y), x - 52, int(y))
        painter.drawLine(x + 52, int(y), x + 108, int(y))
        painter.drawLine(x, int(y) - 86, x, int(y) - 52)
        painter.drawLine(x, int(y) + 52, x, int(y) + 86)
        painter.setPen(rounded_pen(QColor(self.theme.accent), 2.2))
        center = QPointF(x, y)
        for fraction, length in ((self.hour / 12 + self.minute / 720, 15), (self.minute / 60, 22)):
            angle = fraction * 2 * pi
            painter.drawLine(center, center + QPointF(sin(angle) * length, -cos(angle) * length))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.theme.accent))
        painter.drawEllipse(QRectF(x - 2.6, y - 2.6, 5.2, 5.2))
        painter.setBrush(self.color)
        for dx, dy in ((-72, 0), (0, -51), (51, 0), (0, 72)):
            painter.drawEllipse(QRectF(x + dx - 2.1, y + dy - 2.1, 4.2, 4.2))


class Dashboard(QWidget):
    navigate = Signal(str)
    workspace_requested = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.tiles = {}
        self.link_buttons = []
        self.metric_values = {}
        self.memory_capacity = None
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(11)
        body.addWidget(self._make_clock())

        overview = QHBoxLayout()
        overview.addWidget(label("系统概况", "section"))
        overview.addStretch()
        self.metrics_state = label("正在获取实时数据…", "muted")
        overview.addWidget(self.metrics_state)
        body.addSpacing(4)
        body.addLayout(overview)

        metrics = QHBoxLayout()
        metrics.setSpacing(12)
        for name, title in METRICS:
            frame, details = card(self, margin=15)
            heading = QHBoxLayout()
            heading.setSpacing(9)
            heading.addWidget(self._make_tile(name, frame))
            heading.addWidget(label(title, "cardTitle"))
            heading.addStretch()
            details.addLayout(heading)
            self.metric_values[name] = label("—", "value")
            details.addWidget(self.metric_values[name])
            if name == "cpu":
                self.cpu_model = label("处理器型号 —", "muted", wrap=True, parent=frame)
                policy = self.cpu_model.sizePolicy()
                policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
                self.cpu_model.setSizePolicy(policy)
                details.addWidget(self.cpu_model)
            if name == "memory":
                self.memory_usage = label("已用 —", "muted", parent=frame)
                details.addWidget(self.memory_usage)
            if name == "disk":
                self.disk_capacity = label("—", "muted", parent=frame)
                self.disk_capacity.setToolTip("所有本地磁盘的可用容量 / 总容量")
                details.addWidget(self.disk_capacity)
            details.addStretch()
            metrics.addWidget(frame, 1)
        body.addLayout(metrics)

        frame, summary = card(self, margin=10)
        heading = QHBoxLayout()
        heading.addWidget(label("最占性能的软件", "cardTitle"))
        heading.addStretch()
        open_processes = button("查看软件", "secondary", frame)
        open_processes.clicked.connect(lambda: self.navigate.emit("processes"))
        heading.addWidget(open_processes)
        summary.addLayout(heading)
        self.top_processes = label("正在统计运行中的软件…", "muted", wrap=True)
        summary.addWidget(self.top_processes)
        body.addWidget(frame)
        body.addLayout(self._build_workspace())

        body.addSpacing(3)
        body.addWidget(label("快捷入口", "section"))
        grid = QGridLayout()
        grid.setSpacing(12)
        for position, (name, description) in enumerate(LINKS):
            action = button("", "link", self)
            row = QHBoxLayout(action)
            row.setContentsMargins(13, 13, 13, 13)
            row.setSpacing(12)
            row.addWidget(self._make_tile(name, action))
            copy = QVBoxLayout()
            copy.setSpacing(3)
            copy.addWidget(label(PAGES[name], "cardTitle"))
            caption = label(description, "muted", wrap=True)
            if name == "vault":
                self.vault_status = caption
            copy.addWidget(caption)
            row.addLayout(copy, 1)
            action.setAccessibleName(f"打开{PAGES[name]}")
            action.setToolTip(f"打开{PAGES[name]}")
            action.clicked.connect(lambda _checked=False, key=name: self.navigate.emit(key))
            arrow = label("", "linkArrow", parent=action)
            arrow.setFixedSize(34, 34)
            arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(arrow)
            for child in action.findChildren(QLabel):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.link_buttons.append((action, arrow))
            grid.addWidget(action, position // 2, position % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        body.addLayout(grid)
        body.addStretch()
        self.clock_timer = QTimer(self, interval=1000)
        self.clock_timer.timeout.connect(self.update_clock)

    def _build_workspace(self):
        grid = QGridLayout()
        grid.setSpacing(10)
        self.workspace_cards = {}
        for index, (key, title, page, empty) in enumerate((
            ("today", "今日待办", "tasks", "今天没有待办"),
            ("notes", "最近备忘录", "notes", "还没有备忘录"),
            ("websites", "收藏网站", "launcher", "还没有收藏网站"),
            ("apps", "常用软件", "launcher", "还没有软件入口"),
        )):
            frame, content = card(self, margin=11, spacing=4)
            header = QHBoxLayout()
            header.addWidget(label(title, "cardTitle"))
            header.addStretch()
            view = button("查看", "quiet", frame)
            view.clicked.connect(lambda _checked=False, target=page: self.navigate.emit(target))
            header.addWidget(view)
            content.addLayout(header)
            line = label(empty, "muted", wrap=True)
            content.addWidget(line)
            entries = []
            for _ in range(3):
                item = button("", "quietEntry", frame)
                item.clicked.connect(
                    lambda _checked=False, control=item, group=key: self.workspace_requested.emit(
                        group, control.property("record"),
                    )
                )
                item.hide()
                content.addWidget(item)
                entries.append(item)
            self.workspace_cards[key] = line, entries
            grid.addWidget(frame, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        return grid

    def render_workspace(self, today, total, notes, websites, apps):
        for key, rows in (("today", today), ("notes", notes), ("websites", websites), ("apps", apps)):
            empty, entries = self.workspace_cards[key]
            empty.setVisible(not rows or (key == "today" and total > len(rows)))
            if key == "today":
                empty.setText(f"共 {total} 项，打开待办查看全部。" if rows else "今天没有待办")
            for index, entry in enumerate(entries):
                row = rows[index] if index < len(rows) else None
                entry.setVisible(row is not None)
                if row is not None:
                    title = row["title"]
                    display = title if len(title) <= 29 else title[:28] + "…"
                    entry.setText(display.replace("&", "&&"))
                    entry.setToolTip(title)
                    entry.setProperty("record", row if key in ("apps", "websites") else row["id"])

    def _make_clock(self) -> QFrame:
        hero = QFrame(self, objectName="Hero")
        hero.setMinimumHeight(148)
        layout = QHBoxLayout(hero)
        layout.setContentsMargins(28, 12, 10, 12)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addStretch()
        self.date = label("", "date")
        text.addWidget(self.date)
        self.time = label("", "time")
        text.addWidget(self.time)
        self.greeting = label("", "greeting")
        text.addWidget(self.greeting)
        text.addStretch()
        layout.addLayout(text, 1)
        self.decoration = ClockDecoration(hero)
        layout.addWidget(self.decoration)
        return hero

    def _make_tile(self, name: str, parent: QWidget) -> QLabel:
        tile = label("", "tile", parent=parent)
        tile.setFixedSize(34, 34)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tiles[name] = tile
        return tile

    def update_clock(self):
        now = datetime.now()
        weekday = "一二三四五六日"[now.weekday()]
        date = f"{now.year}年{now.month}月{now.day}日   星期{weekday}"
        time = now.strftime("%H:%M:%S")
        self.decoration.set_time(now)
        if date != self.date.text():
            self.date.setText(date)
        if time != self.time.text():
            self.time.setText(time)

    def showEvent(self, event):
        super().showEvent(event)
        self.update_clock()
        self.clock_timer.start()

    def hideEvent(self, event):
        self.clock_timer.stop()
        super().hideEvent(event)

    def render_metrics(self, sample, status):
        self.metrics_state.setText(status)
        cpu, memory, disk = ("—",) * 3
        disk_capacity = "—"
        used = None
        if sample is not None:
            cpu = f"{sample.cpu:.1f}%" if sample.cpu is not None else "采样中"
            memory = f"{sample.memory:.1f}%"
            chip = " ".join(sample.cpu_name.split()) or "—"
            text = "处理器型号 —" if chip == "—" else chip
            if self.cpu_model.text() != text:
                self.cpu_model.setText(text)
                self.cpu_model.setToolTip(f"处理器型号 {chip}")
                self.cpu_model.setAccessibleName(f"处理器型号 {chip}")
            if sample.installed_memory is not None:
                self.memory_capacity = ("已安装", sample.installed_memory)
            elif sample.total_memory > 0:
                self.memory_capacity = ("系统可用总量", sample.total_memory)
            if sample.total_memory > 0:
                used = max(0, sample.total_memory - sample.available_memory)
            volumes = [volume for volume in sample.volumes if 0 <= volume.free <= volume.total]
            total = sum(volume.total for volume in volumes)
            if total > 0:
                free = sum(volume.free for volume in volumes)
                disk = f"{free / total:.1%}"
                disk_capacity = f"{format_bytes(free)} / {format_bytes(total)}"
        if self.disk_capacity.text() != disk_capacity:
            self.disk_capacity.setText(disk_capacity)
        memory_usage = "已用 —"
        memory_description = status
        if self.memory_capacity is not None:
            capacity_label, capacity = self.memory_capacity
            memory_usage = f"已用 {format_bytes(used)} / {format_bytes(capacity)}"
            memory_description = f"正在使用 {format_bytes(used)}，{capacity_label} {format_bytes(capacity)}"
        if self.memory_usage.text() != memory_usage or self.memory_usage.toolTip() != memory_description:
            self.memory_usage.setText(memory_usage)
            self.memory_usage.setToolTip(memory_description)
            self.memory_usage.setAccessibleName(memory_description)
        for key, text in (("cpu", cpu), ("memory", memory), ("disk", disk)):
            if self.metric_values[key].text() != text:
                self.metric_values[key].setText(text)

    def render_processes(self, groups, status):
        ranked = sorted(
            ((group.cpu, group.root.name, group.root.identity.pid) for group in groups if group.cpu is not None),
            reverse=True,
        )
        entries = [f"{name}  {cpu:.2f}%" for cpu, name, _ in ranked[:5]]
        text = "   ·   ".join(entries) or status
        if self.top_processes.text() != text:
            self.top_processes.setText(text)

    def set_theme(self, theme: Theme) -> None:
        for name, tile in self.tiles.items():
            tile.setPixmap(icon(name, theme.accent, 19).pixmap(QSize(19, 19), tile.devicePixelRatioF()))
        arrow = icon("arrow", theme.muted, 17)
        for _action, arrow_label in self.link_buttons:
            arrow_label.setPixmap(arrow.pixmap(QSize(17, 17), arrow_label.devicePixelRatioF()))
        self.decoration.apply_theme(theme)
        self.greeting.setText(theme.greeting)
