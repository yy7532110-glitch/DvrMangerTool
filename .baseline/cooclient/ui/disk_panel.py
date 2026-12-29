"""本地回放：录像分区回放与检索面板 (参考 MDVRPlayer 界面与交互设计)。

功能特性:
  1. 顶部分区工具栏: 物理磁盘/分区枚举、容量与偏移信息、录像天数与坏块统计。
  2. 左侧双模式检索侧边栏 (QTabWidget):
     - 『按时间搜索』: 录像日历高亮 (DR_GetDateInfo) + 起止时间 + 通道 + 常规/报警位掩码筛选
       (调用 DR_Search 快速定位索引记录)。
     - 『块搜索』: 扫描底层物理存储块 (DR_GetUnitList) 与损坏块 (DR_GetBadUnitList),
       支持块号过滤、单击展开块内片段与事件 (DR_SearchUnit), 以及忽略损坏索引的
       『物理块直读回放 / 整块导出MP4』(DR_StartUnitRead)。
  3. 右上播放器与 MDVRPlayer 风格时间轴/控制栏:
     - 画面 OSD 信息条 (模式/通道/编码/分辨率/帧率/码率/报警状态) + 双击/按钮全屏。
     - 24 小时可视化彩色时间轴 (常规绿/报警红/不完整黄), 支持悬停看时间与点击按时间定位 (DR_SeekTime)。
     - 播放/暂停、停止、上一段/下一段、单帧步进、0.25X~8X 倍速、只播I帧、声音开关、抓拍。
  4. 右下多标签数据与导出区:
     - 『录像列表』: 勾选列(全选/反选)、物理块号/段号解码、片段完整性状态、报警描述、单个/批量 MP4 转换导出。
     - 『报警事件』: 展示块内或片段关联的报警事件列表, 双击事件直接跳转对应时间点回放。
"""

from __future__ import annotations

import datetime
import os
import threading
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QDate, QDateTime, QPoint, QRect, QTime, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QImage,
    QMouseEvent,
    QPainter,
    QPen,
    QTextCharFormat,
)
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .. import diskread
from ..config import AppSettings
from ..disk_player import DiskPlayer
from ..ffmpeg_locate import find_ffmpeg
from ..platform_util import relaunch_as_admin
from .play_view import FrameBridge, FullscreenPlayer, VideoWidget
from .playback_grid import PlaybackGrid
from .disk_events import DiskEvents

THEME = {
    "bg_dark": "#0a1628",
    "bg_panel": "#0d2137",
    "bg_card": "#132f4c",
    "border": "#1a3a5c",
    "accent": "#00a8ff",
    "accent_hover": "#00c6ff",
    "text_primary": "#e0e0e0",
    "text_secondary": "#8ecae6",
    "text_muted": "#5a7a94",
    "success": "#00d68f",
    "warning": "#ffb800",
    "danger": "#ff4757",
}

SPEED_OPTIONS: List[Tuple[str, float]] = [
    ("0.25X", 0.25),
    ("0.5X", 0.5),
    ("1X", 1.0),
    ("2X", 2.0),
    ("4X", 4.0),
    ("8X", 8.0),
]


def _neutralize_weekend(cal: QCalendarWidget) -> None:
    """取消周六/周日的红色标注。

    QCalendarWidget 默认把周末的前景渲染成纯红 (Qt 内置行为, 与样式表无关),
    在深色主题下格外刺眼。这里把周六/周日的前景色覆盖成常规文字色,
    使其与周一至周五保持一致; 录像日期的绿色高亮不受影响
    (那是按具体日期 setDateTextFormat 设置的背景色)。
    """
    fmt = QTextCharFormat()
    fmt.setForeground(QColor(THEME["text_primary"]))
    cal.setWeekdayTextFormat(Qt.Saturday, fmt)
    cal.setWeekdayTextFormat(Qt.Sunday, fmt)


def _fmt_time(ts: int) -> str:
    """设备时间戳 (墙钟直接存为 UTC time_t) -> 'YYYY-MM-DD HH:MM:SS'。"""
    if ts <= 0:
        return "-"
    try:
        return datetime.datetime.fromtimestamp(
            ts, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OSError, OverflowError):
        return str(ts)


def _fmt_hms(seconds: int) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


def _qdt_to_wall_ts(qdt: QDateTime) -> int:
    """将界面选择的墙钟日期时间转为与设备一致的无偏移 time_t 秒。"""
    d = qdt.date()
    t = qdt.time()
    dt = datetime.datetime(
        d.year(), d.month(), d.day(),
        t.hour(), t.minute(), t.second(),
        tzinfo=datetime.timezone.utc,
    )
    return int(dt.timestamp())


class DiskTimelineWidget(QWidget):
    """MDVRPlayer 风格可视化录像时间轴 (支持常规/报警色块分布与点击按时间定位)。"""

    time_clicked = Signal(int)  # 发射用户点击的目标墙钟时间戳 (秒)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self._records: List[diskread.Record] = []
        self.alarm_times = set()
        self._span_start: int = 0
        self._span_end: int = 86400
        self._playhead_ts: int = 0

    def set_records(self, records: List[diskread.Record],
                    prefer_day: Optional[datetime.date] = None) -> None:
        self._records = records or []
        valid = [r for r in self._records if r.start_time > 0 and r.end_time >= r.start_time]
        if valid:
            min_ts = min(r.start_time for r in valid)
            max_ts = max(r.end_time for r in valid)
            # 若跨度在单日内, 对齐到当天 00:00:00 ~ 23:59:59 (经典 24h 时间轴)
            d0 = datetime.datetime.fromtimestamp(min_ts, tz=datetime.timezone.utc).date()
            d1 = datetime.datetime.fromtimestamp(max_ts, tz=datetime.timezone.utc).date()
            if d0 == d1:
                day_start = int(datetime.datetime(
                    d0.year, d0.month, d0.day, 0, 0, 0,
                    tzinfo=datetime.timezone.utc).timestamp())
                self._span_start = day_start
                self._span_end = day_start + 86400
            else:
                pad = max(60, int((max_ts - min_ts) * 0.02))
                self._span_start = min_ts - pad
                self._span_end = max(min_ts + 60, max_ts + pad)
        else:
            d = prefer_day or datetime.date.today()
            day_start = int(datetime.datetime(
                d.year, d.month, d.day, 0, 0, 0,
                tzinfo=datetime.timezone.utc).timestamp())
            self._span_start = day_start
            self._span_end = day_start + 86400
        self.update()

    def set_playhead(self, wall_ts: int) -> None:
        if wall_ts != self._playhead_ts:
            self._playhead_ts = wall_ts
            self.update()

    def _bar_rect(self) -> QRect:
        return QRect(10, 4, max(20, self.width() - 20), 22)

    def _x_to_ts(self, x: int) -> int:
        r = self._bar_rect()
        span = max(1, self._span_end - self._span_start)
        ratio = max(0.0, min(1.0, (x - r.left()) / max(1, r.width())))
        return int(self._span_start + ratio * span)

    def _ts_to_x(self, ts: int) -> int:
        r = self._bar_rect()
        span = max(1, self._span_end - self._span_start)
        ratio = max(0.0, min(1.0, (ts - self._span_start) / span))
        return int(r.left() + ratio * r.width())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.LeftButton and self._records:
            ts = self._x_to_ts(int(event.position().x()))
            self.time_clicked.emit(ts)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        ts = self._x_to_ts(int(event.position().x()))
        QToolTip.showText(
            event.globalPosition().toPoint(),
            f"点击定位至: {_fmt_time(ts)}",
            self,
        )
        super().mouseMoveEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.fillRect(self.rect(), QColor(THEME["bg_panel"]))

        bar = self._bar_rect()
        p.fillRect(bar, QColor("#07111f"))
        p.setPen(QPen(QColor(THEME["border"]), 1))
        p.drawRect(bar)

        # 绘制各录像段色块: 常规绿, 不完整黄, 报警红(最上层)
        span = max(1, self._span_end - self._span_start)
        if span > 0 and self._records:
            normal_recs = [r for r in self._records if r.alarm_type == 0]
            alarm_recs = [r for r in self._records if r.alarm_type != 0]
            for grp, is_alarm in ((normal_recs, False), (alarm_recs, True)):
                for r in grp:
                    if r.end_time < self._span_start or r.start_time > self._span_end:
                        continue
                    x1 = self._ts_to_x(max(self._span_start, r.start_time))
                    x2 = self._ts_to_x(min(self._span_end, max(r.start_time + 1, r.end_time)))
                    w = max(2, x2 - x1)
                    if is_alarm:
                        col = QColor(THEME["danger"])
                    elif r.record_type != 0:
                        col = QColor(THEME["warning"])
                    else:
                        col = QColor(THEME["success"])
                    p.fillRect(QRect(x1, bar.top() + 2, w, bar.height() - 3), col)

        # 绘制刻度线 (24h 模式画 00..24 整点刻度, 跨天画 8 等分刻度)
        font = QFont()
        font.setPixelSize(10)
        p.setFont(font)
        is_24h = (self._span_end - self._span_start) == 86400
        ticks = 24 if is_24h else 8
        for i in range(ticks + 1):
            x = bar.left() + int(bar.width() * i / ticks)
            major = (i % 2 == 0) if is_24h else True
            p.setPen(QPen(QColor("#284b6e" if major else "#19324d"), 1))
            p.drawLine(x, bar.bottom(), x, bar.bottom() + (5 if major else 3))
            if major:
                p.setPen(QColor(THEME["text_muted"]))
                if is_24h:
                    lbl = f"{i:02d}:00"
                else:
                    ts_tick = self._span_start + int(span * i / ticks)
                    lbl = _fmt_time(ts_tick)[5:16]
                lx = max(2, min(self.width() - 38, x - 16))
                p.drawText(lx, self.height() - 4, lbl)

        p.setPen(QPen(QColor('#ff615c'), 3))
        for stamp in self.alarm_times:
            if self._span_start <= stamp <= self._span_end:
                px = self._ts_to_x(stamp)
                p.drawLine(px, bar.top(), px, bar.bottom())

        # 绘制播放指针
        if self._span_start <= self._playhead_ts <= self._span_end:
            px = self._ts_to_x(self._playhead_ts)
            p.setPen(QPen(QColor("#ffffff"), 2))
            p.drawLine(px, bar.top() - 2, px, bar.bottom() + 6)
        p.end()


class DiskPanel(QWidget):
    """本地回放: 录像分区读取与回放面板 (对齐 MDVRPlayer 时间搜索 + 块搜索双模式)。"""

    status_text = Signal(str)
    _parts_loaded = Signal(list)
    _meta_loaded = Signal(list, list, list)     # (dates, units, bad_units)
    _search_loaded = Signal(str, list, list)    # (source_label, records, events)
    # 播放回调: 带格子索引, 由解码线程 emit -> 主线程槽 (跨线程必须走 Signal)
    _cell_progress = Signal(int, int, int, int)  # (cell_idx, wall_ts, elapsed, total)
    _metadata = Signal(object, float, object, object)
    _cell_info = Signal(int, dict)               # (cell_idx, stream_info)
    _cell_state = Signal(int, str)               # (cell_idx, state)
    _export_progress = Signal(int, int, str)    # (done_idx, total_cnt, current_msg)
    _export_finished = Signal(int, int, str)    # (ok_cnt, total_cnt, out_path)
    _error = Signal(str)
    _need_admin = Signal(str)                   # 需要管理员权限 (读取裸盘)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._settings = AppSettings()
        self.ffmpeg = self._settings.effective_ffmpeg(find_ffmpeg()) or find_ffmpeg()

        self._parts: List[diskread.Partition] = []
        self._dates: List[datetime.date] = []
        self._all_units: List[diskread.Unit] = []
        self._filtered_units: List[diskread.Unit] = []
        self._bad_units: List[diskread.Unit] = []
        self._recs: List[diskread.Record] = []
        self._events: List[diskread.AlarmEvent] = []

        self._part_idx: int = 0
        self._current_rec_idx: int = -1
        self._active_unit_id: Optional[int] = None
        self._playing_mode: str = ""  # 'record' | 'unit'
        self._fs: Optional[FullscreenPlayer] = None
        self._export_cancel = False
        self._last_wall_ts: int = 0
        self._parts_loading = False   # 分区扫描中, 防止重复触发

        self._build_ui()
        self._wire()

    # ================================================================== UI 构建
    def _build_ui(self) -> None:
        self.setObjectName("DiskPanelRoot")
        self.setStyleSheet(f"""
            QWidget#DiskPanelRoot {{
                background-color: {THEME['bg_dark']};
            }}
            QFrame#diskTopBar, QFrame#diskLeftPane, QFrame#diskCtrlBar {{
                background-color: {THEME['bg_panel']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
            }}
            QLabel {{
                color: {THEME['text_secondary']};
                font-size: 12px;
            }}
            QComboBox, QDateTimeEdit, QLineEdit {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 4px 6px;
                font-size: 12px;
            }}
            QComboBox QAbstractItemView {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                selection-background-color: {THEME['accent']};
            }}
            QCheckBox {{
                color: {THEME['text_secondary']};
                font-size: 12px;
                spacing: 4px;
            }}
            QPushButton {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 5px 10px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {THEME['accent']};
                color: #ffffff;
                border-color: {THEME['accent']};
            }}
            QPushButton:disabled {{
                color: {THEME['text_muted']};
            }}
            QPushButton#primaryBtn {{
                background-color: {THEME['accent']};
                color: #ffffff;
                border: none;
                font-weight: bold;
                padding: 6px 12px;
            }}
            QPushButton#primaryBtn:hover {{
                background-color: {THEME['accent_hover']};
            }}
            QTabWidget::pane {{
                background-color: {THEME['bg_panel']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
            }}
            QTabBar::tab {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                border: 1px solid {THEME['border']};
                padding: 6px 14px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                font-size: 12px;
                font-weight: bold;
            }}
            QTabBar::tab:selected {{
                background-color: {THEME['accent']};
                color: #ffffff;
            }}
            QTableWidget {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                gridline-color: {THEME['border']};
                alternate-background-color: {THEME['bg_card']};
                border: 1px solid {THEME['border']};
                font-size: 12px;
            }}
            QTableWidget::item:selected {{
                background-color: {THEME['accent']};
                color: #ffffff;
            }}
            QHeaderView::section {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                padding: 5px 6px;
                border: none;
                border-bottom: 1px solid {THEME['border']};
                border-right: 1px solid {THEME['border']};
                font-size: 12px;
            }}
            QProgressBar {{
                background-color: {THEME['bg_card']};
                border: 1px solid {THEME['border']};
                border-radius: 3px;
                text-align: center;
                color: {THEME['text_primary']};
                font-size: 11px;
            }}
            QProgressBar::chunk {{
                background-color: {THEME['accent']};
            }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # ---- 1. 顶部磁盘/分区状态栏 ----
        root.addWidget(self._build_top_bar())

        # ---- 2. 主体左右分割: 左侧双模式搜索 + 右侧播放器与结果表 ----
        main_split = QSplitter(Qt.Horizontal)
        main_split.addWidget(self._build_left_sidebar())
        main_split.addWidget(self._build_right_workspace())
        main_split.setStretchFactor(0, 0)
        main_split.setStretchFactor(1, 1)
        main_split.setSizes([320, 980])
        root.addWidget(main_split, 1)

    def _build_top_bar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("diskTopBar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 6, 10, 6)
        h.setSpacing(8)

        self.btn_refresh = QPushButton("🔄 刷新磁盘分区")
        self.btn_refresh.setObjectName("primaryBtn")
        h.addWidget(self.btn_refresh)

        h.addWidget(QLabel("录像介质:"))
        self.combo_part = QComboBox()
        self.combo_part.setMinimumWidth(280)
        self.combo_part.addItem("(点击左侧『刷新磁盘分区』检测 SD 卡 / 车载硬盘)")
        h.addWidget(self.combo_part)

        self.lbl_part_summary = QLabel("未加载分区")
        self.lbl_part_summary.setStyleSheet(
            f"color: {THEME['text_primary']}; font-weight: bold; padding-left: 8px;")
        h.addWidget(self.lbl_part_summary)

        h.addStretch(1)

        # 图例提示 (与时间轴颜色对齐)
        legend = QLabel("■ 常规录像   ")
        legend.setStyleSheet(f"color: {THEME['success']}; font-size: 12px;")
        legend_alarm = QLabel("■ 报警录像   ")
        legend_alarm.setStyleSheet(f"color: {THEME['danger']}; font-size: 12px;")
        legend_inc = QLabel("■ 不完整/块片段")
        legend_inc.setStyleSheet(f"color: {THEME['warning']}; font-size: 12px;")
        h.addWidget(legend)
        h.addWidget(legend_alarm)
        h.addWidget(legend_inc)
        return bar

    def _build_left_sidebar(self) -> QWidget:
        pane = QFrame()
        pane.setObjectName("diskLeftPane")
        pane.setMinimumWidth(300)
        pane.setMaximumWidth(380)
        vl = QVBoxLayout(pane)
        vl.setContentsMargins(6, 6, 6, 6)
        vl.setSpacing(6)

        self.mode_tabs = QTabWidget()
        self.mode_tabs.addTab(self._build_time_search_tab(), "🕒 按时间搜索")
        self.mode_tabs.addTab(self._build_block_search_tab(), "🧱 块搜索")
        vl.addWidget(self.mode_tabs, 1)
        return pane

    def _build_time_search_tab(self) -> QWidget:
        tab = QWidget()
        vl = QVBoxLayout(tab)
        vl.setContentsMargins(6, 8, 6, 6)
        vl.setSpacing(6)

        tip = QLabel("依据分区时间索引快速检索 (蓝绿色标记为有录像日期):")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color: {THEME['text_muted']}; font-size: 11px;")
        vl.addWidget(tip)

        # 录像日历 (参考 MDVRPlayer 日期选择器)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.calendar.setMaximumHeight(210)
        self.calendar.setStyleSheet(f"""
            QCalendarWidget QWidget {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
            }}
            QCalendarWidget QAbstractItemView:enabled {{
                background-color: {THEME['bg_dark']};
                color: {THEME['text_primary']};
                selection-background-color: {THEME['accent']};
                selection-color: #ffffff;
            }}
        """)
        _neutralize_weekend(self.calendar)
        vl.addWidget(self.calendar)

        # 快捷时间范围按钮
        quick_row = QHBoxLayout()
        self.btn_range_day = QPushButton("所选当天")
        self.btn_range_3d = QPushButton("近3天")
        self.btn_range_all = QPushButton("全部日期")
        for b in (self.btn_range_day, self.btn_range_3d, self.btn_range_all):
            quick_row.addWidget(b)
        vl.addLayout(quick_row)

        # 起止精确日期时间
        today = QDate.currentDate()
        self.dt_start = QDateTimeEdit(QDateTime(today, QTime(0, 0, 0)))
        self.dt_start.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.dt_start.setCalendarPopup(True)
        self.dt_end = QDateTimeEdit(QDateTime(today, QTime(23, 59, 59)))
        self.dt_end.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
        self.dt_end.setCalendarPopup(True)
        for _dt in (self.dt_start, self.dt_end):
            _cal = _dt.calendarWidget()
            if _cal is not None:
                _neutralize_weekend(_cal)
        vl.addWidget(self._form_row("开始时间", self.dt_start))
        vl.addWidget(self._form_row("结束时间", self.dt_end))

        # 通道选择 (DiskRead.dll 通道为 0-based, 界面展示 CH01..CH16)
        self.combo_time_chn = QComboBox()
        self.combo_time_chn.addItem("全部通道", -1)
        for c in range(16):
            self.combo_time_chn.addItem(f"CH{c + 1:02d} (通道{c})", c)
        vl.addWidget(self._form_row("通道", self.combo_time_chn))

        # 录像类别 (全部 / 常规 / 报警)
        self.combo_rec_mode = QComboBox()
        self.combo_rec_mode.addItem("全部录像", "all")
        self.combo_rec_mode.addItem("常规录像", "normal")
        self.combo_rec_mode.addItem("报警录像", "alarm")
        vl.addWidget(self._form_row("录像类型", self.combo_rec_mode))

        # 细分报警类型 (参考 MDVRPlayer 40001~40011)
        self.combo_alarm_bit = QComboBox()
        self.combo_alarm_bit.addItem("不限报警类型", 0)
        for bit, name in diskread.ALARM_TYPE_BITS:
            self.combo_alarm_bit.addItem(name, bit)
        vl.addWidget(self._form_row("报警细分", self.combo_alarm_bit))

        self.btn_time_search = QPushButton("🔎 按时间搜索")
        self.btn_time_search.setObjectName("primaryBtn")
        vl.addWidget(self.btn_time_search)

        vl.addStretch(1)
        return tab

    def _build_block_search_tab(self) -> QWidget:
        tab = QWidget()
        vl = QVBoxLayout(tab)
        vl.setContentsMargins(6, 8, 6, 6)
        vl.setSpacing(6)

        tip = QLabel(
            "直接扫描底层物理存储块 (Unit)。适用于常规索引损坏、时间跨度异常"
            "或需直接从原始数据块恢复回放的场景:")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color: {THEME['text_muted']}; font-size: 11px;")
        vl.addWidget(tip)

        # 过滤与扫描控件
        flt_row = QHBoxLayout()
        self.edit_block_filter = QLineEdit()
        self.edit_block_filter.setPlaceholderText("筛选块号 / 日期关键字...")
        flt_row.addWidget(self.edit_block_filter, 1)
        self.chk_show_bad = QCheckBox("含损坏块")
        self.chk_show_bad.setChecked(True)
        flt_row.addWidget(self.chk_show_bad)
        vl.addLayout(flt_row)

        chn_row = QHBoxLayout()
        self.combo_block_chn = QComboBox()
        self.combo_block_chn.addItem("全部通道", -1)
        for c in range(16):
            self.combo_block_chn.addItem(f"CH{c + 1:02d} (通道{c})", c)
        chn_row.addWidget(QLabel("块内通道:"))
        chn_row.addWidget(self.combo_block_chn, 1)
        self.btn_scan_blocks = QPushButton("🔄 扫描存储块")
        chn_row.addWidget(self.btn_scan_blocks)
        vl.addLayout(chn_row)

        # 物理存储块表格
        self.unit_table = QTableWidget()
        self.unit_table.setColumnCount(3)
        self.unit_table.setHorizontalHeaderLabels(["块号(Unit)", "块起始时间", "状态"])
        self.unit_table.setAlternatingRowColors(True)
        self.unit_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.unit_table.setSelectionMode(QTableWidget.SingleSelection)
        self.unit_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.unit_table.verticalHeader().setVisible(False)
        uhdr = self.unit_table.horizontalHeader()
        uhdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        uhdr.setSectionResizeMode(1, QHeaderView.Stretch)
        uhdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        vl.addWidget(self.unit_table, 1)

        # 块级操作按钮: 解析块内记录 / 绕过索引裸块直读 / 整块导出
        act_row1 = QHBoxLayout()
        self.btn_unit_inspect = QPushButton("📋 解析块内片段")
        self.btn_unit_raw_play = QPushButton("▶ 裸块直读回放")
        self.btn_unit_raw_play.setObjectName("primaryBtn")
        self.btn_unit_raw_play.setToolTip(
            "调用 DR_StartUnitRead 忽略文件索引直接从该物理块扇区顺序解码帧流")
        act_row1.addWidget(self.btn_unit_inspect)
        act_row1.addWidget(self.btn_unit_raw_play)
        vl.addLayout(act_row1)

        self.btn_unit_export = QPushButton("⬇ 整块恢复导出为 MP4")
        vl.addWidget(self.btn_unit_export)
        return tab

    def _build_right_workspace(self) -> QWidget:
        vsplit = QSplitter(Qt.Vertical)

        # ---- 上半区: 视频画面 + 24h 时间轴 + MDVRPlayer 控制栏 ----
        player_box = QWidget()
        pv = QVBoxLayout(player_box)
        pv.setContentsMargins(0, 0, 0, 0)
        pv.setSpacing(4)

        # 顶部 OSD 信息条
        osd_bar = QHBoxLayout()
        self.lbl_osd_title = QLabel("未开始回放")
        self.lbl_osd_title.setStyleSheet(
            f"color: {THEME['text_primary']}; font-weight: bold; font-size: 13px;")
        self.lbl_osd_stream = QLabel("")
        self.lbl_osd_stream.setStyleSheet(
            f"color: {THEME['text_secondary']}; font-size: 12px;")
        osd_bar.addWidget(self.lbl_osd_title)
        osd_bar.addStretch(1)
        osd_bar.addWidget(self.lbl_osd_stream)
        pv.addLayout(osd_bar)

        # 视频渲染区: 按通道数自动 1/2/4 分格的多画面网格
        self.grid = PlaybackGrid()
        for cell in self.grid.cells:
            cell.video.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            cell.video.setScaledContents(True)
        self.grid.setMinimumHeight(260)
        self.grid.clear_all("选择左侧『按时间搜索』后双击记录, 或点击时间轴定位")
        self.grid.cell_activated.connect(self._on_cell_activated)
        self.grid.channel_changed.connect(self._on_cell_channel_changed)
        self.grid.cell_double_clicked.connect(self._on_cell_double_clicked)
        pv.addWidget(self.grid, 1)

        # 24 小时可视化定位时间轴
        self.timeline = DiskTimelineWidget()
        pv.addWidget(self.timeline)

        # MDVRPlayer 风格传输控制栏
        ctrl = QFrame()
        ctrl.setObjectName("diskCtrlBar")
        cl = QHBoxLayout(ctrl)
        cl.setContentsMargins(8, 4, 8, 4)
        cl.setSpacing(6)

        self.btn_prev = QPushButton("⏮ 上一段")
        self.btn_play_pause = QPushButton("▶ 播放")
        self.btn_play_pause.setObjectName("primaryBtn")
        self.btn_stop = QPushButton("⏹ 停止")
        self.btn_next = QPushButton("⏭ 下一段")
        self.btn_step = QPushButton("⏩ 单帧")
        self.btn_step.setToolTip("暂停并向前步进解码一帧")

        for b in (self.btn_prev, self.btn_play_pause, self.btn_stop,
                  self.btn_next, self.btn_step):
            cl.addWidget(b)

        cl.addSpacing(6)
        cl.addWidget(QLabel("倍速:"))
        self.combo_speed = QComboBox()
        for label, mult in SPEED_OPTIONS:
            self.combo_speed.addItem(label, mult)
        self.combo_speed.setCurrentIndex(2)  # 1X
        cl.addWidget(self.combo_speed)

        self.chk_iframe = QCheckBox("只播I帧")
        self.chk_iframe.setToolTip("仅解码关键帧, 适合高速浏览大跨度录像")
        cl.addWidget(self.chk_iframe)

        self.btn_audio = QPushButton("🔇 声音关")
        self.btn_audio.setCheckable(True)
        cl.addWidget(self.btn_audio)

        self.btn_snap = QPushButton("📸 抓拍")
        self.btn_fs = QPushButton("⛶ 全屏")
        cl.addWidget(self.btn_snap)
        cl.addWidget(self.btn_fs)

        cl.addStretch(1)
        self.lbl_clock = QLabel("--:--:--  (00:00 / 00:00)")
        self.lbl_clock.setStyleSheet(
            f"color: {THEME['text_primary']}; font-weight: bold; font-family: Consolas, monospace;")
        cl.addWidget(self.lbl_clock)
        pv.addWidget(ctrl)

        vsplit.addWidget(player_box)

        # ---- 下半区: 录像片段列表 + 报警事件列表 + MP4 批量导出 ----
        self.bottom_tabs = QTabWidget()

        # Tab 0: 录像列表
        rec_page = QWidget()
        rl = QVBoxLayout(rec_page)
        rl.setContentsMargins(4, 4, 4, 4)
        rl.setSpacing(4)

        tbar = QHBoxLayout()
        self.btn_sel_all = QPushButton("全选")
        self.btn_sel_inv = QPushButton("反选")
        self.btn_play_sel = QPushButton("▶ 播放选中")
        self.btn_export_mp4 = QPushButton("⬇ MP4转换导出")
        self.btn_cancel_export = QPushButton("取消导出")
        self.btn_cancel_export.setEnabled(False)
        self.progress_export = QProgressBar()
        self.progress_export.setRange(0, 100)
        self.progress_export.setValue(0)
        self.progress_export.setFixedWidth(180)
        self.lbl_rec_source = QLabel("尚未检索")
        self.lbl_rec_source.setStyleSheet(f"color: {THEME['text_muted']};")

        for w in (self.btn_sel_all, self.btn_sel_inv, self.btn_play_sel,
                  self.btn_export_mp4, self.btn_cancel_export, self.progress_export):
            tbar.addWidget(w)
        tbar.addStretch(1)
        tbar.addWidget(self.lbl_rec_source)
        rl.addLayout(tbar)

        self.rec_table = QTableWidget()
        headers = [
            "选", "序号", "通道", "开始时间", "结束时间",
            "时长", "片段状态", "报警类型", "大小(MB)", "物理块 / 段",
        ]
        self.rec_table.setColumnCount(len(headers))
        self.rec_table.setHorizontalHeaderLabels(headers)
        self.rec_table.setAlternatingRowColors(True)
        self.rec_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.rec_table.setSelectionMode(QTableWidget.SingleSelection)
        self.rec_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.rec_table.verticalHeader().setVisible(False)
        rhdr = self.rec_table.horizontalHeader()
        for col in (0, 1, 2, 5, 6, 8, 9):
            rhdr.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        rhdr.setSectionResizeMode(3, QHeaderView.Stretch)
        rhdr.setSectionResizeMode(4, QHeaderView.Stretch)
        rhdr.setSectionResizeMode(7, QHeaderView.ResizeToContents)
        rl.addWidget(self.rec_table, 1)
        self.bottom_tabs.addTab(rec_page, "录像列表 (0)")

        # Tab 1: 报警事件列表
        evt_page = QWidget()
        el = QVBoxLayout(evt_page)
        el.setContentsMargins(4, 4, 4, 4)
        self.evt_table = QTableWidget()
        self.evt_table.setColumnCount(4)
        self.evt_table.setHorizontalHeaderLabels(
            ["序号", "报警发生时间", "报警类型", "报警编号"])
        self.evt_table.setAlternatingRowColors(True)
        self.evt_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.evt_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.evt_table.verticalHeader().setVisible(False)
        ehdr = self.evt_table.horizontalHeader()
        ehdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        ehdr.setSectionResizeMode(1, QHeaderView.Stretch)
        ehdr.setSectionResizeMode(2, QHeaderView.Stretch)
        ehdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        el.addWidget(self.evt_table, 1)
        self.bottom_tabs.addTab(evt_page, "报警列表 (0)")
        self.event_pages = QStackedWidget()
        for cell in self.grid.cells:
            page = DiskEvents(cell.video)
            page.seek.connect(self.seek_to_wall_time)
            self.event_pages.addWidget(page)
        self.bottom_tabs.addTab(self.event_pages, '逐帧报警与轨迹')
        self._metadata.connect(self._on_metadata)

        vsplit.addWidget(self.bottom_tabs)
        vsplit.setStretchFactor(0, 3)
        vsplit.setStretchFactor(1, 2)
        return vsplit

    def _form_row(self, label: str, widget: QWidget) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        lbl = QLabel(label)
        lbl.setFixedWidth(64)
        h.addWidget(lbl)
        h.addWidget(widget, 1)
        return row

    # ================================================================== 信号绑定
    def _wire(self) -> None:
        self.btn_refresh.clicked.connect(self.refresh_parts)
        self.combo_part.currentIndexChanged.connect(self._on_part_changed)

        # 按时间搜索信号
        self.calendar.clicked.connect(self._on_calendar_date_clicked)
        self.btn_range_day.clicked.connect(self._set_range_selected_day)
        self.btn_range_3d.clicked.connect(self._set_range_recent_3days)
        self.btn_range_all.clicked.connect(self._set_range_all_dates)
        self.btn_time_search.clicked.connect(self.search_by_time)

        # 块搜索信号
        self.btn_scan_blocks.clicked.connect(self.load_partition_meta)
        self.edit_block_filter.textChanged.connect(self._refresh_unit_table)
        self.chk_show_bad.toggled.connect(self._refresh_unit_table)
        self.combo_block_chn.currentIndexChanged.connect(self._on_block_chn_changed)
        self.unit_table.cellClicked.connect(self._on_unit_table_clicked)
        self.unit_table.cellDoubleClicked.connect(self._on_unit_table_double)
        self.btn_unit_inspect.clicked.connect(self._inspect_selected_unit)
        self.btn_unit_raw_play.clicked.connect(self.play_selected_unit_raw)
        self.btn_unit_export.clicked.connect(self.export_selected_unit)

        # 播放控制信号
        self.timeline.time_clicked.connect(self.seek_to_wall_time)
        self.btn_play_pause.clicked.connect(self._on_play_pause_clicked)
        self.btn_stop.clicked.connect(self.stop)
        self.btn_prev.clicked.connect(self.play_prev_record)
        self.btn_next.clicked.connect(self.play_next_record)
        self.btn_step.clicked.connect(self._on_step_clicked)
        self.combo_speed.currentIndexChanged.connect(self._on_speed_changed)
        self.chk_iframe.toggled.connect(self._on_iframe_toggled)
        self.btn_audio.toggled.connect(self._on_audio_toggled)
        self.btn_snap.clicked.connect(self.snapshot_current)
        self.btn_fs.clicked.connect(self.toggle_fullscreen)

        # 底部表格与导出信号
        self.rec_table.cellDoubleClicked.connect(self._on_rec_double)
        self.evt_table.cellDoubleClicked.connect(self._on_evt_double)
        self.btn_sel_all.clicked.connect(self._select_all_records)
        self.btn_sel_inv.clicked.connect(self._invert_record_selection)
        self.btn_play_sel.clicked.connect(self.play_selected)
        self.btn_export_mp4.clicked.connect(self.export_checked_or_selected)
        self.btn_cancel_export.clicked.connect(self._cancel_export)

        # 后台线程 -> 主线程槽函数
        self._parts_loaded.connect(self._apply_parts)
        self._meta_loaded.connect(self._apply_meta)
        self._search_loaded.connect(self._apply_search_results)
        self._cell_progress.connect(self._on_cell_progress)
        self._cell_info.connect(self._on_cell_info)
        self._cell_state.connect(self._on_cell_state)
        self._export_progress.connect(self._on_export_progress)
        self._export_finished.connect(self._on_export_finished)
        self._error.connect(self._show_error)
        self._need_admin.connect(self._on_need_admin)

    # ================================================================== 分区与元数据加载
    def refresh_parts(self) -> None:
        """扫描物理磁盘上的 DVR 媒体分区。

        已在扫描时直接返回, 避免切换页签连续触发导致重复起线程。
        """
        if self._parts_loading:
            return
        self._parts_loading = True
        self.status_text.emit("正在扫描物理磁盘上的 DVR 媒体分区...")
        self.btn_refresh.setEnabled(False)

        def work() -> None:
            try:
                parts = diskread.list_partitions()
                self._parts_loaded.emit(parts)
            except diskread.RawDiskPermissionError as e:
                self._need_admin.emit(str(e))
                self._parts_loaded.emit([])
            except Exception as e:  # noqa: BLE001
                self._error.emit(str(e))
                self._parts_loaded.emit([])

        threading.Thread(target=work, daemon=True).start()

    def _apply_parts(self, parts: List[diskread.Partition]) -> None:
        self._parts_loading = False
        self.btn_refresh.setEnabled(True)
        self._parts = parts
        self.combo_part.blockSignals(True)
        self.combo_part.clear()
        if not parts:
            self.combo_part.addItem("(未检测到 DVR 媒体分区 — 请确认接入介质并以管理员身份运行)")
            self.combo_part.blockSignals(False)
            self.lbl_part_summary.setText("0 个媒体分区")
            self.status_text.emit("未检测到媒体分区 (需接入车载 SD 卡/硬盘, Windows 下访问裸盘通常需管理员权限)")
            return
        for i, p in enumerate(parts):
            gb = p.length / (1024 ** 3)
            off_mb = p.offset // (1024 * 1024)
            self.combo_part.addItem(
                f"分区 #{i}: PhysicalDrive{p.num}  |  容量 {gb:.2f} GB  (偏移 {off_mb} MB)",
                i,
            )
        self.combo_part.blockSignals(False)
        self._part_idx = 0
        self.status_text.emit(f"检测到 {len(parts)} 个 DVR 媒体分区, 正在加载日期索引与存储块...")
        self.load_partition_meta()

    def _on_part_changed(self, idx: int) -> None:
        if 0 <= idx < len(self._parts):
            self._part_idx = idx
            self.stop()
            self.load_partition_meta()

    def load_partition_meta(self) -> None:
        """后台加载当前分区的录像日期列表、存储块列表及损坏块列表。"""
        if not self._parts:
            self._error.emit("请先点击『刷新磁盘分区』检测存储介质")
            return
        pidx = self._part_idx
        self.btn_scan_blocks.setEnabled(False)
        self.status_text.emit(f"正在读取分区 #{pidx} 的日期索引与物理存储块...")

        def work() -> None:
            try:
                units = diskread.list_units(pidx, include_bad=False)
                bad_units = diskread.list_bad_units(pidx)
                dates = diskread.list_dates(pidx)
                self._meta_loaded.emit(dates, units, bad_units)
            except Exception as e:  # noqa: BLE001
                self._error.emit(str(e))
                self._meta_loaded.emit([], [], [])

        threading.Thread(target=work, daemon=True).start()

    def _apply_meta(
        self,
        dates: List[datetime.date],
        units: List[diskread.Unit],
        bad_units: List[diskread.Unit],
    ) -> None:
        self.btn_scan_blocks.setEnabled(True)
        self._dates = dates
        self._bad_units = bad_units

        bad_ids = {u.unit_id for u in bad_units}
        merged: List[diskread.Unit] = [
            diskread.Unit(u.unit_id, u.unit_time, u.unit_id in bad_ids)
            for u in units
        ]
        seen = {u.unit_id for u in merged}
        for bu in bad_units:
            if bu.unit_id not in seen:
                merged.append(diskread.Unit(bu.unit_id, bu.unit_time, True))
        merged.sort(key=lambda u: u.unit_id)
        self._all_units = merged

        # 更新顶部摘要
        date_span = (
            f"{dates[0].isoformat()} ~ {dates[-1].isoformat()} ({len(dates)}天)"
            if dates else "无日期索引"
        )
        self.lbl_part_summary.setText(
            f"存储块: {len(units)} 个  |  损坏块: {len(bad_units)} 个  |  录像跨度: {date_span}"
        )

        # 高亮日历上有录像的日期, 并默认跳到最近一天
        self._highlight_calendar_dates(dates)
        if dates:
            latest = dates[-1]
            qd = QDate(latest.year, latest.month, latest.day)
            self.calendar.setSelectedDate(qd)
            self.dt_start.setDateTime(QDateTime(qd, QTime(0, 0, 0)))
            self.dt_end.setDateTime(QDateTime(qd, QTime(23, 59, 59)))

        self._refresh_unit_table()
        self.status_text.emit(
            f"分区加载完成: 共 {len(units)} 个存储块, {len(bad_units)} 个损坏块, {len(dates)} 个录像日"
        )

    def _highlight_calendar_dates(self, dates: List[datetime.date]) -> None:
        # 先清空既有日期格式
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        fmt = QTextCharFormat()
        fmt.setBackground(QBrush(QColor("#0a4a3a")))
        fmt.setForeground(QBrush(QColor("#00ffcc")))
        fmt.setFontWeight(QFont.Bold)
        for d in dates:
            self.calendar.setDateTextFormat(QDate(d.year, d.month, d.day), fmt)

    # ================================================================== 模式一: 按时间搜索
    def _on_calendar_date_clicked(self, qd: QDate) -> None:
        self.dt_start.setDateTime(QDateTime(qd, QTime(0, 0, 0)))
        self.dt_end.setDateTime(QDateTime(qd, QTime(23, 59, 59)))

    def _set_range_selected_day(self) -> None:
        qd = self.calendar.selectedDate()
        self._on_calendar_date_clicked(qd)

    def _set_range_recent_3days(self) -> None:
        end_qd = self.calendar.selectedDate()
        start_qd = end_qd.addDays(-2)
        self.dt_start.setDateTime(QDateTime(start_qd, QTime(0, 0, 0)))
        self.dt_end.setDateTime(QDateTime(end_qd, QTime(23, 59, 59)))

    def _set_range_all_dates(self) -> None:
        if self._dates:
            d0, d1 = self._dates[0], self._dates[-1]
            self.dt_start.setDateTime(QDateTime(QDate(d0.year, d0.month, d0.day), QTime(0, 0, 0)))
            self.dt_end.setDateTime(QDateTime(QDate(d1.year, d1.month, d1.day), QTime(23, 59, 59)))
        else:
            self.dt_start.setDateTime(QDateTime(QDate(2000, 1, 1), QTime(0, 0, 0)))
            self.dt_end.setDateTime(QDateTime(QDate(2037, 12, 31), QTime(23, 59, 59)))

    def search_by_time(self) -> None:
        """执行『按时间搜索』(调用 DR_Search + 通道/常规/报警过滤)。"""
        if not self._parts:
            self._error.emit("请先点击『刷新磁盘分区』加载存储介质")
            return
        start_ts = _qdt_to_wall_ts(self.dt_start.dateTime())
        end_ts = _qdt_to_wall_ts(self.dt_end.dateTime())
        if start_ts > end_ts:
            QMessageBox.warning(self, "时间范围有误", "开始时间不能大于结束时间！")
            return

        chn = int(self.combo_time_chn.currentData())
        rec_mode = str(self.combo_rec_mode.currentData())
        alarm_bit = int(self.combo_alarm_bit.currentData())
        pidx = self._part_idx

        self.btn_time_search.setEnabled(False)
        self._active_unit_id = None
        self.status_text.emit(
            f"正在按时间搜索: {_fmt_time(start_ts)} ~ {_fmt_time(end_ts)} ..."
        )

        def work() -> None:
            try:
                recs = diskread.search_records(
                    pidx,
                    start_ts,
                    end_ts,
                    chn=chn,
                    alarm_type=alarm_bit,
                    record_mode=rec_mode,
                )
                # 从检索到的报警片段提取报警事件摘要, 方便报警列表联动定位
                evts = [
                    diskread.AlarmEvent(r.record_id, r.start_time, r.alarm_type)
                    for r in recs if r.alarm_type != 0
                ]
                label = f"按时间搜索 ({_fmt_time(start_ts)} ~ {_fmt_time(end_ts)})"
                self._search_loaded.emit(label, recs, evts)
            except Exception as e:  # noqa: BLE001
                self._error.emit(str(e))
                self._search_loaded.emit("按时间搜索失败", [], [])

        threading.Thread(target=work, daemon=True).start()

    # ================================================================== 模式二: 块搜索
    def _refresh_unit_table(self) -> None:
        kw = self.edit_block_filter.text().strip().lower()
        show_bad = self.chk_show_bad.isChecked()
        out: List[diskread.Unit] = []
        for u in self._all_units:
            if u.is_bad and not show_bad:
                continue
            t_str = _fmt_time(u.unit_time)
            if kw and (kw not in str(u.unit_id).lower()) and (kw not in t_str.lower()):
                continue
            out.append(u)
        self._filtered_units = out

        self.unit_table.setRowCount(len(out))
        for row, u in enumerate(out):
            id_item = QTableWidgetItem(f"块 #{u.unit_id}")
            t_item = QTableWidgetItem(_fmt_time(u.unit_time))
            st_text = "损坏块" if u.is_bad else "正常"
            st_item = QTableWidgetItem(st_text)
            col = QColor(THEME["danger"] if u.is_bad else THEME["success"])
            st_item.setForeground(QBrush(col))
            for c, it in enumerate((id_item, t_item, st_item)):
                it.setData(Qt.UserRole, u)
                self.unit_table.setItem(row, c, it)

    def _selected_unit(self) -> Optional[diskread.Unit]:
        row = self.unit_table.currentRow()
        if 0 <= row < len(self._filtered_units):
            return self._filtered_units[row]
        return None

    def _on_unit_table_clicked(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._filtered_units):
            self.load_unit_records(self._filtered_units[row].unit_id)

    def _on_unit_table_double(self, row: int, _col: int) -> None:
        """双击存储块 -> 直接启动裸块直读回放 (忽略索引扫扇区帧)。"""
        if 0 <= row < len(self._filtered_units):
            u = self._filtered_units[row]
            self.load_unit_records(u.unit_id)
            self._start_unit_raw_play(u)

    def _on_block_chn_changed(self, _idx: int) -> None:
        if self._active_unit_id is not None:
            self.load_unit_records(self._active_unit_id)

    def _inspect_selected_unit(self) -> None:
        u = self._selected_unit()
        if u is None:
            QMessageBox.information(self, "提示", "请先在存储块列表中选中一个物理块")
            return
        self.load_unit_records(u.unit_id)

    def load_unit_records(self, unit_id: int) -> None:
        """调用 DR_SearchUnit 解析单个物理块内的所有录像段与报警事件。"""
        if not self._parts:
            return
        self._active_unit_id = unit_id
        pidx = self._part_idx
        chn = int(self.combo_block_chn.currentData())
        self.status_text.emit(f"正在解析物理存储块 #{unit_id} 内的片段与报警事件...")

        def work() -> None:
            try:
                recs, evts = diskread.list_unit_detail(pidx, unit_id)
                if chn >= 0:
                    recs = [r for r in recs if r.chn == chn]
                recs.sort(key=lambda r: (r.start_time, r.chn, r.record_id))
                label = f"块搜索 — 物理块 #{unit_id}"
                if chn >= 0:
                    label += f" (CH{chn + 1:02d})"
                self._search_loaded.emit(label, recs, evts)
            except Exception as e:  # noqa: BLE001
                self._error.emit(str(e))

        threading.Thread(target=work, daemon=True).start()

    def play_selected_unit_raw(self) -> None:
        u = self._selected_unit()
        if u is None:
            QMessageBox.information(self, "提示", "请先在存储块列表中选中一个物理块")
            return
        self._start_unit_raw_play(u)

    def _start_unit_raw_play(self, unit: diskread.Unit) -> None:
        """绕过记录索引, 直接调用 DR_StartUnitRead / DR_ReadUnitFrame 流式解码物理块。

        块直读是「整块顺序扫」, 不做多路同步, 只在当前选中格播放。
        """
        self.stop()
        chn = int(self.combo_block_chn.currentData())
        chn_txt = f"CH{chn + 1:02d}" if chn >= 0 else "全部通道"
        self._playing_mode = "unit"
        self._current_rec_idx = -1
        self.lbl_osd_title.setText(
            f"[物理块直读] 块 #{unit.unit_id}  |  起始 {_fmt_time(unit.unit_time)}  |  {chn_txt}"
        )
        self.lbl_osd_stream.setText("正在扫描扇区帧头...")

        cell = self.grid.active_cell
        cell.video.clear_view(f"正在直接读取物理块 #{unit.unit_id} 原始帧流...")
        cell.bridge.resume()   # 允许本格的帧渲染
        cell.set_state_text("块直读")
        for other in self.grid.cells_in_use():
            if other is not cell:
                other.bridge.invalidate()
                other.video.clear_view("块直读模式仅单画面")

        mult = float(self.combo_speed.currentData() or 1.0)
        idx = cell.index
        player = DiskPlayer(
            self._part_idx,
            unit_id=unit.unit_id,
            chn_filter=chn,
            speed=mult,
            iframe_only=self.chk_iframe.isChecked(),
            audio_on=self.btn_audio.isChecked(),
            ffmpeg_path=self.ffmpeg,
            on_video_frame=cell.bridge.push,
            on_state=lambda st: self._cell_state.emit(idx, st),
            on_error=lambda e: self._error.emit(f"块直读回放错误: {e}"),
            on_progress=lambda w, el, tt: self._cell_progress.emit(idx, w, el, tt),
            on_metadata=self._metadata.emit,
            on_stream_info=lambda info: self._cell_info.emit(idx, info),
        )
        cell.player = player
        cell.record = None
        player.start()

    # ================================================================== 检索结果填充
    def _apply_search_results(
        self,
        source_label: str,
        recs: List[diskread.Record],
        evts: List[diskread.AlarmEvent],
    ) -> None:
        self.btn_time_search.setEnabled(True)
        self._recs = recs
        self._events = evts
        self._current_rec_idx = -1
        self.lbl_rec_source.setText(f"{source_label} — 共 {len(recs)} 段")

        # 更新时间轴
        qd = self.calendar.selectedDate()
        prefer_day = datetime.date(qd.year(), qd.month(), qd.day())
        self.timeline.set_records(recs, prefer_day=prefer_day)

        # 填充录像表
        self.rec_table.setRowCount(len(recs))
        for row, r in enumerate(recs):
            chk = QTableWidgetItem("")
            chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled | Qt.ItemIsSelectable)
            chk.setCheckState(Qt.Unchecked)
            chk.setData(Qt.UserRole, r)
            self.rec_table.setItem(row, 0, chk)

            rtype_str = diskread.RECORD_TYPE_MAP.get(r.record_type, f"类型{r.record_type}")
            alarm_str = diskread.format_alarm_type(r.alarm_type)
            size_str = f"{r.size_bytes_est / 1048576.0:.2f}" if r.record_type == 0 else "-"
            blk_str = f"块#{r.block_id} / 段#{r.seg_id}"

            cols = [
                str(row + 1),
                f"CH{r.chn + 1:02d}",
                _fmt_time(r.start_time),
                _fmt_time(r.end_time),
                _fmt_hms(r.duration),
                rtype_str,
                alarm_str,
                size_str,
                blk_str,
            ]
            for idx_c, val in enumerate(cols, start=1):
                it = QTableWidgetItem(val)
                it.setData(Qt.UserRole, r)
                if idx_c == 6 and r.record_type != 0:
                    it.setForeground(QBrush(QColor(THEME["warning"])))
                if idx_c == 7 and r.alarm_type != 0:
                    it.setForeground(QBrush(QColor(THEME["danger"])))
                self.rec_table.setItem(row, idx_c, it)

        if recs:
            self.rec_table.selectRow(0)

        # 填充报警事件表
        self.evt_table.setRowCount(len(evts))
        for row, ev in enumerate(evts):
            vals = [
                str(row + 1),
                _fmt_time(ev.alarm_time),
                diskread.format_alarm_type(ev.alarm_type),
                str(ev.alarm_id),
            ]
            for col, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setData(Qt.UserRole, ev)
                if col == 2:
                    it.setForeground(QBrush(QColor(THEME["danger"])))
                self.evt_table.setItem(row, col, it)

        self.bottom_tabs.setTabText(0, f"录像列表 ({len(recs)})")
        self.bottom_tabs.setTabText(1, f"报警列表 ({len(evts)})")
        self._apply_channel_layout()
        if recs and not list(self._players()):
            # 检索完成但尚未播放: 顶栏显示检索来源与通道数, 便于确认分格依据
            chans = self._available_channels()
            self.lbl_osd_title.setText(
                f"{source_label}  |  {len(chans)} 个通道  |  "
                f"双击录像片段开始同步回放")
        self.status_text.emit(f"{source_label}: 找到 {len(recs)} 段录像, {len(evts)} 条报警事件")

    # ================================================================== 多画面同步
    def _available_channels(self) -> List[int]:
        """当前检索结果中出现过的通道 (升序)。"""
        return sorted({r.chn for r in self._recs})

    def _apply_channel_layout(self) -> None:
        """按通道数决定分格数, 并把通道填进各格下拉框。"""
        chans = self._available_channels()
        if not chans:
            self.grid.set_layout(1)
            self.grid.set_channels(list(range(4)))
            return
        n = 1 if len(chans) <= 1 else (2 if len(chans) == 2 else 4)
        actual = self.grid.set_layout(n)
        self.grid.set_channels(chans)
        self.status_text.emit(
            f"检测到 {len(chans)} 个通道, 已切换为 {actual} 分格同步回放")

    def _find_record_for(self, chn: int, anchor_ts: int) -> Optional[diskread.Record]:
        """在指定通道上查找覆盖 anchor_ts 的记录, 没有则取该时刻之后最近的一段。"""
        cands = [r for r in self._recs if r.chn == chn]
        if not cands:
            return None
        for r in cands:
            if r.start_time <= anchor_ts <= max(r.start_time, r.end_time):
                return r
        future = [r for r in cands if r.start_time >= anchor_ts]
        if future:
            return min(future, key=lambda r: r.start_time)
        return max(cands, key=lambda r: r.start_time)

    def _play_synced(self, anchor_ts: int) -> int:
        """把所有格子同步到同一时间点起播, 返回成功起播的格数。"""
        self._stop_players()
        self._playing_mode = "record"

        mult = float(self.combo_speed.currentData() or 1.0)
        iframe = self.chk_iframe.isChecked()
        audio_on = self.btn_audio.isChecked()
        active = self.grid.active_index
        started = 0

        for cell in self.grid.cells_in_use():
            chn = cell.channel
            if chn < 0:
                cell.bridge.invalidate()
                cell.video.clear_view("空闲")
                cell.set_state_text("空闲")
                continue
            rec = self._find_record_for(chn, anchor_ts)
            if rec is None:
                cell.bridge.invalidate()
                cell.video.clear_view(f"CH{chn + 1:02d} 该时刻无录像")
                cell.set_state_text("无录像")
                continue

            seek = max(0, min(rec.duration, anchor_ts - rec.start_time))
            idx = cell.index
            player = DiskPlayer(
                self._part_idx,
                rec,
                seek_sec=seek,
                speed=mult,
                iframe_only=iframe,
                audio_on=audio_on and idx == active,
                ffmpeg_path=self.ffmpeg,
                on_video_frame=cell.bridge.push,
                on_state=lambda st, i=idx: self._cell_state.emit(i, st),
                on_error=lambda e, i=idx, c=chn: self._error.emit(
                    f"CH{c + 1:02d} 回放错误: {e}"),
                on_progress=lambda w, el, tt, i=idx: self._cell_progress.emit(
                    i, w, el, tt),
                on_metadata=self._metadata.emit,
                on_stream_info=lambda info, i=idx: self._cell_info.emit(i, info),
            )
            cell.player = player
            cell.record = rec
            self.event_pages.widget(idx).reset(rec)
            cell.set_state_text(f"CH{chn + 1:02d}")
            cell.video.clear_view(f"CH{chn + 1:02d} 正在打开解码器...")
            cell.bridge.resume()   # 允许本次播放的帧渲染
            player.start()
            started += 1

        if started:
            self.timeline.set_playhead(anchor_ts)
            self.lbl_clock.setText(f"{_fmt_time(anchor_ts)[11:]}  (00:00 / --:--)")
        return started

    def _stop_players(self) -> None:
        self.grid.stop_all()
        for index in range(self.event_pages.count()):
            self.event_pages.widget(index).reset()
        self.timeline.alarm_times = self.event_pages.currentWidget().starts
        self.timeline.update()

    def _on_metadata(self, player, stamp, channel, item):
        for cell in self.grid.cells_in_use():
            if cell.player is player:
                self.event_pages.widget(cell.index).ingest(stamp, channel, item)
                if isinstance(item, diskread.AlarmFrame):
                    self.timeline.update()
                return

    def _players(self):
        return self.grid.players()

    def has_active_playback(self) -> bool:
        """当前是否有画面正在回放 (用于自动刷新前判断, 避免打断播放)。"""
        return any(True for _ in self._players())

    # ---- 格子事件 --------------------------------------------------------
    def _on_cell_activated(self, index: int) -> None:
        """切换选中格: 只有选中格出声。"""
        self.event_pages.setCurrentIndex(index)
        self.timeline.alarm_times = self.event_pages.currentWidget().starts
        self.timeline.update()
        audio_on = self.btn_audio.isChecked()
        for cell in self.grid.cells_in_use():
            if cell.player is not None:
                cell.player.set_audio_enabled(audio_on and cell.index == index)
        cell = self.grid.active_cell
        if cell.record is not None:
            self.lbl_osd_title.setText(
                f"[多画面同步回放] 当前格 CH{cell.channel + 1:02d}  |  "
                f"{_fmt_time(cell.record.start_time)} ~ "
                f"{_fmt_time(cell.record.end_time)[11:]}")

    def _on_cell_channel_changed(self, index: int, chn: int) -> None:
        """某格换了通道: 若在播放中, 按当前时间点重新对齐该格。"""
        if self._playing_mode != "record" or not self._recs:
            return
        cell = self.grid.cells[index]
        if cell.player is None:
            return
        anchor = self._current_wall_ts()
        if anchor <= 0:
            return
        rec = self._find_record_for(chn, anchor)
        self.event_pages.widget(index).reset(rec)
        self.timeline.update()
        if rec is None:
            cell.player.stop()
            cell.player = None
            cell.bridge.invalidate()
            cell.video.clear_view(f"CH{chn + 1:02d} 该时刻无录像")
            return
        seek = max(0, min(rec.duration, anchor - rec.start_time))
        mult = float(self.combo_speed.currentData() or 1.0)
        cell.player.stop()
        cell.bridge.invalidate()   # 作废旧通道残留帧
        player = DiskPlayer(
            self._part_idx, rec, seek_sec=seek, speed=mult,
            iframe_only=self.chk_iframe.isChecked(),
            audio_on=self.btn_audio.isChecked() and index == self.grid.active_index,
            ffmpeg_path=self.ffmpeg,
            on_video_frame=cell.bridge.push,
            on_state=lambda st, i=index: self._cell_state.emit(i, st),
            on_error=lambda e, c=chn: self._error.emit(f"CH{c + 1:02d} 回放错误: {e}"),
            on_progress=lambda w, el, tt, i=index: self._cell_progress.emit(i, w, el, tt),
            on_metadata=self._metadata.emit,
            on_stream_info=lambda info, i=index: self._cell_info.emit(i, info),
        )
        cell.player = player
        cell.record = rec
        cell.set_state_text(f"CH{chn + 1:02d}")
        cell.video.clear_view(f"CH{chn + 1:02d} 正在打开解码器...")
        cell.bridge.resume()   # 允许新通道的帧渲染
        player.start()

    def _on_cell_double_clicked(self, index: int) -> None:
        self.grid.set_active(index)
        self.toggle_fullscreen()

    # ---- 播放器回传 (均在解码线程被调用, 只能 emit 信号) ------------------
    def _on_cell_progress(self, index: int, wall_ts: int, elapsed: int, total: int) -> None:
        if index != self.grid.active_index:
            return
        self._last_wall_ts = int(wall_ts)
        self._on_player_progress(wall_ts, elapsed, total)

    def _on_cell_info(self, index: int, info: Dict) -> None:
        if index != self.grid.active_index:
            return
        self._on_player_info(info)

    def _on_cell_state(self, index: int, state: str) -> None:
        cell = self.grid.cells[index]
        cell.set_state_text(
            "空闲" if cell.channel < 0 else f"CH{cell.channel + 1:02d}")
        if index != self.grid.active_index:
            return
        self._on_player_state(state)

    def _current_wall_ts(self) -> int:
        return int(getattr(self, "_last_wall_ts", 0) or 0)

    # ================================================================== 回放与时间轴定位
    def _selected_record_index(self) -> int:
        row = self.rec_table.currentRow()
        if 0 <= row < len(self._recs):
            return row
        return -1

    def play_selected(self) -> None:
        idx = self._selected_record_index()
        if idx < 0:
            QMessageBox.information(self, "提示", "请先在录像列表中选中一行")
            return
        self._start_record_play(idx, seek_sec=0)

    def _start_record_play(self, rec_idx: int, seek_sec: int = 0) -> None:
        if not (0 <= rec_idx < len(self._recs)):
            return
        rec = self._recs[rec_idx]
        self._current_rec_idx = rec_idx
        self.rec_table.selectRow(rec_idx)

        # 双击的记录属于哪个通道, 就把当前选中格切到那个通道, 保证"所见即所播"
        active = self.grid.active_cell
        if active.channel != rec.chn:
            for cell in self.grid.cells_in_use():
                if cell.channel == rec.chn:
                    self.grid.set_active(cell.index)
                    break
            else:
                active.combo.blockSignals(True)
                chans = [active.combo.itemData(i) for i in range(active.combo.count())]
                if rec.chn in chans:
                    active.combo.setCurrentIndex(chans.index(rec.chn))
                active.combo.blockSignals(False)

        anchor = rec.start_time + max(0, int(seek_sec))
        alarm_badge = (
            f"  |  ⚠ {diskread.format_alarm_type(rec.alarm_type)}"
            if rec.alarm_type else ""
        )
        self.lbl_osd_title.setText(
            f"[多画面同步回放] CH{rec.chn + 1:02d}  |  {_fmt_time(rec.start_time)} ~ "
            f"{_fmt_time(rec.end_time)[11:]}  (块#{rec.block_id}/段#{rec.seg_id}){alarm_badge}"
        )
        self.lbl_osd_stream.setText("正在打开解码器...")

        started = self._play_synced(anchor)
        if not started:
            self.status_text.emit("该时刻没有可回放的录像")
        else:
            self.status_text.emit(
                f"同步回放 {started} 个通道, 起点 {_fmt_time(anchor)}")

    def seek_to_wall_time(self, target_ts: int) -> None:
        """点击 24 小时时间轴或双击报警事件 -> 所有画面同步定位到该时刻。"""
        if not self._recs:
            return
        started = self._play_synced(target_ts)
        if started:
            for i, r in enumerate(self._recs):
                if r.start_time <= target_ts <= max(r.start_time, r.end_time):
                    self._current_rec_idx = i
                    self.rec_table.selectRow(i)
                    break
            self.status_text.emit(
                f"已按时间同步定位至 {_fmt_time(target_ts)} ({started} 路)")
        else:
            self.status_text.emit(f"{_fmt_time(target_ts)} 附近没有可回放的录像")

    def _on_play_pause_clicked(self) -> None:
        running = [c for c in self._players()]
        if running:
            for cell in running:
                cell.player.toggle_pause()
            return
        if self.mode_tabs.currentIndex() == 1 and not self._recs and self._selected_unit():
            self.play_selected_unit_raw()
        else:
            self.play_selected()

    def _on_step_clicked(self) -> None:
        for cell in self._players():
            cell.player.step_frame()

    def play_prev_record(self) -> None:
        if not self._recs:
            return
        idx = self._current_rec_idx - 1 if self._current_rec_idx > 0 else 0
        self._start_record_play(idx, seek_sec=0)

    def play_next_record(self) -> None:
        if not self._recs:
            return
        idx = (
            self._current_rec_idx + 1
            if 0 <= self._current_rec_idx < len(self._recs) - 1
            else len(self._recs) - 1
        )
        self._start_record_play(idx, seek_sec=0)

    def _on_speed_changed(self, _idx: int) -> None:
        mult = float(self.combo_speed.currentData() or 1.0)
        for cell in self._players():
            cell.player.set_speed(mult)
        self.status_text.emit(f"回放倍速: {mult:g}X")

    def _on_iframe_toggled(self, checked: bool) -> None:
        for cell in self._players():
            cell.player.set_iframe_only(checked)
        self.status_text.emit("已开启只播I帧快速浏览" if checked else "已恢复播放全部视频帧")

    def _on_audio_toggled(self, checked: bool) -> None:
        self.btn_audio.setText("🔊 声音开" if checked else "🔇 声音关")
        active = self.grid.active_index
        for cell in self._players():
            cell.player.set_audio_enabled(checked and cell.index == active)

    def stop(self) -> None:
        self._stop_players()
        self.btn_play_pause.setText("▶ 播放")
        self.lbl_osd_stream.setText("")
        self._last_wall_ts = 0
        hint = ("双击下方录像片段开始多画面同步回放"
                if self._recs else
                "选择左侧『按时间搜索』后双击记录, 或点击时间轴定位")
        self.grid.clear_all(hint)

    def _on_rec_double(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._recs):
            self._start_record_play(row, seek_sec=0)

    def _on_evt_double(self, row: int, _col: int) -> None:
        if 0 <= row < len(self._events):
            ev = self._events[row]
            self.seek_to_wall_time(ev.alarm_time)

    def _on_player_progress(self, wall_ts: int, elapsed: int, total: int) -> None:
        wall_str = _fmt_time(wall_ts)[11:] if wall_ts > 0 else "--:--:--"
        tot_str = _fmt_hms(total) if total > 0 else "--:--"
        self.lbl_clock.setText(f"{wall_str}  ({_fmt_hms(elapsed)} / {tot_str})")
        if wall_ts > 0:
            self.timeline.set_playhead(wall_ts)

    def _on_player_info(self, info: Dict) -> None:
        vt = info.get("video_type", 0)
        codec = "H.265/HEVC" if (vt % 2) == 1 else "H.264"
        res = diskread.RESOLUTION_NAMES.get(info.get("resolution", -1), "自动分辨率")
        fps = info.get("frame_rate") or 25
        aud = diskread.AUDIO_TYPE_MAP.get(info.get("audio_type", -1), "无音频")
        br = info.get("bit_rate") or 0
        br_str = f" | {br} kbps" if br > 0 else ""
        self.lbl_osd_stream.setText(f"{codec} | {res} | {fps}fps | 音频:{aud}{br_str}")

    def _on_player_state(self, state: str) -> None:
        if state == "playing":
            self.btn_play_pause.setText("⏸ 暂停")
        elif state == "paused":
            self.btn_play_pause.setText("▶ 继续")
        elif state == "stopped":
            self.btn_play_pause.setText("▶ 播放")
        self.status_text.emit(f"分区回放状态: {state}")

    # ================================================================== 抓拍与全屏
    def snapshot_current(self) -> None:
        cell = self.grid.active_cell
        if cell.player is None:
            QMessageBox.information(self, "提示", "请先开始回放再执行抓拍")
            return
        frm = cell.player.latest_frame()
        if frm is None:
            QMessageBox.information(self, "提示", "当前尚未解码出视频画面")
            return
        rgb, w, h = frm
        snap_dir = self._settings.snapshot_dir or os.path.join(os.getcwd(), "snapshots")
        os.makedirs(snap_dir, exist_ok=True)
        ts_name = datetime.datetime.now().strftime("disk_snap_%Y%m%d_%H%M%S.png")
        dest = os.path.join(snap_dir, ts_name)
        img = QImage(rgb, w, h, w * 3, QImage.Format_RGB888).copy()
        if img.save(dest):
            self.status_text.emit(f"抓拍已保存: {dest}")
        else:
            self._error.emit(f"保存抓拍图片失败: {dest}")

    def toggle_fullscreen(self) -> None:
        cell = self.grid.active_cell
        if self._fs is not None:
            cell.bridge.set_target(cell.video)
            try:
                self._fs.close()
            except Exception:
                pass
            self._fs = None
            self.status_text.emit("已退出全屏")
            return
        if cell.player is None or not cell.player.is_running:
            self.status_text.emit("请先开始回放再切换全屏")
            return
        fs = FullscreenPlayer()
        fs.exit_requested.connect(self.toggle_fullscreen)
        cell.bridge.set_target(fs.video)
        self._fs = fs
        self._fs.showFullScreen()
        self.status_text.emit("画面全屏 (按 ESC 或双击退出)")

    # ================================================================== MP4 转换导出
    def _select_all_records(self) -> None:
        for r in range(self.rec_table.rowCount()):
            it = self.rec_table.item(r, 0)
            if it is not None:
                it.setCheckState(Qt.Checked)

    def _invert_record_selection(self) -> None:
        for r in range(self.rec_table.rowCount()):
            it = self.rec_table.item(r, 0)
            if it is not None:
                it.setCheckState(
                    Qt.Unchecked if it.checkState() == Qt.Checked else Qt.Checked)

    def _checked_records(self) -> List[diskread.Record]:
        out: List[diskread.Record] = []
        for r in range(min(self.rec_table.rowCount(), len(self._recs))):
            it = self.rec_table.item(r, 0)
            if it is not None and it.checkState() == Qt.Checked:
                out.append(self._recs[r])
        return out

    def _cancel_export(self) -> None:
        self._export_cancel = True
        self.status_text.emit("正在取消 MP4 导出任务...")

    def export_checked_or_selected(self) -> None:
        """导出勾选项 (批量导出到目录) 或当前选中行 (单个另存为 MP4)。"""
        targets = self._checked_records()
        if not targets:
            idx = self._selected_record_index()
            if idx >= 0:
                targets = [self._recs[idx]]
        if not targets:
            QMessageBox.information(self, "提示", "请先勾选或选中要导出的录像片段")
            return

        init_dir = self._settings.record_dir or os.getcwd()
        if len(targets) == 1:
            r0 = targets[0]
            t_tag = _fmt_time(r0.start_time).replace(":", "").replace(" ", "_").replace("-", "")
            default_name = f"CH{r0.chn + 1:02d}_{t_tag}_blk{r0.block_id}.mp4"
            dest, _ = QFileDialog.getSaveFileName(
                self, "导出 MP4 录像", os.path.join(init_dir, default_name), "MP4 文件 (*.mp4)")
            if not dest:
                return
            jobs = [(r0, dest)]
            out_hint = dest
        else:
            out_dir = QFileDialog.getExistingDirectory(self, "选择批量 MP4 导出目录", init_dir)
            if not out_dir:
                return
            jobs = []
            for i, r in enumerate(targets, start=1):
                t_tag = _fmt_time(r.start_time).replace(":", "").replace(" ", "_").replace("-", "")
                fname = f"{i:03d}_CH{r.chn + 1:02d}_{t_tag}_blk{r.block_id}_seg{r.seg_id}.mp4"
                jobs.append((r, os.path.join(out_dir, fname)))
            out_hint = out_dir

        self._run_export_jobs(jobs, out_hint)

    def export_selected_unit(self) -> None:
        """将当前选中的物理块直接恢复并封装为单个 MP4 文件。"""
        u = self._selected_unit()
        if u is None:
            QMessageBox.information(self, "提示", "请先在存储块列表中选中一个物理块")
            return
        chn = int(self.combo_block_chn.currentData())
        init_dir = self._settings.record_dir or os.getcwd()
        chn_tag = f"CH{chn + 1:02d}" if chn >= 0 else "ALL"
        default_name = f"RAW_Unit{u.unit_id}_{chn_tag}.mp4"
        dest, _ = QFileDialog.getSaveFileName(
            self, "整块恢复导出为 MP4", os.path.join(init_dir, default_name), "MP4 文件 (*.mp4)")
        if not dest:
            return

        self._export_cancel = False
        self.btn_export_mp4.setEnabled(False)
        self.btn_unit_export.setEnabled(False)
        self.btn_cancel_export.setEnabled(True)
        self.progress_export.setValue(5)
        pidx = self._part_idx

        def work() -> None:
            ok = False
            try:
                ok = diskread.export_unit_mp4(
                    pidx,
                    u.unit_id,
                    dest,
                    chn_filter=chn,
                    ffmpeg_path=self.ffmpeg,
                    on_progress=lambda nb: self._export_progress.emit(
                        0, 1, f"已读取 {nb // 1024} KB"),
                    cancel_check=lambda: self._export_cancel,
                )
            except Exception as e:  # noqa: BLE001
                self._error.emit(str(e))
            self._export_finished.emit(1 if ok else 0, 1, dest)

        threading.Thread(target=work, daemon=True).start()

    def _run_export_jobs(
        self,
        jobs: List[Tuple[diskread.Record, str]],
        out_hint: str,
    ) -> None:
        self._export_cancel = False
        self.btn_export_mp4.setEnabled(False)
        self.btn_unit_export.setEnabled(False)
        self.btn_cancel_export.setEnabled(True)
        self.progress_export.setValue(0)
        pidx = self._part_idx
        total = len(jobs)

        def work() -> None:
            ok_cnt = 0
            for idx, (rec, dest) in enumerate(jobs):
                if self._export_cancel:
                    break
                self._export_progress.emit(idx, total, os.path.basename(dest))
                try:
                    if diskread.export_record_mp4(
                        pidx,
                        rec,
                        dest,
                        ffmpeg_path=self.ffmpeg,
                        cancel_check=lambda: self._export_cancel,
                    ):
                        ok_cnt += 1
                except Exception as e:  # noqa: BLE001
                    self._error.emit(str(e))
                    break
            self._export_finished.emit(ok_cnt, total, out_hint)

        threading.Thread(target=work, daemon=True).start()

    def _on_export_progress(self, done_idx: int, total: int, msg: str) -> None:
        pct = int((done_idx / max(1, total)) * 100) if total > 1 else 50
        self.progress_export.setValue(max(5, min(99, pct)))
        self.status_text.emit(f"MP4 转换导出 ({done_idx + 1}/{total}): {msg}")

    def _on_export_finished(self, ok_cnt: int, total: int, out_hint: str) -> None:
        self.btn_export_mp4.setEnabled(True)
        self.btn_unit_export.setEnabled(True)
        self.btn_cancel_export.setEnabled(False)
        self.progress_export.setValue(100 if ok_cnt > 0 else 0)
        if self._export_cancel:
            self.status_text.emit(f"导出已取消 (已完成 {ok_cnt}/{total})")
        elif ok_cnt > 0:
            self.status_text.emit(f"MP4 转换完成 ({ok_cnt}/{total}): {out_hint}")
        else:
            self.status_text.emit("MP4 转换失败 (未生成有效视频帧)")

    # ================================================================== 错误与生命周期
    def _on_need_admin(self, msg: str) -> None:
        """读取裸盘需要管理员权限时, 提示以管理员身份重启。"""
        self.status_text.emit("需要管理员权限才能读取录像分区")
        self.combo_part.blockSignals(True)
        self.combo_part.clear()
        self.combo_part.addItem("(需要管理员权限 — 请点击『刷新磁盘分区』提权重启)")
        self.combo_part.blockSignals(False)
        self.lbl_part_summary.setText("0 个媒体分区")

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("需要管理员权限")
        box.setText("读取 SD 卡/硬盘上的录像分区需要管理员权限。")
        box.setInformativeText(
            f"{msg}\n\n"
            "是否以管理员身份重新启动本程序？\n"
            "（当前窗口会关闭，重启后请重新点击『刷新磁盘分区』）")
        btn_yes = box.addButton("以管理员重启", QMessageBox.AcceptRole)
        box.addButton("取消", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() is not btn_yes:
            self.status_text.emit("已取消提权: 无法读取录像分区")
            return
        if relaunch_as_admin(["--disk-tab"]):
            QApplication.quit()
        else:
            self._error.emit("提权被取消或失败, 无法读取录像分区")

    def _show_error(self, msg: str) -> None:
        self.status_text.emit(f"错误: {msg}")
        QMessageBox.warning(self, "本地回放操作失败", msg)

    @property
    def video(self) -> VideoWidget:
        """当前选中格的视频控件 (供全屏切换等复用)。"""
        return self.grid.active_cell.video

    @property
    def bridge(self) -> FrameBridge:
        """当前选中格的帧桥接。"""
        return self.grid.active_cell.bridge

    def shutdown(self) -> None:
        self._export_cancel = True
        if self._fs is not None:
            self.toggle_fullscreen()
        self.stop()
