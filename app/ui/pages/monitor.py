from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from app.modules.metrics import format_bytes, format_duration, format_rate
from app.ui.components import card, label
from app.ui.theme import LIGHT


class Trend(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(152)
        self.samples = ()
        self.theme = None
        self.setAccessibleName("最近五分钟 CPU 和内存占用趋势")

    def paintEvent(self, event):
        if self.theme is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(44, 9, max(1, self.width() - 58), self.height() - 32)
        for value in (0, 25, 50, 75, 100):
            y = bounds.bottom() - bounds.height() * value / 100
            painter.setPen(QColor(self.theme.line))
            painter.drawLine(QPointF(bounds.left(), y), QPointF(bounds.right(), y))
            painter.setPen(QColor(self.theme.muted))
            painter.drawText(QPointF(1, y + 4), f"{value}%")
        painter.drawText(QPointF(bounds.left(), self.height() - 3), "5 分钟前")
        painter.drawText(QPointF(bounds.right() - 28, self.height() - 3), "现在")
        if not self.samples:
            painter.drawText(bounds, Qt.AlignmentFlag.AlignCenter, "等待采样")
            return
        end = self.samples[-1][0]
        for index, color in ((1, self.theme.accent), (2, self.theme.success)):
            painter.setPen(QPen(QColor(color), 2))
            trace = QPainterPath()
            last_time = None
            for sample in self.samples:
                value = sample[index]
                if value is None:
                    last_time = None
                    continue
                point = QPointF(
                    bounds.right() - (end - sample[0]) * bounds.width() / 300,
                    bounds.bottom() - bounds.height() * value / 100,
                )
                if last_time is None or sample[0] - last_time > 20:
                    trace.moveTo(point)
                    painter.drawEllipse(point, 1.8, 1.8)
                else:
                    trace.lineTo(point)
                last_time = sample[0]
            painter.drawPath(trace)


class MonitorPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        body = QVBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(12)
        self.state = label("正在获取实时数据…", "muted")
        body.addWidget(self.state)

        metrics = QGridLayout()
        metrics.setSpacing(12)
        self.values = {}
        self.badges = {}
        for pos, (key, title) in enumerate((
            ("cpu", "CPU 使用率"), ("memory", "内存使用率"), ("disk", "磁盘读写"), ("network", "网络收发"),
        )):
            frame, column = card(self)
            head = QHBoxLayout()
            head.addWidget(label(title, "cardTitle"))
            head.addStretch()
            if key in ("cpu", "memory"):
                badge = label("", "badge", parent=frame)
                badge.hide()
                head.addWidget(badge)
                self.badges[key] = badge
            column.addLayout(head)
            value = label("—", "value")
            detail = label("", "muted", wrap=True)
            column.addWidget(value)
            column.addWidget(detail)
            self.values[key] = (value, detail)
            metrics.addWidget(frame, pos // 2, pos % 2)
        metrics.setColumnStretch(0, 1)
        metrics.setColumnStretch(1, 1)
        body.addLayout(metrics)

        frame, contents = card(self)
        heading = QHBoxLayout()
        heading.addWidget(label("近 5 分钟", "section"))
        heading.addStretch()
        self.cpu_legend = label("● CPU", "muted")
        self.memory_legend = label("● 内存", "muted")
        heading.addWidget(self.cpu_legend)
        heading.addWidget(self.memory_legend)
        contents.addLayout(heading)
        self.trend = Trend(frame)
        contents.addWidget(self.trend)
        body.addWidget(frame)

        frame, contents = card(self)
        vol_head = QHBoxLayout()
        vol_head.addWidget(label("硬盘空间", "section"))
        vol_head.addStretch()
        self.disk_badge = label("", "badge", parent=frame)
        self.disk_badge.hide()
        vol_head.addWidget(self.disk_badge)
        contents.addLayout(vol_head)
        self.volumes = label("—", "muted", wrap=True)
        contents.addWidget(self.volumes)
        body.addWidget(frame)
        body.addStretch()

    def _set_badge(self, badge, text: str | None, level: str = "ok"):
        if not text or self.trend.theme is None:
            badge.hide()
            return
        t = self.trend.theme
        colors = {
            "ok": (t.success_bg, t.success),
            "warn": (t.warn_bg, t.warn),
            "high": (t.danger_bg, t.danger),
        }
        bg, fg = colors[level]
        badge.setText(text)
        badge.setStyleSheet(
            f"background: {bg}; color: {fg}; border-radius: 7px; "
            f"padding: 2px 9px; font-size: 11px; font-weight: 600;"
        )
        badge.show()

    def set_theme(self, theme):
        self.trend.theme = theme
        self.cpu_legend.setStyleSheet(f"color: {theme.accent};")
        self.memory_legend.setStyleSheet(f"color: {theme.success};")
        self.trend.update()

    def render(self, sample, status):
        self.state.setText(status)
        if sample is None:
            for value, detail in self.values.values():
                value.setText("—")
                detail.clear()
            for badge in (*self.badges.values(), self.disk_badge):
                badge.hide()
            self.volumes.setText("—")
            self.trend.samples = ()
            self.trend.update()
            return

        if sample.cpu is None:
            self._set_badge(self.badges["cpu"], None)
        elif sample.cpu < 45:
            self._set_badge(self.badges["cpu"], "很流畅", "ok")
        elif sample.cpu < 80:
            self._set_badge(self.badges["cpu"], "有点忙", "warn")
        else:
            self._set_badge(self.badges["cpu"], "负载偏高", "high")

        if sample.memory < 80:
            self._set_badge(self.badges["memory"], "正常", "ok")
        elif sample.memory < 90:
            self._set_badge(self.badges["memory"], "偏满", "warn")
        else:
            self._set_badge(self.badges["memory"], "较紧张", "high")

        if sample.volumes:
            min_free_gb = min(v.free for v in sample.volumes) / (1024 ** 3)
            if min_free_gb >= 30:
                self._set_badge(self.disk_badge, "空间充足", "ok")
            elif min_free_gb >= 15:
                self._set_badge(self.disk_badge, "建议清理", "warn")
            else:
                self._set_badge(self.disk_badge, "空间紧张", "high")
        else:
            self._set_badge(self.disk_badge, None)

        percent = f"{sample.cpu:.1f}%" if sample.cpu is not None else "采样中"
        memory_used = sample.total_memory - sample.available_memory
        details = {
            "cpu": (
                percent, f"{sample.cpu_name} · {sample.physical_cores or '—'} 物理核 / "
                f"{sample.logical_cores} 逻辑核 · 已运行 {format_duration(sample.uptime)}",
            ),
            "memory": (
                f"{sample.memory:.1f}%", f"已用 {format_bytes(memory_used)} · "
                f"可用 {format_bytes(sample.available_memory)} / {format_bytes(sample.total_memory)}",
            ),
            "disk": (f"读 {format_rate(sample.disk_read)}", f"写 {format_rate(sample.disk_write)}"),
            "network": (f"下行 {format_rate(sample.download)}", f"上行 {format_rate(sample.upload)}"),
        }
        for key, widgets in self.values.items():
            for widget, text in zip(widgets, details[key]):
                if widget.text() != text:
                    widget.setText(text)
        volumes = "\n".join(
            f"{volume.mount}   可用 {format_bytes(volume.free)} / {format_bytes(volume.total)}"
            for volume in sample.volumes
        )
        if self.volumes.text() != (volumes or "未检测到可读取的本地卷"):
            self.volumes.setText(volumes or "未检测到可读取的本地卷")
        self.trend.samples = sample.history
        self.trend.update()
