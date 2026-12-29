"""轨迹回放视图: 地图 + 信息卡 + 播放控制条 + 可展开大窗口。

轨迹进度跟随录像: 视图只把控件操作转成信号 (播放/暂停、倍速、跳转) 交由
DiskPanel 驱动现有录像播放器, 并接收面板推入的模型状态, 不另设播放时钟。
"""

from __future__ import annotations

import datetime
from typing import Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QIcon,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .trajectory_map import TrajectoryMap
from .trajectory_model import TrajectoryModel

SPEED_VALUES: List[Tuple[float, str]] = [
    (0.25, "0.25X"),
    (0.5, "0.5X"),
    (1.0, "1X"),
    (2.0, "2X"),
    (4.0, "4X"),
    (8.0, "8X"),
]

_COMPASS = ("北", "东北", "东", "东南", "南", "西南", "西", "西北")

_ICON_CACHE: Dict[str, QIcon] = {}


def _make_icon(name: str, color: str = "#d9ecff") -> QIcon:
    key = f"{name}:{color}"
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    size = 18
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(2.0, 2.0)
    col = QColor(color)
    if name == "play":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(5.5, 3.6), QPointF(14.5, 9.0), QPointF(5.5, 14.4)]))
    elif name == "pause":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(4.6, 3.8, 3.3, 10.4), 1.2, 1.2)
        p.drawRoundedRect(QRectF(10.1, 3.8, 3.3, 10.4), 1.2, 1.2)
    elif name == "prev":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(4.0, 4.0, 2.2, 10.0), 1.0, 1.0)
        p.drawPolygon(QPolygonF([QPointF(14.5, 4.0), QPointF(14.5, 14.0), QPointF(7.0, 9.0)]))
    elif name == "next":
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(11.8, 4.0, 2.2, 10.0), 1.0, 1.0)
        p.drawPolygon(QPolygonF([QPointF(3.5, 4.0), QPointF(11.0, 9.0), QPointF(3.5, 14.0)]))
    elif name == "expand":
        pen = QPen(col, 1.9)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([QPointF(3.5, 7.0), QPointF(3.5, 3.5), QPointF(7.0, 3.5)]))
        p.drawPolyline(QPolygonF([QPointF(11.0, 3.5), QPointF(14.5, 3.5), QPointF(14.5, 7.0)]))
        p.drawPolyline(QPolygonF([QPointF(14.5, 11.0), QPointF(14.5, 14.5), QPointF(11.0, 14.5)]))
        p.drawPolyline(QPolygonF([QPointF(7.0, 14.5), QPointF(3.5, 14.5), QPointF(3.5, 11.0)]))
    p.end()
    icon = QIcon(pm)
    _ICON_CACHE[key] = icon
    return icon


def _fmt_full(ts: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(
            ts, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OSError, OverflowError):
        return "--"


def _fmt_clock(ts: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(
            ts, tz=datetime.timezone.utc).strftime("%H:%M:%S")
    except (ValueError, OSError, OverflowError):
        return "--:--:--"


def _fmt_dur(seconds: float, force_hour: bool = False) -> str:
    s = max(0, int(round(seconds)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h > 0 or force_hour:
        return f"{h:02d}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


def _compass(heading: float) -> str:
    idx = int(((heading % 360.0) + 22.5) // 45.0) % 8
    return _COMPASS[idx]


# ---------------------------------------------------------------------------
# 信息卡
# ---------------------------------------------------------------------------
class TrajectoryInfoCard(QFrame):
    """浮在地图上的半透明信息卡 (使用 QLabel 而非绘制文字)。"""

    _FIELDS = ("time", "speed", "heading", "coord", "altitude",
               "satellites", "mileage", "duration")
    _NAMES = {
        "time": "时间", "speed": "速度", "heading": "航向", "coord": "经纬度",
        "altitude": "海拔", "satellites": "卫星", "mileage": "里程", "duration": "时长",
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TrajectoryInfoCard")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setStyleSheet(
            "QFrame#TrajectoryInfoCard { background-color: rgba(13, 33, 55, 228);"
            " border: 1px solid rgba(255, 255, 255, 46); border-radius: 10px; }"
        )
        self._compact = True
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(10, 6, 10, 7)
        self._grid.setHorizontalSpacing(6)
        self._grid.setVerticalSpacing(2)
        self.title = QLabel("轨迹信息")
        self.title.setStyleSheet(
            "color:#8ecae6; font-size:11px; font-weight:600; background:transparent;")
        self._names: Dict[str, QLabel] = {}
        self._values: Dict[str, QLabel] = {}
        for key in self._FIELDS:
            nl = QLabel(self._NAMES[key])
            nl.setStyleSheet(
                "color:#8fb3d1; font-size:11px; background:transparent;")
            vl = QLabel("--")
            vl.setStyleSheet(
                "color:#f1f7ff; font-size:12px; font-weight:600; background:transparent;")
            vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self._names[key] = nl
            self._values[key] = vl
        self._relayout()
        self.setFixedWidth(248)

    def set_compact(self, compact: bool, max_width: int = 0) -> None:
        if compact != self._compact:
            self._compact = compact
            self._relayout()
        self._grid.setContentsMargins(*((9, 5, 9, 6) if compact else (12, 8, 12, 9)))
        self._grid.setHorizontalSpacing(5 if compact else 8)
        self._grid.setVerticalSpacing(1 if compact else 4)
        name_size = 10 if compact else 11
        value_size = 11 if compact else 12
        for label in self._names.values():
            label.setStyleSheet(
                f"color:#8fb3d1; font-size:{name_size}px; background:transparent;")
        for label in self._values.values():
            label.setStyleSheet(
                f"color:#f1f7ff; font-size:{value_size}px; font-weight:600;"
                " background:transparent;")
        self.title.setStyleSheet(
            f"color:#8ecae6; font-size:{11 if compact else 12}px; font-weight:600;"
            " background:transparent;")
        width = (206 if self._compact else 420)
        if max_width > 0:
            width = min(width, max_width)
        width = max(150, width)
        if width != self.width():
            self.setFixedWidth(width)
        self.adjustSize()

    def _relayout(self) -> None:
        while self._grid.count():
            self._grid.takeAt(0)
        self._grid.addWidget(self.title, 0, 0, 1, 4 if not self._compact else 2)
        if self._compact:
            for row, key in enumerate(("time", "speed", "coord"), start=1):
                self._grid.addWidget(self._names[key], row, 0)
                self._grid.addWidget(self._values[key], row, 1)
            self._grid.setColumnStretch(0, 0)
            self._grid.setColumnStretch(1, 1)
            self._grid.setColumnStretch(2, 0)
            self._grid.setColumnStretch(3, 0)
        else:
            left = ("time", "speed", "heading", "coord")
            right = ("altitude", "satellites", "mileage", "duration")
            for row in range(4):
                lk, rk = left[row], right[row]
                self._grid.addWidget(self._names[lk], row + 1, 0)
                self._grid.addWidget(self._values[lk], row + 1, 1)
                self._grid.addWidget(self._names[rk], row + 1, 2)
                self._grid.addWidget(self._values[rk], row + 1, 3)
            self._grid.setColumnStretch(1, 1)
            self._grid.setColumnStretch(3, 1)
        for key in self._FIELDS:
            visible = (key in ("time", "speed", "coord")) if self._compact else True
            self._names[key].setVisible(visible)
            self._values[key].setVisible(visible)
        self.adjustSize()

    def update_from(self, model: TrajectoryModel, ts: float) -> None:
        pos = model.position_at(ts=ts) if ts > 0 else None
        times = model.times
        total_m = model.total_distance_m
        values = {
            "time": _fmt_full(ts) if ts > 0 else "--",
            "speed": f"{pos.speed:.1f} km/h" if pos else "--",
            "heading": f"{_compass(pos.heading)} {pos.heading:.0f}°" if pos else "--",
            "coord": f"{pos.lon:.6f}, {pos.lat:.6f}" if pos else "--",
            "altitude": f"{pos.altitude} m" if pos else "--",
            "satellites": f"{pos.satellites} 颗" if pos else "--",
            "mileage": (f"{pos.distance_m / 1000.0:.2f} / {total_m / 1000.0:.2f} km"
                        if pos else f"-- / {total_m / 1000.0:.2f} km"),
            "duration": (_fmt_dur(max(0.0, ts - times[0]), force_hour=True)
                         if (pos and times) else "--"),
        }
        for key, text in values.items():
            self._values[key].setText(text)


# ---------------------------------------------------------------------------
# 自绘进度条
# ---------------------------------------------------------------------------
class TrajectoryProgressBar(QWidget):
    """带报警刻度、悬停/拖动时间气泡的进度条; 松手才提交跳转。"""

    scrubPreview = Signal(float)
    scrubFinished = Signal()
    seekCommitted = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(30)
        self.setMinimumWidth(50)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setEnabled(False)
        self._ratio = 0.0
        self._preview: Optional[float] = None
        self._hover: Optional[float] = None
        self._dragging = False
        self._alarms: List[Tuple[float, float]] = []
        self._start_ts = 0.0
        self._duration = 0.0

    def set_state(self, ratio: float, alarms: List[Tuple[float, float]],
                  start_ts: float, duration: float) -> None:
        self._alarms = list(alarms)
        self._start_ts = start_ts
        self._duration = duration
        enabled = duration > 0 and start_ts > 0
        if self.isEnabled() != enabled:
            self.setEnabled(enabled)
        if not self._dragging:
            self._ratio = max(0.0, min(1.0, ratio))
        self.update()

    def _track_rect(self) -> QRectF:
        return QRectF(8.0, self.height() - 12.0, max(10.0, self.width() - 16.0), 6.0)

    def _ratio_at(self, x: float) -> float:
        r = self._track_rect()
        return max(0.0, min(1.0, (x - r.left()) / max(1.0, r.width())))

    def _x_at(self, ratio: float) -> float:
        r = self._track_rect()
        return r.left() + r.width() * max(0.0, min(1.0, ratio))

    def _time_at(self, ratio: float) -> str:
        if self._start_ts <= 0 or self._duration <= 0:
            return "--:--:--"
        return _fmt_clock(self._start_ts + ratio * self._duration)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.setFocus()
            self._dragging = True
            self._preview = self._ratio_at(event.position().x())
            self.scrubPreview.emit(self._preview)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self._dragging:
            self._preview = self._ratio_at(pos.x())
            self.scrubPreview.emit(self._preview)
            self.update()
            return
        if self.isEnabled():
            new_hover = self._ratio_at(pos.x())
            if self._hover is None or abs(new_hover - self._hover) > 1e-4:
                self._hover = new_hover
                self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            ratio = self._preview if self._preview is not None else self._ratio
            self._preview = None
            self.scrubFinished.emit()
            if self.isEnabled():
                self.seekCommitted.emit(ratio)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover is not None:
            self._hover = None
            self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        r = self._track_rect()
        enabled = self.isEnabled()
        # 轨道
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#132f4c") if enabled else QColor("#10243a"))
        painter.drawRoundedRect(r, 3.0, 3.0)
        shown = self._preview if self._preview is not None else self._ratio
        shown = max(0.0, min(1.0, shown))
        fill_w = r.width() * shown
        if fill_w > 0.5:
            painter.setBrush(QColor("#1d9bf0") if enabled else QColor("#3a5670"))
            painter.drawRoundedRect(QRectF(r.left(), r.top(), max(2.0, fill_w), r.height()),
                                    3.0, 3.0)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#2b628f") if enabled else QColor("#1c3a57"), 1))
        painter.drawRoundedRect(r, 3.0, 3.0)
        if self.hasFocus() and enabled:
            painter.setPen(QPen(QColor("#00c6ff"), 1.4))
            painter.drawRoundedRect(r.adjusted(-2, -3, 2, 3), 5.0, 5.0)
        # 报警刻度
        for ar, _ts in self._alarms:
            if not (0.0 <= ar <= 1.0):
                continue
            x = self._x_at(ar)
            painter.setPen(QPen(QColor("#ff615c"), 1.6))
            painter.drawLine(QPointF(x, r.top() - 4.0), QPointF(x, r.bottom() + 3.0))
        # 滑块
        tx = self._x_at(shown)
        radius = 6.5 if self._dragging else 5.5
        painter.setPen(QPen(QColor("#0a1628"), 1.0))
        painter.setBrush(QColor(0, 0, 0, 60))
        painter.drawEllipse(QPointF(tx, r.center().y() + 1.0), radius + 0.5, radius + 0.5)
        painter.setPen(QPen(QColor("#1d9bf0") if enabled else QColor("#56738f"), 2.0))
        painter.setBrush(QColor("#f4faff") if enabled else QColor("#9db2c7"))
        painter.drawEllipse(QPointF(tx, r.center().y()), radius, radius)
        # 悬停 / 拖动气泡
        active = self._preview if self._preview is not None else self._hover
        if active is not None and enabled:
            text = self._time_at(active)
            font = QFont()
            font.setPixelSize(10)
            font.setBold(True)
            painter.setFont(font)
            fm = QFontMetrics(font)
            tw = fm.horizontalAdvance(text)
            bw = tw + 14
            bh = 17
            bx = self._x_at(active) - bw / 2.0
            bx = max(2.0, min(self.width() - bw - 2.0, bx))
            by = 1.0
            painter.setPen(QPen(QColor(0, 168, 255, 110), 1))
            painter.setBrush(QColor(10, 26, 46, 240))
            painter.drawRoundedRect(QRectF(bx, by, bw, bh), 5, 5)
            painter.setPen(QColor("#d9ecff"))
            painter.drawText(QRectF(bx, by, bw, bh), Qt.AlignCenter, text)
        painter.end()


# ---------------------------------------------------------------------------
# 控制条
# ---------------------------------------------------------------------------
class TrajectoryControls(QWidget):
    playPauseClicked = Signal()
    prevClicked = Signal()
    nextClicked = Signal()
    expandClicked = Signal()
    speedChanged = Signal(float)
    scrubPreview = Signal(float)
    scrubFinished = Signal()
    seekCommitted = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TrajectoryControls")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(42)
        self.setStyleSheet(
            "QWidget#TrajectoryControls { background-color:#0a1a2e;"
            " border-top:1px solid #1a3a5c; }"
            "QToolButton { background:transparent; border:1px solid transparent;"
            " border-radius:6px; padding:2px; }"
            "QToolButton:hover { background:#16395a; border-color:#2b628f; }"
            "QToolButton:pressed { background:#1d4f78; }"
            "QToolButton:focus { border-color:#00a8ff; }"
            "QToolButton:disabled { background:transparent; }"
            "QComboBox { background:#132f4c; color:#e0e0e0; border:1px solid #1a3a5c;"
            " border-radius:4px; padding:2px 4px; font-size:11px; }"
            "QComboBox QAbstractItemView { background:#0d2137; color:#e0e0e0;"
            " selection-background-color:#00a8ff; }"
            "QLabel { color:#9cc4e4; font-size:11px; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 8, 4)
        layout.setSpacing(5)
        self._layout = layout

        self.btn_prev = self._tool_button("prev", "上一个报警点")
        self.btn_play = self._tool_button("play", "播放")
        self.btn_next = self._tool_button("next", "下一个报警点")
        self.btn_prev.clicked.connect(self.prevClicked.emit)
        self.btn_play.clicked.connect(self.playPauseClicked.emit)
        self.btn_next.clicked.connect(self.nextClicked.emit)

        self.progress = TrajectoryProgressBar()
        self.progress.scrubPreview.connect(self.scrubPreview.emit)
        self.progress.scrubFinished.connect(self.scrubFinished.emit)
        self.progress.seekCommitted.connect(self.seekCommitted.emit)

        self.lbl_time = QLabel("--:-- / --:--")
        self.lbl_mileage = QLabel("-- / -- km")
        self.lbl_mileage.setStyleSheet("color:#7fb3d5;")
        self.combo_speed = QComboBox()
        for value, text in SPEED_VALUES:
            self.combo_speed.addItem(text, value)
        self.combo_speed.setFocusPolicy(Qt.TabFocus)
        self.combo_speed.setToolTip("回放倍速")
        self.combo_speed.setAccessibleName("回放倍速")
        self.combo_speed.currentIndexChanged.connect(self._on_speed_index)
        self.btn_expand = self._tool_button("expand", "展开大窗口")
        self.btn_expand.clicked.connect(self.expandClicked.emit)

        layout.addWidget(self.btn_prev)
        layout.addWidget(self.btn_play)
        layout.addWidget(self.btn_next)
        layout.addWidget(self.progress, 1)
        layout.addWidget(self.lbl_time)
        layout.addWidget(self.lbl_mileage)
        layout.addWidget(self.combo_speed)
        layout.addWidget(self.btn_expand)
        self._compact = False
        self.set_compact(False)
        self.set_playing(False)

    def _tool_button(self, icon: str, tip: str) -> QToolButton:
        btn = QToolButton(self)
        btn.setIcon(_make_icon(icon))
        btn.setIconSize(QSize(18, 18))
        btn.setFixedSize(30, 30)
        btn.setFocusPolicy(Qt.TabFocus)
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)
        btn.setAutoRaise(False)
        return btn

    def _on_speed_index(self, _idx: int) -> None:
        value = self.combo_speed.currentData()
        if value is not None:
            self.speedChanged.emit(float(value))

    def set_playing(self, playing: bool) -> None:
        self.btn_play.setIcon(_make_icon("pause" if playing else "play"))
        tip = "暂停回放" if playing else "播放回放"
        self.btn_play.setToolTip(tip)
        self.btn_play.setAccessibleName(tip)

    def set_speed(self, speed: float) -> None:
        idx = self._speed_index(speed)
        if idx >= 0 and idx != self.combo_speed.currentIndex():
            self.combo_speed.blockSignals(True)
            self.combo_speed.setCurrentIndex(idx)
            self.combo_speed.blockSignals(False)

    @staticmethod
    def _speed_index(speed: float) -> int:
        best = -1
        best_diff = 1e9
        for i in range(len(SPEED_VALUES)):
            diff = abs(SPEED_VALUES[i][0] - speed)
            if diff < best_diff:
                best_diff = diff
                best = i
        return best if best_diff < 1e-3 else -1

    def set_alarm_nav(self, has_prev: bool, has_next: bool) -> None:
        self.btn_prev.setEnabled(has_prev)
        self.btn_next.setEnabled(has_next)

    def set_time_text(self, text: str) -> None:
        self.lbl_time.setText(text)

    def set_mileage_text(self, text: str) -> None:
        self.lbl_mileage.setText(text)

    def set_compact(self, compact: bool) -> None:
        self._compact = compact
        self.lbl_mileage.setVisible(not compact)
        self._layout.setSpacing(3 if compact else 5)
        self._layout.setContentsMargins(6 if compact else 8, 3, 6 if compact else 8, 4)
        size = 26 if compact else 30
        icon_size = QSize(16, 16) if compact else QSize(18, 18)
        for btn in (self.btn_prev, self.btn_play, self.btn_next, self.btn_expand):
            btn.setFixedSize(size, size)
            btn.setIconSize(icon_size)
        self.combo_speed.setFixedWidth(48 if compact else 58)

    def set_expandable(self, expandable: bool) -> None:
        self.btn_expand.setVisible(expandable)


# ---------------------------------------------------------------------------
# 轨迹视图
# ---------------------------------------------------------------------------
class TrajectoryView(QWidget):
    """信息卡 + 地图 + 控制条组合, 内嵌页签与展开窗口复用。"""

    seekRequested = Signal(int)
    playPauseRequested = Signal()
    speedRequested = Signal(float)
    expandRequested = Signal()

    def __init__(self, model: TrajectoryModel, client=None,
                 config_provider: Optional[Callable[[], Tuple[str, bool]]] = None,
                 show_expand: bool = True, parent=None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(220, 132)
        self.model = model
        self.map = TrajectoryMap(model, client, config_provider, self)
        self.map.setMinimumSize(160, 96)
        self.info_card = TrajectoryInfoCard(self.map)
        self.controls = TrajectoryControls(self)
        self.controls.set_expandable(show_expand)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.map, 1)
        layout.addWidget(self.controls, 0)

        self._preview_ts: Optional[float] = None
        self._scrubbing = False
        self._pending_seek = False
        self._seek_base_progress = (0.0, 0)
        self._card_visible = True
        self._compact_mode = True
        self._narrow = False

        self.controls.playPauseClicked.connect(self.playPauseRequested)
        self.controls.expandClicked.connect(self.expandRequested)
        self.controls.prevClicked.connect(self._go_prev_alarm)
        self.controls.nextClicked.connect(self._go_next_alarm)
        self.controls.speedChanged.connect(self.speedRequested)
        self.controls.scrubPreview.connect(self._on_scrub_preview)
        self.controls.scrubFinished.connect(self._on_scrub_finished)
        self.controls.seekCommitted.connect(self._on_seek_committed)
        self.map.alarmClicked.connect(self._on_alarm_clicked)

        model.changed.connect(self._refresh)
        self._refresh()
        self._update_responsive()

    # ---- 对外状态 ------------------------------------------------------
    def set_animation_allowed(self, allowed: bool) -> None:
        self.map.set_animation_allowed(allowed)

    def refresh_config(self) -> None:
        self.map.refresh_config()

    def set_compact_mode(self, compact: bool) -> None:
        self.controls.set_compact(compact)

    # ---- 内部刷新 ------------------------------------------------------
    def _duration_seconds(self) -> float:
        if self.model.total > 0:
            return float(self.model.total)
        rec = self.model.record
        if rec is not None:
            return float(getattr(rec, "duration", 0) or 0)
        return 0.0

    def _record_start(self) -> float:
        rec = self.model.record
        if rec is None:
            return 0.0
        return float(getattr(rec, "start_time", 0) or 0)

    def _ts_from_ratio(self, ratio: float) -> Optional[float]:
        dur = self._duration_seconds()
        start = self._record_start()
        if dur <= 0 or start <= 0:
            return None
        return start + max(0.0, min(1.0, ratio)) * dur

    def _display_ts(self) -> float:
        if self._preview_ts is not None:
            return self._preview_ts
        return self.model.current_ts()

    def _update_responsive(self) -> None:
        w, h = self.width(), self.height()
        narrow = w < 520
        self.controls.set_compact(w < 460)
        map_h = self.map.height()
        card_visible = map_h >= 104 and self.map.width() >= 200
        self._card_visible = card_visible
        self.info_card.setVisible(card_visible)
        compact_card = h < 250 or w < 620
        self._compact_mode = compact_card
        if card_visible:
            max_w = max(160, self.map.width() - 20)
            self.info_card.set_compact(compact_card, max_w)
            self.info_card.move(10, 10)
            self.map.set_content_margins(self.info_card.width() + 16, 16, 16, 16)
            self.map.set_avoid_rect(self.info_card.geometry())
        else:
            self.map.set_content_margins(12, 12, 12, 12)
            self.map.set_avoid_rect(QRect())
        self._narrow = narrow

    def _refresh(self) -> None:
        model = self.model
        if (self._pending_seek and not self._scrubbing
                and (model.wall_ts, model.elapsed) != self._seek_base_progress):
            self._pending_seek = False
            self._preview_ts = None
        dur = self._duration_seconds()
        start = self._record_start()
        cur_ts = model.current_ts()
        preview = self._preview_ts is not None
        display_ts = self._preview_ts if preview else cur_ts

        self.controls.set_playing(model.is_playing)
        self.controls.set_speed(model.speed)

        alarms: List[Tuple[float, float]] = []
        if dur > 0 and start > 0:
            for alarm in model.alarms:
                ar = max(0.0, min(1.0, (alarm.ts - start) / dur))
                alarms.append((ar, alarm.ts))
        ratio = model.progress_ratio()
        if preview and self._preview_ts is not None and dur > 0 and start > 0:
            ratio = max(0.0, min(1.0, (self._preview_ts - start) / dur))
        self.controls.progress.set_state(ratio, alarms, start, dur)

        # 时间 / 里程
        shown_dur = _fmt_dur(dur) if dur > 0 else "--:--"
        if dur > 0:
            cur_sec = max(0.0, display_ts - start) if (start > 0 and display_ts > 0) else 0.0
            cur_txt = _fmt_dur(cur_sec)
        else:
            cur_txt = "--:--"
        if getattr(self, "_narrow", False):
            self.controls.set_time_text(cur_txt if dur > 0 else "--:--")
        else:
            self.controls.set_time_text(f"{cur_txt} / {shown_dur}")
        pos = model.position_at(ts=display_ts) if display_ts > 0 else None
        total_km = model.total_distance_m / 1000.0
        if pos is not None:
            self.controls.set_mileage_text(
                f"{pos.distance_m / 1000.0:.2f} / {total_km:.2f} km")
        else:
            self.controls.set_mileage_text(f"-- / {total_km:.2f} km")

        # 报警点前后跳转可用性
        has_alarms = bool(model.alarms)
        self.controls.set_alarm_nav(
            bool(has_alarms and model.prev_alarm(display_ts) is not None),
            bool(has_alarms and model.next_alarm(display_ts) is not None),
        )

        # 信息卡与地图避让 (无轨迹时隐藏, 避免遮挡空状态)
        has_points = model.has_points()
        self.info_card.setVisible(self._card_visible and has_points)
        if self._card_visible and has_points:
            self.info_card.update_from(model, display_ts)
        if preview:
            self.map.set_preview_ts(self._preview_ts)
        else:
            self.map.set_preview_ts(None)

    def _on_scrub_preview(self, ratio: float) -> None:
        ts = self._ts_from_ratio(ratio)
        if ts is None:
            return
        self._scrubbing = True
        self._pending_seek = False
        self._preview_ts = ts
        self._refresh()

    def _on_scrub_finished(self) -> None:
        self._scrubbing = False

    def _on_seek_committed(self, ratio: float) -> None:
        ts = self._ts_from_ratio(ratio)
        if ts is None:
            self._preview_ts = None
            self._refresh()
            return
        # 松手后旋钮停在目标位置, 等录像新进度到达再切回真实进度
        self._scrubbing = False
        self._preview_ts = ts
        self._seek_base_progress = (self.model.wall_ts, self.model.elapsed)
        self._pending_seek = True
        self._refresh()
        self.seekRequested.emit(int(round(ts)))

    def _go_prev_alarm(self) -> None:
        cur = self._display_ts()
        prev = self.model.prev_alarm(cur)
        if prev is not None:
            self.seekRequested.emit(int(round(prev)))

    def _go_next_alarm(self) -> None:
        cur = self._display_ts()
        nxt = self.model.next_alarm(cur)
        if nxt is not None:
            self.seekRequested.emit(int(round(nxt)))

    def _on_alarm_clicked(self, ts: float) -> None:
        self.seekRequested.emit(int(round(ts)))

    def shutdown(self) -> None:
        self.map.shutdown()

    # ---- 事件 ----------------------------------------------------------
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_responsive()
        self._refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.map.refresh_config()
        self._refresh()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key_Space and not event.isAutoRepeat():
            self.playPauseRequested.emit()
            event.accept()
            return
        if key in (Qt.Key_Left, Qt.Key_Right):
            dur = self._duration_seconds()
            start = self._record_start()
            if dur > 0 and start > 0:
                step = max(1.0, min(10.0, dur * 0.02))
                if key == Qt.Key_Left:
                    step = -step
                target = max(start, min(start + dur, self._display_ts() + step))
                self.seekRequested.emit(int(round(target)))
            event.accept()
            return
        super().keyPressEvent(event)


# ---------------------------------------------------------------------------
# 展开窗口
# ---------------------------------------------------------------------------
class TrajectoryWindow(QWidget):
    """非模态大尺寸轨迹窗口: 与内嵌视图共享模型与面板播放状态。"""

    seekRequested = Signal(int)
    playPauseRequested = Signal()
    speedRequested = Signal(float)
    closed = Signal()

    def __init__(self, model: TrajectoryModel, client=None,
                 config_provider: Optional[Callable[[], Tuple[str, bool]]] = None,
                 parent=None) -> None:
        super().__init__(parent, Qt.Window)
        self.setObjectName("TrajectoryWindowRoot")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowTitle("轨迹回放")
        self.setStyleSheet(
            "QWidget#TrajectoryWindowRoot { background-color:#0a1628; }"
            "QLabel#TrajWinTitle { color:#e6f1ff; font-size:15px; font-weight:600; }"
            "QLabel#TrajWinSub { color:#8ecae6; font-size:12px; }"
            "QLabel#TrajWinHint { color:#5a7a94; font-size:11px; }"
            "QPushButton#AlarmToggle { background:#132f4c; color:#8ecae6;"
            " border:1px solid #1a3a5c; border-radius:4px; padding:4px 10px;"
            " font-size:12px; text-align:left; }"
            "QPushButton#AlarmToggle:hover { background:#1a3f63; color:#e0e0e0; }"
            "QTableWidget { background:#0d2137; alternate-background-color:#102a45;"
            " color:#e0e0e0; gridline-color:#1a3a5c; border:1px solid #1a3a5c;"
            " font-size:12px; }"
            "QHeaderView::section { background:#132f4c; color:#8ecae6;"
            " border:none; border-right:1px solid #1a3a5c; padding:4px 6px; }"
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QWidget()
        header.setStyleSheet("background:#0d2137; border-bottom:1px solid #1a3a5c;")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 8, 14, 8)
        hl.setSpacing(12)
        self.lbl_title = QLabel("轨迹回放")
        self.lbl_title.setObjectName("TrajWinTitle")
        self.lbl_sub = QLabel("")
        self.lbl_sub.setObjectName("TrajWinSub")
        hint = QLabel("Esc 关闭  ·  ←→ 逐步定位  ·  空格 播放/暂停")
        hint.setObjectName("TrajWinHint")
        hl.addWidget(self.lbl_title)
        hl.addWidget(self.lbl_sub, 1)
        hl.addWidget(hint)
        root.addWidget(header)

        self.view = TrajectoryView(model, client, config_provider,
                                   show_expand=False, parent=self)
        self.view.seekRequested.connect(self.seekRequested.emit)
        self.view.playPauseRequested.connect(self.playPauseRequested.emit)
        self.view.speedRequested.connect(self.speedRequested.emit)
        root.addWidget(self.view, 1)

        # 可折叠报警表
        alarm_bar = QWidget()
        alarm_bar.setStyleSheet("background:#0a1a2e; border-top:1px solid #1a3a5c;")
        av = QVBoxLayout(alarm_bar)
        av.setContentsMargins(10, 6, 10, 6)
        av.setSpacing(4)
        self.btn_alarm_toggle = QPushButton("报警记录 (0) ▾")
        self.btn_alarm_toggle.setObjectName("AlarmToggle")
        self.btn_alarm_toggle.setCheckable(True)
        self.btn_alarm_toggle.setChecked(False)
        self.btn_alarm_toggle.setFixedWidth(180)
        self.btn_alarm_toggle.toggled.connect(self._toggle_alarms)
        av.addWidget(self.btn_alarm_toggle)
        self.alarm_table = QTableWidget(0, 5)
        self.alarm_table.setHorizontalHeaderLabels(["时间", "通道", "报警类型", "状态", "持续"])
        self.alarm_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.alarm_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.alarm_table.setAlternatingRowColors(True)
        self.alarm_table.verticalHeader().setVisible(False)
        self.alarm_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.alarm_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.alarm_table.setFixedHeight(128)
        self.alarm_table.setVisible(False)
        self.alarm_table.cellDoubleClicked.connect(self._alarm_double_clicked)
        av.addWidget(self.alarm_table)
        root.addWidget(alarm_bar)
        self.setMinimumSize(560, 380)

    def set_record_info(self, text: str) -> None:
        self.lbl_sub.setText(text)

    def _toggle_alarms(self, checked: bool) -> None:
        self.alarm_table.setVisible(checked)
        count = self.alarm_table.rowCount()
        self.btn_alarm_toggle.setText(
            f"报警记录 ({count}) {'▾' if checked else '▸'}")

    def refresh_alarms(self, source: QTableWidget) -> None:
        """镜像 DiskEvents 报警表内容, 保持与页签一致。"""
        rows = source.rowCount()
        self.alarm_table.setRowCount(rows)
        for r in range(rows):
            hidden = source.isRowHidden(r)
            self.alarm_table.setRowHidden(r, hidden)
            for c in range(min(5, source.columnCount())):
                src = source.item(r, c)
                text = src.text() if src is not None else ""
                item = QTableWidgetItem(text)
                if c == 2 and src is not None:
                    item.setForeground(src.foreground())
                if c == 0 and src is not None:
                    item.setData(Qt.UserRole, src.data(Qt.UserRole))
                self.alarm_table.setItem(r, c, item)
        checked = self.btn_alarm_toggle.isChecked()
        self.btn_alarm_toggle.setText(
            f"报警记录 ({rows}) {'▾' if checked else '▸'}")

    def _alarm_double_clicked(self, row: int, _col: int) -> None:
        item = self.alarm_table.item(row, 0)
        if item is None:
            return
        ts = item.data(Qt.UserRole)
        try:
            if ts is not None:
                self.seekRequested.emit(int(round(float(ts))))
        except (TypeError, ValueError):
            pass

    def show_expanded(self) -> None:
        self.showMaximized()
        self.raise_()
        self.activateWindow()
        self.view.refresh_config()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        super().closeEvent(event)
        self.closed.emit()
