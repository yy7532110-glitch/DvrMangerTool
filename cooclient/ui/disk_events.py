"""逐帧报警与轨迹页签。

- 轨迹视图由 TrajectoryView 提供, 进度跟随录像播放时间;
- 播放时由解码线程实时回传 GPS/报警帧: GPS 点累积成轨迹, 光标随录像进度移动;
- 报警表保留原有筛选/状态/双击定位录像行为, 放在轨迹下方并可折叠;
- 轨迹数据按记录累积, 同一记录内暂停/跳转/停止不清空, 切换记录才清空。
"""

from __future__ import annotations

import datetime
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import diskread
from .trajectory_model import TrajectoryModel
from .trajectory_view import TrajectoryView, TrajectoryWindow


def _fmt_time(ts: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(
            ts, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OSError, OverflowError):
        return str(ts)


def _record_key(record) -> Optional[tuple]:
    if record is None:
        return None
    return (
        getattr(record, "record_id", None),
        getattr(record, "chn", None),
        getattr(record, "start_time", None),
        getattr(record, "end_time", None),
    )


class DiskEvents(QWidget):
    seek = Signal(int)
    playPauseRequested = Signal()
    speedRequested = Signal(float)

    def __init__(self, video, map_client=None, config_provider=None) -> None:
        super().__init__()
        self._map_client = map_client
        self._config_provider = config_provider
        self.record = None
        self.active = {}
        self.starts = set()
        self.last_fix = None
        self._window: Optional[TrajectoryWindow] = None

        # ---- 轨迹区 ----
        self.model = TrajectoryModel(self)
        self.view = TrajectoryView(self.model, client=map_client,
                                   config_provider=config_provider, parent=self)
        self.track = self.view.map
        self.view.seekRequested.connect(self.seek.emit)
        self.view.playPauseRequested.connect(self.playPauseRequested.emit)
        self.view.speedRequested.connect(self.speedRequested.emit)
        self.view.expandRequested.connect(self.expand)

        # ---- 报警区 ----
        self.badge = QLabel(video)
        self.badge.setStyleSheet(
            "background:#b91c1c; color:#ffffff; padding:3px 8px;"
            " border-radius:4px; font-weight:600;")
        self.badge.hide()
        self.filter = QComboBox()
        self.filter.addItem("全部报警", 0)
        for mask, name in diskread.ALARM_TYPE_BITS:
            self.filter.addItem(name, mask)
        self.filter.currentIndexChanged.connect(self._filter_rows)
        self.info = QLabel()
        self.info.setWordWrap(True)
        self.info.setStyleSheet("color:#8ecae6; font-size:11px;")
        self.btn_collapse = QPushButton("收起 ▴")
        self.btn_collapse.setCheckable(True)
        self.btn_collapse.setToolTip("展开/收起报警列表")
        self.btn_collapse.setStyleSheet(
            "QPushButton { background:#132f4c; color:#8ecae6;"
            " border:1px solid #1a3a5c; border-radius:4px; padding:2px 8px;"
            " font-size:11px; }"
            "QPushButton:hover { background:#1a3f63; color:#e0e0e0; }")
        self.btn_collapse.toggled.connect(self._toggle_collapse)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(6)
        header.addWidget(self.filter)
        header.addWidget(self.badge)
        header.addWidget(self.info, 1)
        header.addWidget(self.btn_collapse)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["时间", "通道", "报警类型", "状态", "持续"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.table.cellDoubleClicked.connect(self._jump)
        self.table.setToolTip("双击定位至报警前 5 秒，物理块直读不支持跳转")
        self.table.setMinimumHeight(42)

        alarm_panel = QWidget()
        av = QVBoxLayout(alarm_panel)
        av.setContentsMargins(4, 4, 4, 2)
        av.setSpacing(4)
        av.addLayout(header)
        av.addWidget(self.table, 1)

        self._splitter = QSplitter(Qt.Vertical)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.addWidget(self.view)
        self._splitter.addWidget(alarm_panel)
        self._splitter.setStretchFactor(0, 3)
        self._splitter.setStretchFactor(1, 2)
        self._splitter.setSizes([240, 130])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._splitter)
        self.reset()

    # ---- 折叠 ----------------------------------------------------------
    def _toggle_collapse(self, collapsed: bool) -> None:
        self.table.setVisible(not collapsed)
        self.btn_collapse.setText("展开 ▾" if collapsed else "收起 ▴")

    # ---- 重置与清空 ----------------------------------------------------
    def _reset_alarm_state(self) -> None:
        self.active = {}
        self.starts.clear()
        self.last_fix = None
        self.table.setRowCount(0)
        self.badge.hide()
        if self.model.has_points():
            p = self.model.points[-1]
            self.info.setText(self._format_point(p))
        else:
            self.info.setText("等待 GPS 数据")
        self._refresh_alarm_views()

    def reset(self, record=None) -> None:
        """记录切换时清空轨迹; 同一记录或停止时保留已采集轨迹。"""
        old_key = _record_key(self.model.record)
        if record is None:
            self._reset_alarm_state()
            self.model.set_playback_state("stopped")
            self._refresh_window_info()
            return
        self.record = record
        new_key = _record_key(record)
        self.model.set_record(record)
        if new_key != old_key:
            self.close_expanded()
        self._reset_alarm_state()
        self._refresh_window_info()

    def clear_track(self) -> None:
        """切换分区/重新检索时彻底清空轨迹与报警。"""
        self.close_expanded()
        self.record = None
        self.model.set_record(None)
        self._reset_alarm_state()
        self._refresh_window_info()

    def shutdown(self) -> None:
        if self._window is not None:
            self._window.close()
            self._window.deleteLater()
            self._window = None
        self.view.shutdown()

    # ---- 播放状态推送 --------------------------------------------------
    def set_progress(self, wall_ts, elapsed=None, total=None) -> None:
        self.model.set_progress(wall_ts, elapsed, total)

    def set_playback_state(self, state: str) -> None:
        self.model.set_playback_state(state)

    def set_speed(self, speed: float) -> None:
        self.model.set_speed(speed)

    # ---- 报警 ----------------------------------------------------------
    def _filter_rows(self) -> None:
        for row in range(self.table.rowCount()):
            self._filter_row(row)
        self._refresh_alarm_views()

    def _filter_row(self, row: int) -> None:
        mask = self.filter.currentData()
        bits = int(self.table.item(row, 2).data(Qt.UserRole))
        self.table.setRowHidden(row, bool(mask and not (bits & mask)))

    def _jump(self, row: int, column: int) -> None:
        if self.record and self.table.item(row, 0):
            self.seek.emit(max(self.record.start_time,
                               self.table.item(row, 0).data(Qt.UserRole) - 5))

    @staticmethod
    def _format_point(p) -> str:
        return (f"经度 {p.lon:.6f}   纬度 {p.lat:.6f}   "
                f"{p.speed:.2f} km/h   航向 {p.heading:.1f}°   "
                f"海拔 {p.altitude} m   卫星 {p.satellites}")

    def ingest(self, stamp, channel, item) -> None:
        if isinstance(item, diskread.GpsFix):
            self.last_fix = stamp
            self.model.add_point(stamp, item)
            p = self.model.points[-1] if self.model.has_points() else None
            if p is not None:
                self.info.setText(self._format_point(p))
            return
        if not isinstance(item, diskread.AlarmFrame):
            return
        key = (channel, item.mask, item.special)
        if item.started and key in self.active:
            return
        if not item.started and key in self.active:
            row, start = self.active.pop(key)
            self.table.item(row, 3).setText("已结束")
            if stamp >= start:
                self.table.item(row, 4).setText(f"{stamp - start:.2f} s")
            self._refresh_alarm_views()
        else:
            row = self.table.rowCount()
            self.table.insertRow(row)
            clock = (_fmt_time(stamp)[11:]
                     if self.record else f"+{stamp:.1f} s")
            name = ('特殊 · ' if item.special else '') + diskread.format_alarm_type(item.mask)
            values = [clock, f"CH{channel + 1:02d}", name,
                      '开始' if item.started else '仅结束', '未配对']
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
            self.table.item(row, 0).setData(Qt.UserRole, int(stamp))
            self.table.item(row, 2).setData(Qt.UserRole, str(item.mask))
            self.table.item(row, 2).setToolTip(
                f"0x{item.mask:X} · 附加数据 {len(item.extra)} 字节")
            self._filter_row(row)
            if item.started:
                self.active[key] = (row, stamp)
                if self.record:
                    self.starts.add(int(stamp))
                self.model.add_alarm(stamp, name)
            self._refresh_alarm_views()
        self.badge.setText(' / '.join(
            diskread.format_alarm_type(key[1]) for key in self.active))
        self.badge.adjustSize()
        self.badge.setVisible(bool(self.active))

    # ---- 展开窗口 ------------------------------------------------------
    def _record_info(self) -> str:
        rec = self.model.record
        if rec is None:
            return "尚未开始回放"
        chn = int(getattr(rec, "chn", 0) or 0)
        start = float(getattr(rec, "start_time", 0) or 0)
        end = float(getattr(rec, "end_time", 0) or 0)
        if start > 0 and end > 0:
            return (f"CH{chn + 1:02d}   {_fmt_time(start)} ~ "
                    f"{_fmt_time(end)[11:]}")
        return f"CH{chn + 1:02d}"

    def _refresh_window_info(self) -> None:
        if self._window is not None:
            self._window.set_record_info(self._record_info())

    def _refresh_alarm_views(self) -> None:
        if self._window is not None:
            self._window.refresh_alarms(self.table)

    def expand(self) -> None:
        if self._window is None:
            self._window = TrajectoryWindow(
                self.model, client=self._map_client,
                config_provider=self._config_provider, parent=self)
            self._window.seekRequested.connect(self.seek.emit)
            self._window.playPauseRequested.connect(self.playPauseRequested.emit)
            self._window.speedRequested.connect(self.speedRequested.emit)
            self._window.closed.connect(self._on_window_closed)
        self._window.set_record_info(self._record_info())
        self._window.refresh_alarms(self.table)
        self.view.set_animation_allowed(False)
        self._window.show_expanded()

    def _on_window_closed(self) -> None:
        self.view.set_animation_allowed(True)
        self.view.refresh_config()

    def close_expanded(self) -> None:
        if self._window is not None and self._window.isVisible():
            self._window.close()
