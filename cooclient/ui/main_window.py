"""DvrMangerTool 主窗口 —— 监控上位机风格。

布局参考专业监控软件:
  左侧  设备树 (QTreeWidget, 设备/通道层级)
  中上  工具栏 (分格切换/全屏/抓拍/录像)
  中央  VideoGrid 多画面矩阵
  中下  信息面板 (Tab 页签)
  底部  状态栏
"""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import datetime
from typing import List, Optional, Dict

from PySide6.QtCore import Qt, Signal, QTimer, QSize, QUrl, QSettings
from PySide6.QtGui import (
    QIcon, QFont, QColor, QPalette, QPixmap,
    QLinearGradient, QPainter, QBrush, QPen, QAction,
    QDesktopServices)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QSplitter, QTreeWidget, QTreeWidgetItem, QLabel,
    QLineEdit, QPushButton, QComboBox, QSpinBox, QGridLayout,
    QGroupBox, QTabWidget, QTableWidget, QTableWidgetItem,
    QHeaderView, QProgressBar, QTextBrowser,
    QToolBar, QStyleFactory, QDateEdit,
    QListWidget, QListWidgetItem, QMessageBox,
    QInputDialog, QFrame, QMenu, QFileDialog, QDialog,
    QStackedWidget, QSizePolicy)

from .. import protocol as P
from .. import discovery
from ..device import (
    Device, fetch_product_status, fetch_device_status,
    query_files, query_files_all)
from ..media import MediaStream, download_recording
from ..ffmpeg_locate import find_ffmpeg
from ..config import AppSettings
from .play_view import FillButton, VideoWidget, FrameBridge, FullscreenPlayer
from .video_cell import VideoCell
from .video_grid import VideoGrid, LAYOUT_OPTIONS
from .settings_dialog import SettingsDialog
from ..local_player import LocalFilePlayer
from .disk_panel import DiskPanel, Navigation



# ========================================================================
# 全局中性黑灰主题色
# ========================================================================
THEME = {
    "bg_dark":       "#0d1117",      # 主背景中性黑灰黑
    "bg_panel":      "#121821",      # 面板背景
    "bg_card":       "#18222e",      # 卡片背景
    "border":        "#273443",      # 边框
    "accent":        "#4aa3ff",      # 高亮蓝（选中/激活）
    "accent_hover":  "#5cb0ff",      # 悬停
    "text_primary":  "#e6edf3",      # 主文字
    "text_secondary":"#8b98a9",      # 次要文字
    "text_muted":    "#6b7787",      # 弱化文字
    "success":       "#3fb950",      # 成功绿
    "warning":       "#e3b341",      # 警告黄
    "danger":        "#f47067",      # 错误红
}


def _find_app_icon() -> Optional[str]:
    """定位 app.ico。"""
    here = os.path.dirname(os.path.abspath(__file__))
    cands: list = []
    if getattr(sys, "frozen", False):
        cands.append(os.path.join(getattr(sys, "_MEIPASS", ""), "app.ico"))
    cands.append(os.path.join(here, "..", "..", "app.ico"))
    cands.append(os.path.join(here, "..", "..", "..", "app.ico"))
    for c in cands:
        if os.path.isfile(c):
            return os.path.abspath(c)
    return None


def _apply_app_theme(app: QApplication) -> None:
    """设置全局中性黑灰暗色主题。"""
    app.setStyle(QStyleFactory.create("Fusion"))

    palette = QPalette()
    bg = QColor(THEME["bg_dark"])
    palette.setColor(QPalette.Window, bg)
    palette.setColor(QPalette.WindowText, QColor(THEME["text_primary"]))
    palette.setColor(QPalette.Base, QColor(THEME["bg_panel"]))
    palette.setColor(QPalette.AlternateBase, QColor(THEME["bg_card"]))
    palette.setColor(QPalette.ToolTipBase, QColor("#ffffff"))
    palette.setColor(QPalette.ToolTipText, QColor("#000000"))
    palette.setColor(QPalette.Text, QColor(THEME["text_primary"]))
    palette.setColor(QPalette.Button, QColor(THEME["bg_card"]))
    palette.setColor(QPalette.ButtonText, QColor(THEME["text_primary"]))
    palette.setColor(QPalette.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.Highlight, QColor(THEME["accent"]))
    palette.setColor(QPalette.HighlightedText, QColor("#000000"))

    app.setPalette(palette)


# ========================================================================
# 主窗口
# ========================================================================

class MainWindow(QMainWindow):
    _device_found = Signal(str, str, int, object)
    _scan_done = Signal(int)
    _files_loaded = Signal(object, list)
    _download_progress = Signal(int)
    _status = Signal(str)
    # 设备信息后台线程 -> 主线程 (threading.Thread 无 Qt 事件循环,
    # 不能用 QTimer.singleShot 回填 UI, 必须用信号跨线程排队)
    _dev_card_ready = Signal(object, object, object)
    _info_table_ready = Signal(object, list)
    _local_file_ready = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("DvrMangerTool")
        self._fit_to_screen()
        icon_path = _find_app_icon()
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))

        self.devices: List[Device] = []
        self.current: Optional[Device] = None

        # 参数配置 (持久化)
        self.settings = AppSettings()
        self.ffmpeg = self.settings.effective_ffmpeg(find_ffmpeg())
        self._snap_dir = self.settings.snapshot_dir or os.path.join(
            os.getcwd(), "snapshots")
        os.makedirs(self._snap_dir, exist_ok=True)

        # 当前选中的视频格索引 (用于"点击播放该通道")
        self._active_cell_idx: int = 0

        # 单通道全屏状态
        self._fs = None           # FullscreenPlayer 实例
        self._fs_cell = None      # 进入全屏时对应的 VideoCell

        # 本地录像文件列表 (持久化于 QSettings)
        self.local_files: list = []


        _apply_app_theme(QApplication.instance())
        self._setup_ui()
        self._wire_signals()
        self._apply_settings_to_ui()
        self._load_local_files()
        self._status.emit(
            f"就绪 | ffmpeg: {os.path.basename(self.ffmpeg) if self.ffmpeg else '未找到!'}")

    def closeEvent(self, event) -> None:
        self.exit_fullscreen()
        self.video_grid.stop_all()
        self.playback_panel.shutdown()
        self.disk_panel.shutdown()
        super().closeEvent(event)

    def _fit_to_screen(self) -> None:
        """窗口尺寸适配主屏可用区域并居中。

        双屏 / 低分辨率 / DPI 缩放下, 固定 1400x900 可能超过屏幕可用区,
        且默认位置落在左上角导致左侧/顶部越界 (截图"只出现一半"的根因)。
        这里把窗口钳制到主屏可用区并居中显示。
        """
        screen = QApplication.primaryScreen()
        if screen is None:
            self.resize(1400, 900)
            return
        avail = screen.availableGeometry()  # 去掉任务栏后的可用区 (逻辑像素)
        margin = 16
        w = min(1400, avail.width() - margin * 2)
        h = min(900, avail.height() - margin * 2)
        w = max(w, 800)
        h = max(h, 560)
        self.resize(w, h)
        # 居中到主屏 (avail.x()/y() 在双屏下可能是非零偏移, move 用全局坐标)
        x = avail.x() + (avail.width() - w) // 2
        y = avail.y() + (avail.height() - h) // 2
        self.move(x, y)

    # ------------------------------------------------------------------ UI
    def _setup_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ====== 顶部导航栏 (实时预览 / 在线回放 / 本地回放) ======
        self.nav = Navigation(self)
        root.addWidget(self.nav)

        # ====== 内容切换区 (QStackedWidget) ======
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(1024, 560)
        root.addWidget(self.stack, 1)

        # ---- Page 0: 实时预览 (原有布局: 工具栏 + 左树 + 右网格+信息) ----
        live_page = QWidget()
        live_root = QVBoxLayout(live_page)
        live_root.setContentsMargins(0, 0, 0, 0)
        live_root.setSpacing(0)

        # 实时预览工具栏 (分格/码流/全屏/抓拍等)
        toolbar = self._build_toolbar()
        live_root.addWidget(toolbar)

        # 左树 + 右侧主体
        live_body = QHBoxLayout()
        live_body.setContentsMargins(0, 0, 0, 0)
        live_body.setSpacing(0)

        left_panel = self._build_left_panel()
        live_body.addWidget(left_panel)

        right_panel = self._build_right_panel()
        live_body.addWidget(right_panel, 1)
        live_root.addLayout(live_body)
        self.stack.addWidget(live_page)  # index 0

        # ---- Page 1: 在线回放 (新 PlaybackPanel) ----
        self.playback_panel = DiskPanel(online=True)
        self.playback_panel.status_text.connect(self._status.emit)
        self.stack.addWidget(self.playback_panel)  # index 1

        # ---- Page 2: 本地回放 (DiskPanel) ----
        self.disk_panel = DiskPanel()
        self.disk_panel.status_text.connect(self._status.emit)
        self.stack.addWidget(self.disk_panel)  # index 2

        # ====== 状态栏 ======
        self._build_statusbar()

        self.nav.bind(self.disk_panel, self.playback_panel)
        self.nav.selected.connect(self._switch_nav)
        self._switch_nav(2)

    def _switch_nav(self, idx: int) -> None:
        if idx != 1:
            self.playback_panel.player.leave()
        if idx != 2:
            self.disk_panel.player.leave()
        self.stack.setCurrentIndex(idx)
        self.nav.set_module(idx)
        if idx == 1 and self.btn_scan.isEnabled():
            self._sync_devices_to_playback()

    def open_disk_tab(self) -> None:
        self._switch_nav(2)

    # ---- 工具栏 --------------------------------------------------------
    def _build_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setStyleSheet(f"""
            QWidget {{
                background-color: {THEME['bg_panel']};
                border-bottom: 1px solid {THEME['border']};
                padding: 4px 8px;
            }}
            QPushButton {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 4px 12px;
                font-size: 13px;
                min-width: 36px;
            }}
            QPushButton:hover {{
                background-color: {THEME['accent']};
                color: #fff;
                border-color: {THEME['accent']};
            }}
            QPushButton:checked {{
                background-color: {THEME['accent']};
                color: #fff;
                border-color: {THEME['accent']};
                font-weight: bold;
            }}
            QLabel {{ color: {THEME['text_secondary']}; font-size: 13px; }}
            QComboBox {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 3px 8px;
                min-width: 80px;
            }}
            QComboBox::drop-down {{ border: none; width: 20px; }}
            QComboBox QAbstractItemView {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                selection-background-color: {THEME['accent']};
            }}
        """)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(8, 4, 8, 4)

        # 分格切换按钮组
        layout.addWidget(QLabel("分格:"))
        self._layout_buttons: list = []
        self._layout_group = []
        for n in LAYOUT_OPTIONS:
            btn = QPushButton(str(n))
            btn.setCheckable(True)
            btn.setToolTip(f"{n} 分格")
            if n == 4:
                btn.setChecked(True)
            btn.clicked.connect(lambda checked, val=n: self._on_layout_btn(val))
            layout.addWidget(btn)
            self._layout_buttons.append(btn)
            self._layout_group.append(btn)

        layout.addSpacing(16)

        # 码流选择
        layout.addWidget(QLabel("码流:"))
        self.stream_combo = QComboBox()
        self.stream_combo.addItems(["主码流", "子码流"])
        layout.addWidget(self.stream_combo)
        layout.addSpacing(16)

        # 功能按钮
        layout.addWidget(FillButton())
        self.btn_fullscreen = QPushButton("全屏")
        self.btn_fullscreen.setToolTip("全屏显示当前选中画面")
        self.btn_snap = QPushButton("抓拍")
        self.btn_key = QPushButton("关键帧")
        self.btn_web = QPushButton("设备Web")
        self.btn_web.setToolTip("打开当前选中设备的 Web 管理页面")
        self.btn_config = QPushButton("参数配置")
        self.btn_config.setToolTip("打开参数配置对话框")
        for b in (self.btn_fullscreen, self.btn_snap, self.btn_key,
                  self.btn_web, self.btn_config):
            layout.addWidget(b)
        self.btn_snap.clicked.connect(self.snapshot)
        self.btn_key.clicked.connect(self.request_key)
        self.btn_fullscreen.clicked.connect(self.toggle_fullscreen)
        self.btn_web.clicked.connect(self.open_current_web)
        self.btn_config.clicked.connect(self.open_settings)

        layout.addStretch(1)

        # 设备摘要
        self.toolbar_info = QLabel("未连接设备")
        self.toolbar_info.setStyleSheet(f"color: {THEME['text_muted']}; font-size: 12px;")
        layout.addWidget(self.toolbar_info)

        return bar

    # ---- 左侧设备树 ----------------------------------------------------
    def _build_left_panel(self) -> QWidget:
        panel = QWidget()
        panel.setFixedWidth(300)
        panel.setStyleSheet(f"""
            QWidget#leftPanel {{
                background-color: {THEME['bg_dark']};
                border-right: 1px solid {THEME['border']};
            }}
            QTreeWidget {{
                background-color: {THEME['bg_dark']};
                color: {THEME['text_primary']};
                border: none;
                outline: none;
                font-size: 13px;
            }}
            QTreeWidget::item {{
                padding: 3px 2px;
                height: 24px;
            }}
            QTreeWidget::item:selected {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
            QTreeWidget::item:hover {{
                background-color: {THEME['bg_card']};
            }}
            QHeaderView::section {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_secondary']};
                padding: 4px;
                border: none;
                border-bottom: 1px solid {THEME['border']};
            }}
            QLineEdit {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 5px 8px;
            }}
            QPushButton {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 5px 10px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
            QLabel {{ color: {THEME['text_secondary']}; font-size: 12px; }}
            QSpinBox {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 2px 4px;
            }}
        """)
        panel.setObjectName("leftPanel")

        lv = QVBoxLayout(panel)
        lv.setContentsMargins(4, 4, 4, 4)
        lv.setSpacing(4)

        # 搜索框 + 扫描按钮行
        top = QHBoxLayout()
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索设备 / IP ...")
        top.addWidget(self.search_edit)
        self.btn_add = QPushButton("手动添加")
        self.btn_add.clicked.connect(self.manual_add)
        top.addWidget(self.btn_add)
        lv.addLayout(top)

        # 设备树
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["设备 / 通道"])
        self.tree.setHeaderHidden(True)
        self.tree.itemClicked.connect(self._on_tree_clicked)
        self.tree.itemDoubleClicked.connect(self._on_tree_double_clicked)
        lv.addWidget(self.tree)

        # 搜索设备
        mid = QHBoxLayout()
        self.btn_scan = QPushButton("搜索设备")
        self.btn_scan.clicked.connect(self.start_scan)
        mid.addWidget(self.btn_scan)
        lv.addLayout(mid)

        # 端口
        pl = QHBoxLayout()
        pl.addWidget(QLabel("端口:"))
        self.port_edit = QLineEdit(str(P.DEFAULT_PORT))
        pl.addWidget(self.port_edit)
        lv.addLayout(pl)

        # 设备信息卡片 (点击左侧设备后从网络拉取并展示)
        lv.addSpacing(6)
        lv.addWidget(self._build_device_card(), 0)

        return panel

    # ---- 左侧设备信息卡片 ----------------------------------------------
    def _build_device_card(self) -> QWidget:
        """左侧底部设备信息卡片: 展示设备名/IP/通道数/版本等。"""
        card = QFrame()
        card.setObjectName("devCard")
        card.setStyleSheet(f"""
            QFrame#devCard {{
                background-color: {THEME['bg_panel']};
                border: 1px solid {THEME['border']};
                border-radius: 6px;
            }}
        """)
        v = QVBoxLayout(card)
        v.setContentsMargins(8, 6, 8, 8)
        v.setSpacing(3)

        title = QLabel("设备信息")
        title.setStyleSheet(
            f"font-size: 12px; font-weight: bold; "
            f"color: {THEME['text_secondary']};")
        v.addWidget(title)

        self.dev_name = QLabel("未选择设备")
        self.dev_name.setStyleSheet(
            f"font-size: 13px; font-weight: bold; "
            f"color: {THEME['text_primary']};")
        self.dev_name.setWordWrap(True)
        v.addWidget(self.dev_name)

        self.dev_grid = QGridLayout()
        self.dev_grid.setSpacing(2)
        self.dev_grid.setColumnStretch(1, 1)
        v.addLayout(self.dev_grid)

        self._dev_fields: dict = {}
        self._add_dev_field("IP 地址", "ip")
        self._add_dev_field("设备ID", "devid")
        self._add_dev_field("设备类型", "dtype")
        self._add_dev_field("视频通道", "vchn")
        self._add_dev_field("软件版本", "sw")
        self._add_dev_field("硬件版本", "hw")

        v.addStretch(1)
        return card

    def _add_dev_field(self, key: str, attr: str) -> None:
        row = self.dev_grid.rowCount()
        k = QLabel(key)
        k.setStyleSheet(
            f"color: {THEME['text_muted']}; font-size: 11px;")
        val = QLabel("-")
        val.setStyleSheet(
            f"color: {THEME['text_primary']}; font-size: 11px;")
        val.setWordWrap(True)
        self.dev_grid.addWidget(k, row, 0)
        self.dev_grid.addWidget(val, row, 1)
        self._dev_fields[attr] = val

    def _show_device_basic(self, dev: Device) -> None:
        """点击设备后立即展示基本信息, 其余字段显示'加载中...'。"""
        name = dev.devid or dev.mac or dev.ip
        self.dev_name.setText(f"{name}\n{dev.ip}:{dev.port}")
        self._dev_fields["ip"].setText(f"{dev.ip}:{dev.port}")
        self._dev_fields["devid"].setText(str(dev.devid or "-"))
        for k in ("dtype", "vchn", "sw", "hw"):
            self._dev_fields[k].setText("加载中...")

    def _fill_device_card(self, dev: Device, info: dict, st: dict) -> None:
        """网络信息返回后填充完整设备信息卡片。"""
        if dev is not self.current:
            return
        info = info or {}
        name = info.get("DevType") or dev.devid or dev.mac or dev.ip
        self.dev_name.setText(f"{name}\n{dev.ip}:{dev.port}")
        self._dev_fields["ip"].setText(f"{dev.ip}:{dev.port}")
        self._dev_fields["devid"].setText(str(info.get("devid") or dev.devid or "-"))
        self._dev_fields["dtype"].setText(str(info.get("DevType", "-")))
        self._dev_fields["vchn"].setText(str(info.get("VChnCount", "-")))
        self._dev_fields["sw"].setText(str(info.get("swversion", "-")))
        self._dev_fields["hw"].setText(str(info.get("hwversion", "-")))

    # ---- 右侧面板: 视频网格 + 底部信息 ----------------------------------
    def _build_right_panel(self) -> QWidget:
        right = QWidget()
        right.setStyleSheet(f"""
            QWidget#rightPanel {{
                background-color: {THEME['bg_dark']};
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
                padding: 4px 14px;
                margin-right: 2px;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
            }}
            QTabBar::tab:selected {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
            QTabBar::tab:hover:!selected {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
            }}
            QTableWidget {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                gridline-color: {THEME['border']};
                alternate-background-color: {THEME['bg_card']};
            }}
            QTableWidget::item:selected {{
                background-color: {THEME['accent']};
            }}
            QHeaderView::section {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                padding: 4px 8px;
                border: none;
                border-bottom: 1px solid {THEME['border']};
                border-right: 1px solid {THEME['border']};
            }}
            QListWidget {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
            }}
            QListWidget::item:selected {{
                background-color: {THEME['accent']};
                color: #fff;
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
            QDateEdit {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 3px 6px;
            }}
            QPushButton {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
            QGroupBox {{
                color: {THEME['text_secondary']};
                font-weight: bold;
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                margin-top: 8px;
                padding-top: 20px;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 4px;
            }}
            QLabel {{ color: {THEME['text_secondary']}; }}
        """)
        right.setObjectName("rightPanel")
        rv = QVBoxLayout(right)
        rv.setContentsMargins(4, 4, 4, 4)
        rv.setSpacing(4)

        # ====== 视频矩阵区域 ======
        vid_group = QGroupBox("实时预览")
        vg = QVBoxLayout(vid_group)
        vg.setContentsMargins(6, 12, 6, 6)

        self.video_grid = VideoGrid()
        self.video_grid.cell_clicked.connect(self._on_grid_cell_clicked)
        vg.addWidget(self.video_grid)

        # 矩阵下方控制行
        ctrl = QHBoxLayout()
        ctrl.addWidget(QLabel("通道:"))
        self.chn_spin = QSpinBox()
        self.chn_spin.setRange(1, 16)
        self.chn_spin.setValue(1)
        ctrl.addWidget(self.chn_spin)

        self.btn_start_live = QPushButton("▶ 开始预览")
        self.btn_start_live.clicked.connect(self.start_live_on_selected)
        self.btn_stop_all = QPushButton("■ 停止全部")
        self.btn_stop_all.clicked.connect(self.stop_all_preview)
        self.btn_stop_live = QPushButton("停止选中")
        self.btn_stop_live.clicked.connect(self.stop_selected_preview)

        for b in (self.btn_start_live, self.btn_stop_all, self.btn_stop_live):
            ctrl.addWidget(b)

        ctrl.addStretch(1)
        vg.addLayout(ctrl)
        rv.addWidget(vid_group, 3)  # 占比 3

        # ====== 底部: 录像回放 + 设备信息 Tab ======
        tabs = QTabWidget()

        # --- 录像回放 tab ---
        rec_tab = QWidget()
        rec_layout = QVBoxLayout(rec_tab)

        ph = QHBoxLayout()
        ph.addWidget(QLabel("开始:"))
        self.date_start = QDateEdit(datetime.date.today())
        self.date_start.setCalendarPopup(True)
        ph.addWidget(self.date_start)
        ph.addWidget(QLabel("结束:"))
        self.date_end = QDateEdit(datetime.date.today())
        self.date_end.setCalendarPopup(True)
        ph.addWidget(self.date_end)
        ph.addWidget(QLabel("通道:"))
        self.pb_chn = QSpinBox()
        self.pb_chn.setRange(0, 16)        # 0 = 所有通道
        self.pb_chn.setValue(0)
        self.pb_chn.setSpecialValueText("所有")
        ph.addWidget(self.pb_chn)
        self.btn_query = QPushButton("查询录像")
        self.btn_query.clicked.connect(self.query_recordings)
        ph.addWidget(self.btn_query)
        rec_layout.addLayout(ph)

        self.file_list = QListWidget()
        self.file_list.itemDoubleClicked.connect(self.play_selected)
        rec_layout.addWidget(self.file_list)

        pctrl = QHBoxLayout()
        self.btn_play = QPushButton("▶ 播放选中")
        self.btn_play.clicked.connect(self.play_selected)
        self.btn_download = QPushButton("⬇ 下载选中")
        self.btn_download.clicked.connect(self.download_selected)
        self.btn_pb_stop = QPushButton("停止")
        self.btn_pb_stop.clicked.connect(self.stop_active)
        self.pb_progress = QProgressBar()
        self.pb_progress.setRange(0, 100)
        self.pb_progress.setValue(0)
        pctrl.addWidget(self.btn_play)
        pctrl.addWidget(self.btn_download)
        pctrl.addWidget(self.btn_pb_stop)
        pctrl.addWidget(self.pb_progress)
        rec_layout.addLayout(pctrl)

        tabs.addTab(rec_tab, "录像回放")

        # --- 设备信息 tab ---
        info_tab = QWidget()
        il = QVBoxLayout(info_tab)

        self.info_table = QTableWidget()
        self.info_table.setColumnCount(2)
        self.info_table.setHorizontalHeaderLabels(["属性", "值"])
        self.info_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeToContents)
        self.info_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.Stretch)
        self.info_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.info_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.info_table.verticalHeader().setVisible(False)
        il.addWidget(self.info_table)

        tabs.addTab(info_tab, "设备信息")

        # --- 本地录像 tab (下载后/双击即可播放) ---
        local_tab = QWidget()
        ll = QVBoxLayout(local_tab)
        ll.addWidget(QLabel("已下载/添加的本地录像 (双击播放):"))
        self.local_list = QListWidget()
        self.local_list.itemDoubleClicked.connect(self.play_local_selected)
        ll.addWidget(self.local_list)
        ll_btns = QHBoxLayout()
        self.btn_local_play = QPushButton("▶ 播放选中")
        self.btn_local_play.clicked.connect(self.play_local_selected)
        self.btn_local_add = QPushButton("＋ 添加文件")
        self.btn_local_add.clicked.connect(self.add_local_file)
        self.btn_local_del = QPushButton("移除")
        self.btn_local_del.clicked.connect(self.remove_local_selected)
        ll_btns.addWidget(self.btn_local_play)
        ll_btns.addWidget(self.btn_local_add)
        ll_btns.addWidget(self.btn_local_del)
        ll_btns.addStretch(1)
        ll.addLayout(ll_btns)
        tabs.addTab(local_tab, "本地录像")

        rv.addWidget(tabs, 1)  # 占比 1

        return right

    # ---- 状态栏 --------------------------------------------------------
    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        sb.setStyleSheet(f"""
            QStatusBar {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_secondary']};
                font-size: 12px;
                border-top: 1px solid {THEME['border']};
            }}
            QStatusBar::item {{ border: none; }}
        """)
        sb.setFixedHeight(26)
        from ..platform_util import is_elevated
        state = QLabel("●  就绪    |    " + ("管理员权限" if is_elevated() else "普通权限"))
        state.setStyleSheet("color:#3fb950;padding-right:14px")
        sb.addPermanentWidget(state)
        sb.showMessage("就绪")

    # ------------------------------------------------------------------
    def _wire_signals(self) -> None:
        self._device_found.connect(self._add_device)
        self._scan_done.connect(self._finish_scan)
        self._files_loaded.connect(self._fill_files)
        self._download_progress.connect(self.pb_progress.setValue)
        online = self.playback_panel.query
        online.scan.connect(lambda: self.start_scan(keep_existing=True))
        online.add_device.connect(self.manual_add)
        self._dev_card_ready.connect(self._fill_device_card)
        self._info_table_ready.connect(self._fill_info_table)
        self._local_file_ready.connect(self._add_local_file)
        self._status.connect(self.statusBar().showMessage)
        # 视频格右键菜单
        self.video_grid.cell_context_menu.connect(self._on_cell_context_menu)
        # 分格数变化 (含按通道数自动分格) -> 同步工具栏按钮选中态
        self.video_grid.layout_changed.connect(self._sync_layout_buttons)
        # 视频格双击 -> 单通道全屏
        self.video_grid.cell_double_clicked.connect(self._on_cell_double_clicked)
        # 视频格底部按钮 -> 播放/停止切换
        self.video_grid.cell_play_stop_requested.connect(
            self._on_cell_play_stop)
        # 视频格底部按钮 -> 音频开关
        self.video_grid.cell_audio_toggle_requested.connect(
            self._on_cell_audio_toggle)
        # 设备树右键菜单
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(
            self._on_tree_context_menu)

    # ================================================================
    #  设备发现
    # ================================================================
    def _port(self) -> int:
        try:
            return int(self.port_edit.text())
        except ValueError:
            return P.DEFAULT_PORT

    def start_scan(self, *, keep_existing=False) -> None:
        if not self.btn_scan.isEnabled():
            return
        port = self._port()
        if not keep_existing:
            self.tree.clear()
            self.devices.clear()
        panel = self.playback_panel.query
        panel.btn_scan.setText("正在搜索…")
        panel.controls.setEnabled(False)
        self._status.emit("正在搜索设备...")
        self.btn_scan.setEnabled(False)

        def run():
            try:
                found = discovery.discover(
                    port, on_found=lambda ip, devid:
                    self._report_device(ip, devid or "", port))
            except Exception as e:
                self._status.emit(f"扫描出错: {e}")
                self._scan_done.emit(-1)
                return
            self._scan_done.emit(len(found))

        threading.Thread(target=run, daemon=True).start()

    def _finish_scan(self, count: int) -> None:
        self._sync_devices_to_playback()
        panel = self.playback_panel.query
        panel.btn_scan.setText("搜索设备")
        panel.controls.setEnabled(True)
        self.btn_scan.setEnabled(True)
        if count >= 0:
            self._status.emit(f"扫描完成 | 发现 {count} 台设备")

    def manual_add(self) -> None:
        text, ok = QInputDialog.getText(self, "手动添加设备",
                                        "输入设备 IP (可带 :端口):")
        if not ok or not text.strip():
            return
        ip = text.strip()
        port = self._port()
        if ":" in ip:
            ip, p = ip.split(":", 1)
            try:
                port = int(p)
            except ValueError:
                pass
        self._status.emit(f"连接 {ip}:{port} ...")
        threading.Thread(target=lambda: self._do_manual_add(ip, port),
                         daemon=True).start()

    def _do_manual_add(self, ip: str, port: int) -> None:
        rec = discovery.add_manual(ip, port)
        if rec:
            self._report_device(ip, rec.get("devid") or "", port)
            self._status.emit(f"已添加 {ip}:{port}")
        else:
            self._status.emit(f"无法连接 {ip}:{port}")

    def _report_device(self, ip, devid, port):
        # Called on the discovery worker. A slow device must not block Qt.
        dev = Device(ip=ip, port=port, devid=devid or None)
        try:
            fetch_product_status(dev)
        except Exception:
            pass
        self._device_found.emit(ip, devid, port, dev.info)

    def _add_device(self, ip: str, devid: str, port: int, info=None) -> None:
        self._add_device_and_get(ip, devid, port, info)
        if self.btn_scan.isEnabled():
            self._sync_devices_to_playback()

    def _add_device_and_get(self, ip: str, devid: str, port: int, info=None) -> Optional[Device]:
        """添加设备到树, 返回 Device 实例; 已存在则返回已有。"""
        if any(d.ip == ip and d.port == port for d in self.devices):
            for d in self.devices:
                if d.ip == ip and d.port == port:
                    return d
        dev = Device(ip=ip, port=port, devid=devid or None)
        self.devices.append(dev)

        # 创建树节点
        item = QTreeWidgetItem()
        item.setText(0, f"📹 {dev.label}")
        item.setData(0, Qt.UserRole, ("device", len(self.devices) - 1))

        # 默认加 16 个通道子节点
        vchns = 16
        try:
            if info is None:
                fetch_product_status(dev)
            else:
                dev.info = info
            vc_str = dev.info.get("VChnCount", "")
            if vc_str:
                vchns = int(vc_str)
        except Exception:
            pass

        for ch in range(1, vchns + 1):
            child = QTreeWidgetItem()
            child.setText(0, f"  CH{ch:02d}")
            child.setData(0, Qt.UserRole, ("channel", len(self.devices) - 1, ch))
            item.addChild(child)

        self.tree.addTopLevelItem(item)
        # 扫描/添加后默认折叠, 不自动展开通道列表 (用户点击设备前的 ▶ 自行展开)
        item.setExpanded(False)
        return dev

    def _on_tree_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        """单击树节点: 选中设备或准备播放某通道。"""
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        kind = data[0]
        if kind == "device":
            idx = data[1]
            if 0 <= idx < len(self.devices):
                self.current = self.devices[idx]
                self._load_device_info()
        elif kind == "channel":
            dev_idx = data[1]
            chn = data[2]
            if 0 <= dev_idx < len(self.devices):
                self.current = self.devices[dev_idx]
                # 双击才播放; 单击只选中

    def _on_tree_double_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        """双击树节点 → 顺延到下一个空闲格子开始播放, 满了则循环。"""
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        kind = data[0]
        if kind == "channel":
            dev_idx = data[1]
            chn = data[2]
            if 0 <= dev_idx < len(self.devices):
                dev = self.devices[dev_idx]
                # 找下一个空闲格子; 全部在播放则轮换覆盖
                cell_idx = self.video_grid.find_next_available_cell(
                    self.video_grid.selected_index)
                stream_type = 0 if self.stream_combo.currentIndex() == 0 else 1
                ok = self.video_grid.start_preview_on(
                    cell_idx, dev, chn, stream_type, self.ffmpeg)
                if ok:
                    self._status.emit(
                        f"正在预览 {dev.ip} CH{chn:02d} "
                        f"(格子 #{cell_idx + 1})")
                else:
                    self._status.emit(f"预览启动失败: {dev.ip} CH{chn:02d}")

    # ================================================================
    #  视频矩阵交互
    # ================================================================
    def _on_layout_btn(self, n: int) -> None:
        """工具栏分格按钮点击 (手工指定, 之后不再被自动分格覆盖)。"""
        for i, btn in enumerate(self._layout_group):
            btn.setChecked(LAYOUT_OPTIONS[i] == n)
        self.video_grid.set_layout(n, manual=True)
        self._status.emit(f"切换为 {n} 分格模式")

    def _on_grid_cell_clicked(self, cell: VideoCell, index: int) -> None:
        """用户点击某个视频格子。"""
        self._active_cell_idx = index
        # 如果该格还没播放过且已选设备, 可以快捷提示
        if not cell.is_playing and self.current:
            chn = self.chn_spin.value()
            self._status.emit(
                f"选中格子 #{index + 1} | 点击「开始预览」播放 "
                f"{self.current.ip} CH{chn:02d}")

    def start_live_on_selected(self) -> None:
        """在当前选中的格子里开始预览当前设备的指定通道。"""
        if not self.current:
            QMessageBox.information(self, "提示", "请先从左侧设备树选择一个设备")
            return
        cell_idx = self.video_grid.selected_index
        if cell_idx < 0:
            cell_idx = 0
        chn = self.chn_spin.value()
        stream_type = 0 if self.stream_combo.currentIndex() == 0 else 1
        ok = self.video_grid.start_preview_on(
            cell_idx, self.current, chn, stream_type, self.ffmpeg)
        if ok:
            self.toolbar_info.setText(
                f"{self.current.ip} | CH{chn:02d} | 格子#{cell_idx+1}")
            self._status.emit(
                f"开始预览 {self.current.ip} CH{chn:02d} "
                f"(格子 #{cell_idx + 1})")
        else:
            self._status.emit(f"预览失败 (格子 #{cell_idx + 1})")

    def stop_all_preview(self) -> None:
        self.video_grid.stop_all()
        # 全部停止后回到单画面, 并恢复自动分格
        self.video_grid.set_layout(1)
        self._sync_layout_buttons(1)
        self._status.emit("已停止全部预览")

    def stop_selected_preview(self) -> None:
        cell = self.video_grid.selected_cell
        if cell:
            cell.stop_preview()
            n = self.video_grid.auto_layout_for_playing()
            self._sync_layout_buttons(n)
            self._status.emit(f"已停止格子 #{cell.index + 1}")

    def _sync_layout_buttons(self, n: int) -> None:
        """让工具栏分格按钮与当前分格数保持一致。"""
        for i, btn in enumerate(getattr(self, "_layout_group", [])):
            btn.setChecked(LAYOUT_OPTIONS[i] == n)

    def stop_active(self) -> None:
        """停止当前活动流 (兼容旧接口)。"""
        self.stop_selected_preview()

    # ================================================================
    #  参数配置 / 应用
    # ================================================================
    def _apply_settings_to_ui(self) -> None:
        """把已加载/修改后的配置应用到界面与运行参数。"""
        self.port_edit.setText(str(self.settings.device_port))
        self.stream_combo.setCurrentIndex(self.settings.default_stream)
        eff = self.settings.effective_ffmpeg(find_ffmpeg())
        if eff and os.path.isfile(eff):
            self.ffmpeg = eff
        self._snap_dir = self.settings.snapshot_dir or os.path.join(
            os.getcwd(), "snapshots")
        os.makedirs(self._snap_dir, exist_ok=True)
        if self.settings.startup_layout in LAYOUT_OPTIONS:
            # 启动时的分格只作为初始布局, 不锁定手动分格,
            # 这样之后开始预览仍能按通道数自动调整
            n = self.settings.startup_layout
            self.video_grid.set_layout(n)
            self._sync_layout_buttons(n)

    def open_settings(self) -> None:
        """打开参数配置对话框。"""
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._apply_settings_to_ui()
            self._status.emit("参数已保存并应用")

    # ================================================================
    #  视频格右键菜单
    # ================================================================
    def _on_cell_context_menu(self, cell: VideoCell, global_pos) -> None:
        """视频格右键菜单: 停止 / 切换码流 / 抓拍 / 全屏 / 打开Web / 配置。"""
        menu = QMenu(self)
        dev = cell.device
        playing = cell.is_playing
        has_dev = dev is not None

        if playing:
            a_stop = menu.addAction("⏹ 停止预览")
            a_stop.triggered.connect(lambda: cell.stop_preview())
            cur = "主码流" if cell.stream_type == 0 else "子码流"
            nxt = "子码流" if cell.stream_type == 0 else "主码流"
            a_sw = menu.addAction(f"🔁 切换为{nxt}  (当前: {cur})")
            a_sw.triggered.connect(lambda: self._switch_cell_stream(cell))
            menu.addSeparator()

        a_play = menu.addAction("▶ 开始预览")
        a_play.triggered.connect(lambda: self._start_cell_from_menu(cell))
        a_play.setEnabled(not playing)

        a_snap = menu.addAction("📸 抓拍")
        a_snap.triggered.connect(lambda: self.snapshot(cell))
        a_snap.setEnabled(playing and has_dev)

        a_fs = menu.addAction("⛶ 单通道全屏")
        a_fs.triggered.connect(lambda: self.enter_fullscreen(cell))
        a_fs.setEnabled(playing)

        a_web = menu.addAction("🌐 打开设备Web")
        a_web.triggered.connect(lambda: self.open_device_web(dev))
        a_web.setEnabled(has_dev)

        menu.addSeparator()
        a_cfg = menu.addAction("⚙ 参数配置")
        a_cfg.triggered.connect(self.open_settings)

        menu.exec(global_pos)

    def _switch_cell_stream(self, cell: VideoCell) -> None:
        """在正在播放的格子上切换主/子码流 (重新拉流)。"""
        dev = cell.device
        if not dev or not cell.is_playing:
            return
        new_stream = 1 - cell.stream_type
        ok = self.video_grid.start_preview_on(
            cell.index, dev, cell.channel, new_stream, self.ffmpeg)
        if ok:
            self._status.emit(
                f"已切换 {dev.ip} CH{cell.channel:02d} -> "
                f"{'主' if new_stream == 0 else '子'}码流")
        else:
            self._status.emit("码流切换失败")

    def _start_cell_from_menu(self, cell: VideoCell) -> None:
        """从右键菜单开始预览 (优先本格已有设备, 否则用当前设备)。"""
        dev = cell.device or self.current
        if not dev:
            QMessageBox.information(self, "提示", "请先在左侧设备树选择设备")
            return
        chn = cell.channel if cell.device else self.chn_spin.value()
        stream_type = self.stream_combo.currentIndex()
        ok = self.video_grid.start_preview_on(
            cell.index, dev, chn, stream_type, self.ffmpeg)
        if ok:
            self._status.emit(
                f"开始预览 {dev.ip} CH{chn:02d} (格子 #{cell.index + 1})")
        else:
            self._status.emit("预览启动失败")

    def toggle_fullscreen(self) -> None:
        """单通道全屏: 全屏显示当前选中格子的画面 (再次触发退出)。"""
        if self._fs is not None:
            self.exit_fullscreen()
            return
        cell = self.video_grid.selected_cell
        self.enter_fullscreen(cell)

    def _on_cell_double_clicked(self, cell: VideoCell) -> None:
        """双击视频格 → 进入单通道全屏。"""
        self.enter_fullscreen(cell)

    def _on_cell_play_stop(self, cell: VideoCell) -> None:
        """底部栏 ▶/⏹ 按钮 → 切换播放/停止。

        - 播放中 → 停止
        - 未播放  → 用该格子记忆的设备/通道重新启动预览,
                    若无记忆则用当前设备树选中项 + 默认通道
        """
        if cell.is_playing:
            # 正在播放 → 停止, 并按剩余在播路数收缩分格
            cell.stop_preview()
            n = self.video_grid.auto_layout_for_playing()
            self._sync_layout_buttons(n)
            self._status.emit(f"已停止: {cell.channel_info}")
        else:
            # 未播放 → 尝试恢复预览
            dev = cell.device or self.current
            if dev is None:
                self._status.emit("请先选择设备并指定通道")
                return
            chn = cell.channel if cell.device else self.chn_spin.value()
            stype = cell.stream_type if cell.device else self.stream_combo.currentIndex()
            if self.video_grid.start_preview_on(cell.index, dev, chn, stype, self.ffmpeg):
                self._status.emit(f"正在连接 {dev.ip} CH{chn:02d}")
            else:
                self._status.emit("预览启动失败")

    def _on_cell_audio_toggle(self, cell: VideoCell, on: bool) -> None:
        state = "开启" if on else "关闭"
        if cell.is_playing and cell.device:
            self._status.emit(f"音频{state} | CH{cell.channel:02d}")
        else:
            self._status.emit(f"音频{state} (下次预览时生效)")

    def enter_fullscreen(self, cell: Optional[VideoCell]) -> None:
        """把指定格子的单通道画面放到全屏窗口播放。"""
        if cell is None:
            cell = self.video_grid.selected_cell
        if cell is None or not cell.is_playing:
            self._status.emit("请先在该格子开始预览/回放")
            return
        if self._fs is not None:
            return  # 已在全屏
        self._fs_cell = cell
        self._fs = FullscreenPlayer()
        self._fs.exit_requested.connect(self.exit_fullscreen)
        # 把解码帧重定向到全屏窗口的 VideoWidget
        cell.bridge.set_target(self._fs.video)
        self._fs.showFullScreen()
        self._status.emit("单通道全屏 (ESC 或双击退出)")

    def exit_fullscreen(self) -> None:
        """退出全屏, 帧渲染目标切回原位置 (格子或回放面板)。"""
        if self._fs is None:
            return
        # 判断是格子全屏还是回放面板全屏
        if self._fs_cell is not None:
            self._fs_cell.bridge.set_target(self._fs_cell.video)
        try:
            self._fs.close()
        except Exception:
            pass
        self._fs = None
        self._fs_cell = None
        self._status.emit("退出全屏")

    # ================================================================
    #  设备 Web 管理页面 (对应 IP 的 Web 端口)
    # ================================================================
    def open_device_web(self, device: Optional[Device]) -> None:
        """用默认浏览器打开设备的 Web 管理页面 (http://ip:web_port/path)。"""
        if not device:
            QMessageBox.information(self, "提示", "请先选择设备")
            return
        port = self.settings.web_port
        path = self.settings.web_path or "/login.html"
        if not path.startswith("/"):
            path = "/" + path
        url = QUrl(f"http://{device.ip}:{port}{path}")
        QDesktopServices.openUrl(url)
        self._status.emit(f"正在打开设备Web: {url.toString()}")

    def open_current_web(self) -> None:
        """打开当前选中设备的 Web 页面。"""
        if not self.current:
            QMessageBox.information(self, "提示", "请先在左侧设备树选择设备")
            return
        self.open_device_web(self.current)

    # ================================================================
    #  设备树右键菜单
    # ================================================================
    def _on_tree_context_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        if not item:
            return
        data = item.data(0, Qt.UserRole)
        if not data:
            return
        kind = data[0]
        menu = QMenu(self)
        if kind == "device":
            idx = data[1]
            if not (0 <= idx < len(self.devices)):
                return
            dev = self.devices[idx]
            self.current = dev
            a_web = menu.addAction("🌐 打开设备Web")
            a_web.triggered.connect(lambda: self.open_device_web(dev))
            a_refresh = menu.addAction("🔄 刷新设备信息")
            a_refresh.triggered.connect(lambda: self._load_device_info())
            menu.addSeparator()
            a_cfg = menu.addAction("⚙ 参数配置")
            a_cfg.triggered.connect(self.open_settings)
        elif kind == "channel":
            dev_idx, chn = data[1], data[2]
            if not (0 <= dev_idx < len(self.devices)):
                return
            dev = self.devices[dev_idx]
            self.current = dev
            a_play = menu.addAction(f"▶ 预览 CH{chn:02d}")
            a_play.triggered.connect(
                lambda: self._start_channel_on_selected(dev, chn))
            a_web = menu.addAction("🌐 打开设备Web")
            a_web.triggered.connect(lambda: self.open_device_web(dev))
        else:
            return
        menu.exec(self.tree.mapToGlobal(pos))

    def _start_channel_on_selected(self, dev: Device, chn: int) -> None:
        """在顺延的空闲格子上开始指定通道预览, 满了循环。"""
        cell_idx = self.video_grid.find_next_available_cell(
            self.video_grid.selected_index)
        stream_type = self.stream_combo.currentIndex()
        ok = self.video_grid.start_preview_on(
            cell_idx, dev, chn, stream_type, self.ffmpeg)
        if ok:
            self._status.emit(
                f"开始预览 {dev.ip} CH{chn:02d} (格子 #{cell_idx + 1})")
        else:
            self._status.emit(f"预览启动失败: {dev.ip} CH{chn:02d}")

    # ================================================================
    #  设备信息加载
    # ================================================================
    def _load_device_info(self) -> None:
        if not self.current:
            return
        dev = self.current
        self._show_device_basic(dev)
        threading.Thread(target=self._do_load_info, args=(dev,), daemon=True).start()

    def _do_load_info(self, dev: Device) -> None:
        """后台拉取设备信息; 无论成功失败都更新卡片 UI。"""
        err_msg = None
        try:
            fetch_product_status(dev)
            fetch_device_status(dev)
        except Exception as e:
            err_msg = str(e)
            self._status.emit(f"获取设备信息出错: {e}")

        info = getattr(dev, "info", None) or {}
        st = getattr(dev, "status", None) or {}

        # 无论成功/失败都刷新卡片, 失败时字段显示 "-"
        self._dev_card_ready.emit(dev, info, st)

        # 表格信息仅在成功时填充
        if not err_msg:
            rows = [
                ("设备ID", info.get("devid", "-")),
                ("IP 地址", f"{dev.ip}:{dev.port}"),
                ("MAC 地址", info.get("Mac", "-")),
                ("软件版本", info.get("swversion", "-")),
                ("硬件版本", info.get("hwversion", "-")),
                ("视频通道数", info.get("VChnCount", "-")),
                ("音频通道数", info.get("AChnCount", "-")),
                ("录像状态", "录制中" if st.get("record") == 1 else "未录制"),
                ("电压(V)", f"{info['voltage'] / 100:.2f}" if isinstance(info.get("voltage"), int) else "-"),
                ("温度(℃)", info.get("temperature", "-")),
            ]
            self._info_table_ready.emit(dev, rows)

    def _fill_info_table(self, dev: Device, rows: list) -> None:
        if dev is not self.current:
            return
        t = self.info_table
        t.setRowCount(len(rows))
        for r, (key, value) in enumerate(rows):
            t.setItem(r, 0, QTableWidgetItem(key))
            t.setItem(r, 1, QTableWidgetItem(str(value)))

    # ================================================================
    #  抓拍 / 关键帧
    # ================================================================
    def snapshot(self, cell=None) -> None:
        cell = cell or self.video_grid.selected_cell
        if not cell or not cell.is_playing or not cell.device:
            QMessageBox.information(self, "提示",
                                    "请在预览中的格子上操作, 或先开始预览")
            return
        self._status.emit(f"正在抓拍 {cell.device.ip} CH{cell.channel:02d}...")
        threading.Thread(target=self._capture, daemon=True,
                         args=(cell.device, cell.channel, self._snap_dir)).start()

    def _capture(self, dev: Device, chn: int, directory: str) -> None:
        # 请求和下载绑定点击时的设备。完整写入后才替换目标, 保留已有抓拍。
        tmp = None
        try:
            xml = dev.client().send_command(P.build_capture(chn, store=1, upload=0))
            path = P.parse_capture_path(xml)
            if not path:
                self._status.emit("抓拍已下发, 但未返回文件路径")
                return
            dest = os.path.join(directory, os.path.basename(path) or "snap.jpg")
            cli = dev.client(read_timeout=30.0)
            with cli.open_stream(P.build_file_download(path, store=1)) as sock:
                with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
                    tmp = f.name
                    while chunk := sock.recv(65536):
                        f.write(chunk)
                    if not f.tell():
                        raise IOError("设备返回了空文件")
            os.replace(tmp, dest)
            tmp = None
            self._status.emit(f"抓拍图片已保存: {dest}")
        except Exception as e:
            self._status.emit(f"抓拍失败: {e}")
        finally:
            if tmp:
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    def request_key(self) -> None:
        if self.current:
            threading.Thread(target=self._request_key, daemon=True,
                             args=(self.current, self.chn_spin.value())).start()

    def _request_key(self, dev: Device, chn: int) -> None:
        try:
            with dev.client().open_stream(P.build_request_key(chn)):
                self._status.emit(f"已发送请求关键帧 CH{chn:02d}")
        except Exception as e:
            self._status.emit(f"发送失败: {e}")

    # ================================================================
    #  录像回放
    # ================================================================
    def query_recordings(self) -> None:
        if not self.current:
            QMessageBox.information(self, "提示", "请先选择设备")
            return
        chn = self.pb_chn.value()
        start_d = self.date_start.date().toPython()
        end_d = self.date_end.date().toPython()
        _CST8 = datetime.timezone(datetime.timedelta(hours=8))
        start_ts = int(datetime.datetime(start_d.year, start_d.month,
                                          start_d.day, 0, 0, 0)
                        .replace(tzinfo=_CST8).timestamp())
        end_ts = int(datetime.datetime(end_d.year, end_d.month,
                                        end_d.day, 23, 59, 59)
                     .replace(tzinfo=_CST8).timestamp())
        self._status.emit("查询录像中...")
        self.btn_query.setEnabled(False)
        threading.Thread(target=self._do_query,
                         args=(self.current, chn, start_ts, end_ts), daemon=True).start()

    def _do_query(self, dev: Device, chn: int, start: int, end: int) -> None:
        try:
            if chn == 0:
                max_chn = int((dev.info or {}).get("VChnCount") or 16)
                files = query_files_all(dev, file_type=0,
                                        alarm=0, start=start, end=end,
                                        max_chn=max_chn)
            else:
                files = query_files(dev, chn=chn, file_type=0,
                                    alarm=0, start=start, end=end)
        except Exception as e:
            self._status.emit(f"查询失败: {e}")
            self._files_loaded.emit(dev, [])
            return
        self._files_loaded.emit(dev, files)
        self._status.emit(f"查询完成 | 共 {len(files)} 个文件")

    def _fill_files(self, dev: Device, files: list) -> None:
        self.btn_query.setEnabled(True)
        if dev is not self.current:
            return
        self.file_list.clear()
        for f in files:
            name = f.get("name", "")
            size = f.get("size", 0)
            date = f.get("date", 0)
            tstr = (datetime.datetime.utcfromtimestamp(date).strftime("%Y-%m-%d %H:%M:%S")
                    if date else "")
            label = f"{tstr}  {name.split('/')[-1]}  ({size // 1024} KB)"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, f)
            self.file_list.addItem(item)

    def _selected_file(self) -> Optional[dict]:
        item = self.file_list.currentItem()
        if not item:
            return None
        return item.data(Qt.UserRole)

    def play_selected(self) -> None:
        f = self._selected_file()
        if not f:
            QMessageBox.information(self, "提示", "请先选择一个录像文件")
            return
        if not self.current:
            return
        path = f.get("name", "")

        # 在选中的格子中播放回放
        cell_idx = self.video_grid.selected_index
        if cell_idx < 0:
            cell_idx = 0
        cell = self.video_grid.get_cell(cell_idx)
        if not cell:
            return
        cell.start_recording(self.current, path, self.ffmpeg,
                             lambda p: self._status.emit(f"录像文件: {p}"))
        self.video_grid.select_cell(cell_idx)
        self._status.emit(f"开始回放: {path} (格子 #{cell_idx + 1})")

    def download_selected(self) -> None:
        f = self._selected_file()
        if not f:
            QMessageBox.information(self, "提示", "请先选择一个录像文件")
            return
        if not self.current:
            return
        path = f.get("name", "")
        init = os.path.basename(path) or "rec.mp4"
        init_dir = self.settings.record_dir or ""
        dest, _ = QFileDialog.getSaveFileName(
            self, "保存录像",
            os.path.join(init_dir, init) if init_dir else init,
            "MP4 文件 (*.mp4)")
        if not dest:
            return
        self.pb_progress.setValue(0)
        self._status.emit(f"下载中: {path}")
        threading.Thread(target=self._do_download, daemon=True,
                         args=(self.current, path, dest, self._download_progress)).start()

    def _do_download(self, dev: Device, path: str, dest: str, progress) -> None:
        last = 0

        def report(n):
            nonlocal last
            value = min(99, n // 500000) if n > 0 else 0
            if value != last:
                last = value
                progress.emit(value)

        try:
            ok = download_recording(
                dev.ip, dev.port, P.build_stream_download(path, store=1), dest,
                ffmpeg_path=self.ffmpeg, on_progress=report)
            if ok:
                progress.emit(100)
                self._status.emit(f"下载完成: {dest}")
                self._local_file_ready.emit(dest)
            else:
                self._status.emit("下载失败")
        except Exception as e:
            self._status.emit(f"下载出错: {e}")

    # ================================================================
    #  本地录像文件 (下载后 / 添加后, 双击即可播放)
    # ================================================================
    def _load_local_files(self) -> None:
        """从 QSettings 恢复上次的本地录像列表。"""
        qs = QSettings("DvrMangerTool", "DvrMangerTool")
        paths = qs.value("local_files", [])
        if isinstance(paths, str):
            paths = [paths]
        for p in (paths or []):
            if p and os.path.isfile(p):
                self._add_local_file(p)

    def _save_local_files(self) -> None:
        qs = QSettings("DvrMangerTool", "DvrMangerTool")
        qs.setValue("local_files", [x["path"] for x in self.local_files])
        qs.sync()

    def _fill_local_list(self) -> None:
        self.local_list.clear()
        for item in self.local_files:
            li = QListWidgetItem(item["label"])
            li.setData(Qt.UserRole, item["path"])
            self.local_list.addItem(li)

    def _add_local_file(self, path: str) -> None:
        if not path or not os.path.isfile(path):
            return
        if any(x["path"] == path for x in self.local_files):
            return
        try:
            size_kb = os.path.getsize(path) // 1024
        except OSError:
            size_kb = 0
        self.local_files.append({
            "path": path,
            "label": f"{os.path.basename(path)}  ({size_kb} KB)",
        })
        self._fill_local_list()
        self._save_local_files()

    def add_local_file(self) -> None:
        """手动添加本地录像文件。"""
        path, _ = QFileDialog.getOpenFileName(
            self, "选择本地录像",
            self.settings.record_dir or "",
            "视频文件 (*.mp4 *.avi *.mkv *.mov);;所有文件 (*.*)")
        if path:
            self._add_local_file(path)

    def remove_local_selected(self) -> None:
        item = self.local_list.currentItem()
        if not item:
            return
        p = item.data(Qt.UserRole)
        self.local_files = [x for x in self.local_files if x["path"] != p]
        self._fill_local_list()
        self._save_local_files()

    def play_local_selected(self) -> None:
        item = self.local_list.currentItem()
        if not item:
            QMessageBox.information(self, "提示", "请先选择一个本地录像")
            return
        self.play_local_file(item.data(Qt.UserRole))

    def play_local_file(self, path: str) -> None:
        """在选中的格子里播放本地录像文件。"""
        if not path or not os.path.isfile(path):
            self._status.emit(f"文件不存在: {path}")
            return
        cell_idx = self.video_grid.selected_index
        if cell_idx < 0:
            cell_idx = 0
        cell = self.video_grid.get_cell(cell_idx)
        if not cell:
            return
        if self._fs is not None:
            self.exit_fullscreen()
        cell.start_local_file(path, self.ffmpeg)
        self.video_grid.select_cell(cell_idx)
        self._status.emit(
            f"本地回放: {os.path.basename(path)} (格子 #{cell_idx + 1})")

    # ================================================================
    #  录像回放面板 (PlaybackPanel) 回调
    # ================================================================
    def _sync_devices_to_playback(self) -> None:
        """将当前设备列表同步到录像回放搜索栏。"""
        self.playback_panel.query.set_devices(self.devices)
