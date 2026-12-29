"""录像回放面板 —— 左侧搜索筛选 + 中央播放器 + 底部文件列表。

布局参考专业监控软件回放界面:
  左侧  搜索栏 (设备/日期/通道/类型等筛选条件)
  中上  大画面播放器 + 播放控制栏
  中下  文件列表表格 (双击 → 边获取边回放)
"""

from __future__ import annotations

import datetime
import os
import threading
from typing import List, Optional, Dict, Callable

from PySide6.QtCore import (
    Qt, Signal, QSize, QTimer, QDate)
from PySide6.QtGui import (
    QIcon, QFont, QColor, QPalette,
    QPainter, QPen)
from PySide6.QtWidgets import (
    QWidget, QHBoxLayout, QVBoxLayout, QSplitter,
    QLabel, QPushButton, QComboBox, QSpinBox, QGridLayout,
    QGroupBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QProgressBar, QLineEdit,
    QDateEdit, QTimeEdit, QFrame, QMessageBox,
    QSizePolicy, QSlider, QLayout, QTabWidget)

from .play_view import VideoWidget, FrameBridge
from .playback_grid import PlaybackGrid

# 复用主窗口主题色
THEME = {
    "bg_dark":       "#0a1628",
    "bg_panel":      "#0d2137",
    "bg_card":       "#132f4c",
    "border":        "#1a3a5c",
    "accent":        "#00a8ff",
    "accent_hover":  "#00c6ff",
    "text_primary":  "#e0e0e0",
    "text_secondary":"#8ecae6",
    "text_muted":    "#5a7a94",
    "success":       "#00d68f",
    "warning":       "#ffb800",
    "danger":        "#ff4757",
}


class _SearchPanel(QFrame):
    """左侧搜索筛选栏。"""

    # 搜索按钮点击时发射 (device_key_or_None, chn, start_ts, end_ts,
    #                              file_type, codetype)
    search_requested = Signal(object, int, int, int, int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("pbSearchPanel")
        self.setFixedWidth(260)
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setStyleSheet(f"""
            QFrame#pbSearchPanel {{
                background-color: {THEME['bg_dark']};
                border-right: 1px solid {THEME['border']};
            }}
            QLabel {{
                color: {THEME['text_secondary']};
                font-size: 12px;
            }}
            QComboBox, QSpinBox, QDateEdit, QTimeEdit, QLineEdit {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 4px 6px;
                font-size: 12px;
            }}
            QComboBox::drop-down {{ border: none; }}
            QComboBox QAbstractItemView {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                selection-background-color: {THEME['accent']};
            }}
            QPushButton {{
                background-color: {THEME['accent']};
                color: #fff;
                border: none;
                border-radius: 4px;
                padding: 6px 12px;
                font-size: 13px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {THEME['accent_hover']};
            }}
            QPushButton:disabled {{
                background-color: {THEME['text_muted']};
            }}
            QGroupBox {{
                color: {THEME['text_secondary']};
                font-weight: bold;
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                margin-top: 10px;
                padding-top: 16px;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 8px;
                padding: 0 4px;
            }}
        """)
        vl = QVBoxLayout(self)
        vl.setContentsMargins(6, 6, 6, 6)
        vl.setSpacing(6)

        # ---- 标题 ----
        title = QLabel("🔍 搜索录像")
        title.setStyleSheet(
            f"font-size: 14px; font-weight: bold; "
            f"color: {THEME['text_primary']}; padding-bottom: 4px;")
        vl.addWidget(title)

        # ---- 设备选择 ----
        self.combo_dev = QComboBox()
        self.combo_dev.setToolTip("选择要查询的设备")
        vl.addWidget(self._row("终端设备", self.combo_dev))

        # ---- 日期范围 ----
        today = QDate.currentDate()
        self.date_start = QDateEdit(today)
        self.date_start.setCalendarPopup(True)
        self.date_start.setDisplayFormat("yyyy-MM-dd")
        self.date_end = QDateEdit(today)
        self.date_end.setCalendarPopup(True)
        self.date_end.setDisplayFormat("yyyy-MM-dd")
        vl.addWidget(self._row("开始时间", self.date_start))
        vl.addWidget(self._row("结束时间", self.date_end))

        # ---- 精确时间 ----
        th = QHBoxLayout()
        self.time_start = QTimeEdit()
        self.time_start.setDisplayFormat("HH:mm:ss")
        self.time_start.setTime(datetime.time(0, 0, 0))
        self.time_end = QTimeEdit()
        self.time_end.setDisplayFormat("HH:mm:ss")
        self.time_end.setTime(datetime.time(23, 59, 59))
        th.addWidget(self.time_start)
        th.addWidget(QLabel("~"))
        th.addWidget(self.time_end)
        vl.addWidget(self._row("精确时间", th))

        # ---- 通道 ----
        self.spin_chn = QSpinBox()
        self.spin_chn.setRange(0, 16)  # 0=所有通道
        self.spin_chn.setValue(0)
        self.spin_chn.setSpecialValueText("所有")
        vl.addWidget(self._row("通道", self.spin_chn))

        # ---- 媒体类型 ----
        self.combo_media = QComboBox()
        self.combo_media.addItems(["音视频", "图片"])
        vl.addWidget(self._row("媒体类型", self.combo_media))

        # ---- 码流类型 ----
        self.combo_stream = QComboBox()
        self.combo_stream.addItems(["所有", "主码流", "子码流"])
        vl.addWidget(self._row("码流类型", self.combo_stream))

        # ---- 存储类型 ----
        self.combo_storage = QComboBox()
        self.combo_storage.addItems(["所有", "主存", "异常"])
        vl.addWidget(self._row("存储类型", self.combo_storage))

        vl.addSpacing(8)

        # ---- 搜索按钮 ----
        self.btn_search = QPushButton("🔎 搜索")
        self.btn_search.clicked.connect(self._on_search)
        vl.addWidget(self.btn_search)

        vl.addStretch(1)

    def _row(self, label: str, widget) -> QWidget:
        """构建「标签 + 控件」行, 返回 QWidget 容器。"""
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        lbl = QLabel(label)
        lbl.setFixedWidth(70)
        h.addWidget(lbl)
        if isinstance(widget, QLayout):
            h.addLayout(widget)
        else:
            h.addWidget(widget)
        return row

    def set_devices(self, devices: list) -> None:
        """填充设备下拉列表。devices 为 [(devid_str, ip, port), ...]。"""
        self.combo_dev.clear()
        if not devices:
            self.combo_dev.addItem("无设备")
        else:
            for d in devices:
                devid, ip, port = d[0] if len(d) > 0 else "?", \
                                   d[1] if len(d) > 1 else "?", \
                                   d[2] if len(d) > 2 else 5677
                self.combo_dev.addItem(f"{devid} ({ip}:{port})", (devid, ip, port))

    def _on_search(self) -> None:
        """收集筛选条件并发射信号。"""
        import os
        _LOG = os.path.join(os.environ.get("TEMP", "C:\\tmp"), "dvr_search.log")
        dev_data = self.combo_dev.currentData()  # tuple or None
        chn = self.spin_chn.value()             # 0=all
        ds = self.date_start.date().toPython()
        de = self.date_end.date().toPython()
        ts = self.time_start.time().toPython()
        te = self.time_end.time().toPython()

        start_dt = datetime.datetime(ds.year, ds.month, ds.day,
                                     ts.hour, ts.minute, ts.second)
        end_dt = datetime.datetime(de.year, de.month, de.day,
                                   te.hour, te.minute, te.second)

        # 设备时间戳为东八区(本地)墙钟直接当 time_t, 按设备本地时区解释, 不做 UTC 偏移
        _CST8 = datetime.timezone(datetime.timedelta(hours=8))
        start_ts = int(start_dt.replace(tzinfo=_CST8).timestamp())
        end_ts = int(end_dt.replace(tzinfo=_CST8).timestamp())

        file_type = 0 if self.combo_media.currentIndex() == 0 else 1
        ct_idx = self.combo_stream.currentIndex()
        codetype = 0 if ct_idx == 0 else (1 if ct_idx == 1 else 2)

        with open(_LOG, "a", encoding="utf-8") as _f:
            _f.write(f"[_SearchPanel._on_search] dev_data={dev_data!r} "
                     f"chn={chn} start_ts={start_ts} end_ts={end_ts} "
                     f"ft={file_type} codetype={codetype}\n")
        self.search_requested.emit(dev_data, chn, start_ts, end_ts,
                                    file_type, codetype)


class _PlayerArea(QWidget):
    """中央播放器区域：多通道分格画面 + 播放控制栏。

    分格数按本次检索结果里的通道数自动决定 (1/2/4 格), 每格独立选通道、
    独立一路 MediaStream, 支持多通道同时在线回放。

    信号:
      audio_toggled(bool)  — 用户切换音频开关
      stop_requested       — 用户点停止
      fullscreen_requested — 用户点全屏
      cell_activated(int)  — 用户点了某个画面 (切换主控格)
    """

    audio_toggled = Signal(bool)
    stop_requested = Signal()
    fullscreen_requested = Signal()
    cell_activated = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._audio_on = False
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setStyleSheet(f"""
            QWidget#playerArea {{
                background-color: {THEME['bg_dark']};
            }}
            VideoWidget {{
                background-color: #000;
                border: 2px solid {THEME['border']};
                border-radius: 4px;
            }}
        """)
        self.setObjectName("playerArea")
        vl = QVBoxLayout(self)
        vl.setContentsMargins(4, 4, 4, 4)
        vl.setSpacing(4)

        # ---- 视频渲染区: 按通道数自动 1/2/4 分格 ----
        self.grid = PlaybackGrid()
        self.grid.setMinimumHeight(300)
        self.grid.clear_all("双击下方文件开始回放")
        self.grid.cell_activated.connect(self.cell_activated)
        vl.addWidget(self.grid, 1)

        # ---- 控制栏 ----
        ctrl = QWidget()
        ctrl.setFixedHeight(48)
        ctrl.setStyleSheet(f"""
            QWidget#playerCtrl {{
                background-color: {THEME['bg_panel']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
            }}
            QPushButton {{
                background: transparent;
                color: {THEME['text_primary']};
                border: none;
                font-size: 18px;
                padding: 4px 10px;
                min-width: 32px;
            }}
            QPushButton:hover {{
                color: {THEME['accent']};
                background-color: {THEME['bg_card']};
                border-radius: 4px;
            }}
            QLabel {{ color: {THEME['text_secondary']}; font-size: 13px; }}
            QSlider::groove:horizontal {{
                height: 4px;
                background: {THEME['bg_card']};
                border-radius: 2px;
            }}
            QSlider::handle:horizontal {{
                width: 14px;
                height: 14px;
                margin: -5px 0;
                background: {THEME['accent']};
                border-radius: 7px;
            }}
            QSlider::sub-page:horizontal {{
                background: {THEME['accent']};
                border-radius: 2px;
            }}
        """)
        ctrl.setObjectName("playerCtrl")
        cl = QHBoxLayout(ctrl)
        cl.setContentsMargins(8, 2, 8, 2)

        # ⚙ 设置
        btn_set = QPushButton("⚙")
        btn_set.setToolTip("设置")
        cl.addWidget(btn_set)

        # 速度 1X
        self.lbl_speed = QLabel("1X")
        self.lbl_speed.setStyleSheet(
            f"font-weight: bold; color: {THEME['text_primary']}; "
            f"min-width: 36px;")
        cl.addWidget(self.lbl_speed)

        cl.addSpacing(8)

        # ⏮ 上一步
        btn_prev = QPushButton("⏮")
        btn_prev.setToolTip("上一步")
        cl.addWidget(btn_prev)

        # ▶ 播放 / ⏸ 暂停
        self.btn_play = QPushButton("▶")
        self.btn_play.setToolTip("播放 / 暂停")
        self.btn_play.setStyleSheet("""
            QPushButton {
                font-size: 22px;
                color: #00d68f;
                min-width: 40px;
            }
        """)
        cl.addWidget(self.btn_play)

        # ⏹ 停止
        self.btn_stop = QPushButton("⏹")
        self.btn_stop.setToolTip("停止回放")
        self.btn_stop.clicked.connect(self.stop_requested.emit)
        cl.addWidget(self.btn_stop)

        # ⏭ 下一步
        btn_next = QPushButton("⏭")
        btn_next.setToolTip("下一步")
        cl.addWidget(btn_next)

        cl.addStretch(1)

        # 🔊 音频开关
        self.btn_audio = QPushButton("🔇")
        self.btn_audio.setToolTip("音频: 关闭 (点击开启)")
        self.btn_audio.clicked.connect(self._toggle_audio)
        cl.addWidget(self.btn_audio)

        # 🔊 音量滑块
        self.slider_vol = QSlider(Qt.Horizontal)
        self.slider_vol.setRange(0, 100)
        self.slider_vol.setValue(80)
        self.slider_vol.setFixedWidth(80)
        cl.addWidget(self.slider_vol)

        cl.addSpacing(8)

        # ⛶ 全屏
        self.btn_fs = QPushButton("⛶")
        self.btn_fs.setToolTip("全屏")
        self.btn_fs.clicked.connect(self.fullscreen_requested.emit)
        cl.addWidget(self.btn_fs)

        vl.addWidget(ctrl)

        # ---- 时间显示行 ----
        time_row = QHBoxLayout()
        self.lbl_time_pos = QLabel("00:00:00")
        self.lbl_time_pos.setAlignment(Qt.AlignCenter)
        self.lbl_time_pos.setStyleSheet(
            f"font-size: 14px; color: {THEME['text_primary']};"
            f" font-weight: bold; min-width: 90px;")
        time_row.addWidget(self.lbl_time_pos)
        time_row.addStretch(1)
        self.lbl_time_total = QLabel("00:00:00")
        self.lbl_time_total.setAlignment(Qt.AlignCenter)
        self.lbl_time_total.setStyleSheet(
            f"font-size: 14px; color: {THEME['text_muted']};"
            f" min-width: 90px;")
        time_row.addWidget(self.lbl_time_total)
        vl.addLayout(time_row)

    @property
    def is_audio_on(self) -> bool:
        return self._audio_on

    # ---- 画面格访问 ------------------------------------------------------
    @property
    def video(self) -> VideoWidget:
        """当前选中格的视频控件 (兼容旧调用)。"""
        return self.grid.active_cell.video

    @property
    def bridge(self) -> FrameBridge:
        """当前选中格的帧桥接 (兼容旧调用)。"""
        return self.grid.active_cell.bridge

    def clear_all(self, text: str) -> None:
        self.grid.clear_all(text)

    def stop_all_streams(self) -> None:
        self.grid.stop_all()

    def set_channels(self, channels) -> int:
        """按通道列表决定分格数并填充各格下拉框, 返回生效格数。"""
        chans = sorted({int(c) for c in channels}) if channels else []
        if not chans:
            self.grid.set_layout(1)
            self.grid.set_channels([0])
            return 1
        n = 1 if len(chans) <= 1 else (2 if len(chans) == 2 else 4)
        self.grid.set_layout(n)
        self.grid.set_channels(chans)
        return n

    def cell_index_for_channel(self, chn: int) -> int:
        """找到显示指定通道的格; 没有则返回当前选中格。"""
        for cell in self.grid.cells_in_use():
            if cell.channel == chn:
                return cell.index
        return self.grid.active_index

    def set_audio_state(self, on: bool) -> None:
        """设置音频开关状态（外部调用）。"""
        self._audio_on = on
        self._update_audio_btn()

    def _toggle_audio(self) -> None:
        self._audio_on = not self._audio_on
        self._update_audio_btn()
        self.audio_toggled.emit(self._audio_on)

    def _update_audio_btn(self) -> None:
        if self._audio_on:
            self.btn_audio.setText("🔊")
            self.btn_audio.setToolTip("音频: 开启 (点击关闭)")
        else:
            self.btn_audio.setText("🔇")
            self.btn_audio.setToolTip("音频: 关闭 (点击开启)")


class _FileTable(QTableWidget):
    """底部文件列表表格。"""

    # 双击一行时发射 (file_dict,)
    file_double_clicked = Signal(dict)
    # 用户选中某行后点「播放」时发射 (file_dict,)
    play_requested = Signal(dict)
    # 用户选中某行后点「下载」时发射 (file_dict,)
    download_requested = Signal(dict)

    HEADERS = ["序号", "时间", "时长", "类型", "终端设备",
               "通道", "标签", "位置", "大小(MB)", "其他信息"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._files: list = []
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setColumnCount(len(self.HEADERS))
        self.setHorizontalHeaderLabels(self.HEADERS)
        self.setAlternatingRowColors(True)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.verticalHeader().setVisible(False)
        self.doubleClicked.connect(self._on_double_click)

        # 列宽策略
        hdr = self.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)  # 序号
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)           # 时间
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)  # 时长
        hdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)  # 类型
        hdr.setSectionResizeMode(4, QHeaderView.ResizeToContents)  # 终端设备
        hdr.setSectionResizeMode(5, QHeaderView.ResizeToContents)  # 通道
        hdr.setSectionResizeMode(6, QHeaderView.ResizeToContents)  # 标签
        hdr.setSectionResizeMode(7, QHeaderView.ResizeToContents)  # 位置
        hdr.setSectionResizeMode(8, QHeaderView.ResizeToContents)  # 大小
        hdr.setSectionResizeMode(9, QHeaderView.Stretch)           # 其他信息

        self.setStyleSheet(f"""
            QTableWidget {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                gridline-color: {THEME['border']};
                alternate-background-color: {THEME['bg_card']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
            }}
            QTableWidget::item:selected {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
            QHeaderView::section {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                padding: 6px 4px;
                border: none;
                border-bottom: 1px solid {THEME['border']};
                border-right: 1px solid {THEME['border']};
                font-size: 12px;
            }}
        """)

    def fill_files(self, files: list) -> None:
        """填充文件列表。files 为 [dict, ...]，每项来自 protocol.parse_file_list。"""
        self._files = files or []
        # 填充前禁用排序，避免 setItem 后行被排到不可见位置
        self.setSortingEnabled(False)
        self.setRowCount(len(files))
        ok = 0
        for row, f in enumerate(files):
            try:
                name = f.get("name", "")
                size_mb = round(f.get("size", 0) / (1024 * 1024), 2)
                date = f.get("date", 0)
                tstr = (datetime.datetime.utcfromtimestamp(date).strftime(
                            "%Y-%m-%d %H:%M:%S") if date and date > 0 else "-")
                chn = f.get("chn", "-")
                ftype = f.get("filetype", "-")
                alarm = f.get("alarmtype", "-")

                vals = [
                    str(row + 1),
                    tstr,
                    "-",  # 时长（协议未提供，留空或估算）
                    ftype,
                    "-",  # 终端设备名（由上层填充）
                    str(chn),
                    "-",  # 标签
                    name.split("/")[-1] if "/" in name else name,
                    f"{size_mb:.2f}",
                    f"报警:{alarm}" if alarm != "-" and alarm != 0 else "-",
                ]
                for col, v in enumerate(vals):
                    item = QTableWidgetItem(str(v))
                    item.setData(Qt.UserRole, f)
                    self.setItem(row, col, item)
                ok += 1
            except Exception:
                # 单行异常（如设备返回异常字段）不拖垮整表
                pass

    def selected_file(self) -> Optional[dict]:
        """返回当前选中行的文件字典，无选中返回 None。"""
        rows = self.selectedItems()
        if not rows:
            return None
        return rows[0].data(Qt.UserRole)

    def clear_files(self) -> None:
        self._files = []
        self.setRowCount(0)

    def _on_double_click(self, index) -> None:
        import os as _os
        row = index.row()
        _log = _os.path.join(_os.environ.get("TEMP", ""), "dvr_pb.log")
        with open(_log, "a") as _fh:
            _fh.write(f"[DBL-CLICK] row={row}, _files_len={len(self._files)}, "
                      f"in_range={0 <= row < len(self._files)}\n")
        if 0 <= row < len(self._files):
            self.file_double_clicked.emit(self._files[row])


class PlaybackPanel(QWidget):
    """完整录像回放面板。

    布局:
      ┌──────────┬─────────────────────────────────────┐
      │ 搜索栏   │          大画面播放器              │
      │ (筛选)   │          + 控制栏                  │
      │          ├─────────────────────────────────────┤
      │          │       文件列表表格                 │
      └──────────┴─────────────────────────────────────┘

    对外信号:
      search_requested(dev_data, chn, start, end, ftype, ctype)
      play_file(file_dict)         — 双击文件或点播放
      download_file(file_dict)     — 点下载
      audio_toggle(on/off)         — 音频开关变化
      playback_stop                — 点停止
      playback_fullscreen          — 点全屏
    """

    search_requested = Signal(object, int, int, int, int, int)
    play_file = Signal(dict)
    download_file = Signal(dict)
    audio_toggle = Signal(bool)
    playback_stop = Signal()
    playback_fullscreen = Signal()
    # (cell_idx, chn) 用户手动改了某画面的通道下拉框
    channel_changed = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._setup_ui()
        self._wire()

    def _setup_ui(self) -> None:
        self.setStyleSheet(f"""
            QWidget#PlaybackPanel {{
                background-color: {THEME['bg_dark']};
            }}
            QPushButton {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 5px 14px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
            QPushButton:disabled {{
                color: {THEME['text_muted']};
            }}
            QProgressBar {{
                background-color: {THEME['bg_card']};
                border: 1px solid {THEME['border']};
                border-radius: 3px;
                text-align: center;
                color: {THEME['text_primary']};
            }}
            QProgressBar::chunk {{
                background-color: {THEME['accent']};
                border-radius: 2px;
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
                padding: 6px 20px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
            }}
            QTabBar::tab:selected {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
        """)
        self.setObjectName("PlaybackPanel")

        main_h = QHBoxLayout(self)
        main_h.setContentsMargins(0, 0, 0, 0)
        main_h.setSpacing(0)

        # ====== 左侧搜索栏 ======
        self.search_panel = _SearchPanel()
        main_h.addWidget(self.search_panel)

        # ====== 右侧: 播放器 + 文件列表 ======
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(4, 4, 4, 4)
        rv.setSpacing(4)

        # ---- 播放器区域 ----
        self.player_area = _PlayerArea()
        rv.addWidget(self.player_area, 3)  # stretch=3 占大部分空间

        # ---- 底部 Tab: 文件 / 下载 ----
        self.bottom_tabs = QTabWidget()

        # --- 文件 tab ---
        file_tab = QWidget()
        fl = QVBoxLayout(file_tab)
        fl.setContentsMargins(2, 2, 2, 2)

        # 操作按钮行
        btn_row = QHBoxLayout()
        self.btn_play_sel = QPushButton("▶ 播放选中")
        self.btn_dl_sel = QPushButton("⬇ 下载选中")
        self.pb_dl_progress = QProgressBar()
        self.pb_dl_progress.setRange(0, 100)
        self.pb_dl_progress.setValue(0)
        self.pb_dl_progress.setFixedWidth(200)
        btn_row.addWidget(self.btn_play_sel)
        btn_row.addWidget(self.btn_dl_sel)
        btn_row.addWidget(self.pb_dl_progress)
        btn_row.addStretch(1)
        fl.addLayout(btn_row)

        # 文件表格
        self.file_table = _FileTable()
        fl.addWidget(self.file_table, 1)
        self.bottom_tabs.addTab(file_tab, "文件")

        # --- 下载 tab (保留用于未来扩展) ---
        dl_tab = QWidget()
        dl_layout = QVBoxLayout(dl_tab)
        dl_layout.addWidget(QLabel("下载任务将在此处显示..."))
        dl_layout.addStretch(1)
        self.bottom_tabs.addTab(dl_tab, "下载")

        rv.addWidget(self.bottom_tabs, 2)  # stretch=2

        main_h.addWidget(right, 1)

    def _wire(self) -> None:
        # 搜索
        self.search_panel.search_requested.connect(self.search_requested.emit)
        # 文件操作
        self.file_table.file_double_clicked.connect(self.play_file.emit)
        self.file_table.play_requested.connect(self.play_file.emit)
        self.btn_play_sel.clicked.connect(
            lambda: (self._log_click("play"),
                     self._emit_selected(self.file_table.play_requested, "play")))
        self.btn_dl_sel.clicked.connect(
            lambda: (self._log_click("download"),
                     self._emit_selected(self.download_file, "download")))
        # 播放控制
        self.player_area.audio_toggled.connect(self.audio_toggle.emit)
        self.player_area.stop_requested.connect(self.playback_stop.emit)
        self.player_area.fullscreen_requested.connect(
            self.playback_fullscreen.emit)
        # 某格手动改通道 -> 上层按该通道重新起流
        self.player_area.grid.channel_changed.connect(self.channel_changed.emit)

    @property
    def files(self) -> list:
        """当前文件列表 (底层表格持有的原始 dict 列表)。"""
        return list(getattr(self.file_table, "_files", []) or [])

    def _log_click(self, kind: str) -> None:
        import os as _os
        _log = _os.path.join(_os.environ.get("TEMP", ""), "dvr_pb.log")
        with open(_log, "a") as _fh:
            _fh.write(f"[CLICK] btn={kind}\n")

    def _emit_selected(self, sig: Signal, kind: str = "") -> None:
        import os as _os
        _log = _os.path.join(_os.environ.get("TEMP", ""), "dvr_pb.log")
        f = self.file_table.selected_file()
        n_sel = len(self.file_table.selectedItems())
        with open(_log, "a") as _fh:
            _fh.write(f"[SEL] kind={kind}, selected={f is not None}, "
                      f"selectedItems={n_sel}\n")
        if f:
            sig.emit(f)
        else:
            QMessageBox.information(self, "提示", "请先在文件列表中选中一行")

    # ---- 公共 API --------------------------------------------------------
    def set_device_list(self, devices: list) -> None:
        """更新搜索栏的设备列表。[(devid, ip, port), ...]"""
        self.search_panel.set_devices(devices)

    def fill_file_list(self, files: list) -> None:
        """填充文件表格并自动选中第一行，并切到「文件」标签页。"""
        self.file_table.fill_files(files)
        if files:
            self.file_table.selectRow(0)
        # 搜索结果在「文件」标签页; 自动切过去, 避免用户停留在「下载」空页
        self.bottom_tabs.setCurrentIndex(0)
        # 按本次检索结果里出现的通道数自动分格
        self.apply_channels_from_files(files)

    def apply_channels_from_files(self, files: list) -> int:
        """按文件列表里出现的通道号决定分格数, 返回分格数。"""
        chans = set()
        for f in (files or []):
            try:
                chans.add(int(f.get("chn", 0)))
            except (TypeError, ValueError):
                continue
        n = self.player_area.set_channels(chans)
        self._channels = sorted(chans)
        return n

    @property
    def channels(self) -> List[int]:
        return list(getattr(self, "_channels", []))

    def clear_player(self) -> None:
        """清空所有画面格。

        先作废帧桥接, 否则停止瞬间仍在排队的帧会把画面重新画出来。
        """
        self.player_area.grid.stop_all()
        self.player_area.clear_all("双击下方文件开始回放")

    @property
    def bridge(self) -> FrameBridge:
        """当前选中格的帧桥接 (供全屏等用途)。"""
        return self.player_area.bridge

    @property
    def video_widget(self) -> VideoWidget:
        """当前选中格的视频控件 (供全屏等用途)。"""
        return self.player_area.video

    def set_download_progress(self, pct: int) -> None:
        """更新下载进度条 0~100。"""
        self.pb_dl_progress.setValue(pct)

    def status_text(self, text: str) -> None:
        """在当前画面格显示状态文字。"""
        self.player_area.video.clear_view(text)
