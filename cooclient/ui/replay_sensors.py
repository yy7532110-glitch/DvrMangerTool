"""Playback-synchronised sensor traces from decoded metadata."""

from bisect import bisect_left

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QListWidget, QListWidgetItem, QToolTip, QWidget

from .. import diskread
from .recordings import wall
from .replay_widgets import box, button, label

CHANNELS = [
    ("速度", "km/h", "#66baff", 0, 80),
    ("加速度", "g", "#e3b341", -2, 2),
    ("传感器", "原始值", "#3fb950", 0, 5),
    ("IO", "开关量", "#b48cff", 0, 1),
    ("事件", "报警", "#ff8f5c", 0, 1),
    ("设备电压", "V", "#3fb950", 10, 30),
    ("设备温度", "℃", "#ff8f5c", 20, 80),
    ("发动机转速", "rpm", "#66baff", 0, 4000),
    ("油门踏板", "%", "#e3b341", 0, 100),
]


class Chart(QWidget):
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.hover = None
        self.channel = 0
        self.start = self.now = 0
        self.end = 1
        self.data = []
        self.times = []

    def nearest(self, t):
        i = bisect_left(self.times, t)
        if i and (i == len(self.times) or t - self.times[i - 1] < self.times[i] - t):
            i -= 1
        return i

    def mouseMoveEvent(self, e):
        t = self.start + max(0, min(1, (e.position().x() - 50) / max(1, self.width() - 64))) * (
            self.end - self.start
        )
        if self.data:
            self.hover = self.nearest(t)
            stamp, value = self.data[self.hover]
            name, unit, *_ = CHANNELS[self.channel]
            if self.channel == 5:
                value = f"{value:.2f}"
            QToolTip.showText(
                e.globalPosition().toPoint(), f"{name}   {value} {unit}    {wall(stamp)}", self
            )
            self.update()
            if self.channel == 4:
                t = stamp
        if e.buttons() & Qt.LeftButton:
            self.seek.emit(t)

    mousePressEvent = mouseMoveEvent

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width() - 64, self.height() - 36
        name, unit, color, lo, hi = CHANNELS[self.channel]
        event = self.channel == 4
        if self.data and not event:
            lo = min(lo, min(v for _, v in self.data))
            hi = max(hi, max(v for _, v in self.data))

        def x(t):
            return 50 + w * (t - self.start) / max(1, self.end - self.start)

        def y(v):
            return 10 + h * (hi - v) / (hi - lo)

        for i in range(5):
            v = lo + (hi - lo) * i / 4
            p.setPen(QColor("#1f2833" if i else "#28323f"))
            p.drawLine(QPointF(50, y(v)), QPointF(50 + w, y(v)))
            if not event and (self.channel != 3 or i in (0, 4)):
                p.setPen(QColor("#8b98a9"))
                p.drawText(
                    QRectF(0, y(v) - 10, 45, 20), Qt.AlignRight | Qt.AlignVCenter, f"{v:.2g}"
                )
        ticks = max(3, min(9, w // 106))
        for i in range(ticks):
            f = i / (ticks - 1)
            t = self.start + (self.end - self.start) * f
            p.setPen(QColor("#1f2833"))
            p.drawLine(QPointF(x(t), 10), QPointF(x(t), h + 10))
            p.setPen(QColor("#8b98a9"))
            p.drawText(QRectF(x(t) - 60 * f, h + 11, 60, 22), Qt.AlignCenter, wall(t))
        if not self.data:
            p.drawText(self.rect(), Qt.AlignCenter, "暂无" + name + "数据")
        elif event:
            for t, v in self.data:
                p.setPen(QColor(color))
                p.drawLine(QPointF(x(t), y(0)), QPointF(x(t), y(0.65)))
                p.drawText(QRectF(min(self.width() - 125, x(t)), 12, 125, 24), Qt.AlignCenter, v)
        else:
            path = QPainterPath()
            prev = self.data[0][1]
            for i, (stamp, v) in enumerate(self.data):
                if i == 0:
                    path.moveTo(x(stamp), y(v))
                else:
                    if self.channel == 3:
                        path.lineTo(x(stamp), y(prev))
                    path.lineTo(x(stamp), y(v))
                prev = v
            p.setPen(QPen(QColor(color), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
            base = y(max(0, lo))
            path.lineTo(x(self.times[-1]), base)
            path.lineTo(x(self.times[0]), base)
            fill = QColor(color)
            fill.setAlpha(26)
            p.fillPath(path, fill)
        for hover in (False, True):
            if hover and (self.hover is None or self.hover >= len(self.data)):
                continue
            t = self.times[self.hover] if hover else self.now
            p.setPen(QColor("#8b98a9" if hover else "#e6edf3"))
            p.drawLine(QPointF(x(t), 10), QPointF(x(t), h + 10))
            if self.data and self.times[0] <= t <= self.times[-1]:
                i = self.nearest(t)
                value = self.data[i][1]
                if not event and self.channel != 3 and not hover:
                    j = bisect_left(self.times, t)
                    if 0 < j < len(self.data):
                        a, b = self.data[j - 1], self.data[j]
                        value = a[1] + (b[1] - a[1]) * (t - a[0]) / (b[0] - a[0])
                yy = y(0.65 if event else value)
                if hover:
                    p.drawLine(QPointF(50, yy), QPointF(50 + w, yy))
                p.setBrush(QColor(color))
                p.setPen(QPen(QColor("#141b24"), 2))
                p.drawEllipse(QPointF(x(t), yy), 5, 5)
        p.end()


class Sensors(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("low")
        self.setAttribute(Qt.WA_StyledBackground)
        layout = box(self, False, 4)
        self.side = QListWidget()
        self.side.setFixedWidth(150)
        self.side.setStyleSheet("QListWidget::item {height:21px;padding:0 6px}")
        layout.addWidget(self.side)
        for i, (name, _, color, *_) in enumerate(CHANNELS):
            if i in (0, 5, 7):
                header = QListWidgetItem({0: "车辆运行类", 5: "设备运行类", 7: "CAN 总线类"}[i])
                header.setFlags(Qt.NoItemFlags)
                header.setForeground(QColor("#8b98a9"))
                self.side.addItem(header)
            item = QListWidgetItem("    " + name)
            item.setData(Qt.UserRole, i)
            self.side.addItem(item)
        right = box(vertical=True, gap=2)
        layout.addLayout(right, 1)
        head = box()
        right.addLayout(head)
        self.title = label(head)
        self.value = label(head, "", "mono")
        self.peak = label(head, "", "mono")
        self.value.setMaximumWidth(230)
        head.addStretch()
        label(head, "悬停查看读数 · 点击或拖动定位回放", "mut")
        self.toggle = button(head, "收起", self.collapse)
        self.chart = Chart()
        right.addWidget(self.chart, 1)
        self.samples = [{} for _ in CHANNELS]
        self.side.currentItemChanged.connect(self.select)
        self.side.setCurrentRow(1)
        self.expanded = True
        self.normal_height = 190
        self.setFixedHeight(self.normal_height)

    def collapse(self):
        self.expanded = not self.expanded
        self.side.setVisible(self.expanded)
        self.chart.setVisible(self.expanded)
        self.setFixedHeight(self.normal_height if self.expanded else 36)
        self.toggle.setText("收起" if self.expanded else "展开")

    def reset(self, group):
        self.samples = [{} for _ in CHANNELS]
        self.chart.start = self.chart.now = group.start
        self.chart.end = group.end
        alarms = list(dict.fromkeys(c.alarm for c in group.clips if c.alarm))
        if alarms:
            self.samples[4][group.start] = " / ".join(alarms)
        self.rebuild()

    def select(self, item):
        channel = item.data(Qt.UserRole)
        if channel is None:
            return
        self.chart.channel = channel
        name, unit, color, *_ = CHANNELS[channel]
        self.title.setText(f"  {name}  ·  {unit}   ")
        self.title.setStyleSheet(f"border-left:3px solid {color};font-weight:bold")
        self.rebuild()

    def ingest(self, ts, item):
        if not self.chart.start <= ts <= self.chart.end:
            return
        s = self.samples
        if isinstance(item, diskread.GpsFix):
            s[0][ts] = item.speed
        elif isinstance(item, diskread.Peripheral):
            s[2][ts] = item.analogue
            s[3][ts] = int(bool(item.io))
            s[5][ts] = item.voltage
            s[6][ts] = round(item.temperature, 2)
        elif isinstance(item, diskread.AlarmFrame) and item.started:
            s[4][ts] = diskread.format_alarm_type(item.mask)
        elif isinstance(item, diskread.GSensor):
            if item.unit > 0:
                s[1][ts] = round(item.x / item.unit, 3)
        self.rebuild()

    def rebuild(self):
        c = self.chart
        c.data = sorted(self.samples[c.channel].items())
        if c.channel == 1 and not c.data:
            speeds = sorted(self.samples[0].items())
            c.data = [
                (b, round((v - u) / 3.6 / (b - a) / 9.80665, 3))
                for (a, u), (b, v) in zip(speeds, speeds[1:])
                if 0.1 <= b - a <= 10
            ]
        c.times = [t for t, _ in c.data]
        c.hover = None
        self.peak.setText(
            f"事件数 {len(c.data)} 个"
            if c.channel == 4
            else "峰值  " + str(max((v for _, v in c.data), default="—"))
        )
        if c.channel == 5 and c.data:
            self.peak.setText(f"峰值  {max(v for _, v in c.data):.2f} V")
        self.update_time(c.now)

    def update_time(self, t):
        c = self.chart
        c.now = t
        val = "—"
        if c.data:
            ts, v = c.data[c.nearest(t)]
            if abs(ts - t) < (1 if c.channel == 4 else 5):
                val = f"{v:.2f} V" if c.channel == 5 else v
        self.value.setText(f"当前  {val}    ")
        if c.isVisible():
            c.update()
