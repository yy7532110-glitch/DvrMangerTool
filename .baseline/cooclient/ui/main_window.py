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
import socket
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
    QStackedWidget)

from .. import protocol as P
from .. import discovery
from ..device import (
    Device, fetch_product_status, fetch_device_status,
    query_files, query_files_all)
from ..media import MediaStream, download_recording
from ..ffmpeg_locate import find_ffmpeg
from ..config import AppSettings
from .play_view import VideoWidget, FrameBridge, FullscreenPlayer
from .video_cell import VideoCell
from .video_grid import VideoGrid, LAYOUT_OPTIONS
from .settings_dialog import SettingsDialog
from ..local_player import LocalFilePlayer
from .playback_panel import PlaybackPanel
from .disk_panel import DiskPanel



# ========================================================================
# 全局深蓝主题色
# ========================================================================
THEME = {
    "bg_dark":       "#0a1628",      # 主背景深蓝黑
    "bg_panel":      "#0d2137",      # 面板背景
    "bg_card":       "#132f4c",      # 卡片背景
    "border":        "#1a3a5c",      # 边框
    "accent":        "#00a8ff",      # 高亮蓝（选中/激活）
    "accent_hover":  "#00c6ff",      # 悬停
    "text_primary":  "#e0e0e0",      # 主文字
    "text_secondary":"#8ecae6",      # 次要文字
    "text_muted":    "#5a7a94",      # 弱化文字
    "success":       "#00d68f",      # 成功绿
    "warning":       "#ffb800",      # 警告黄
    "danger":        "#ff4757",      # 错误红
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
    """设置全局深蓝暗色主题。"""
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
    _device_found = Signal(str, str, int)
    _scan_done = Signal(int)
    _files_loaded = Signal(list)
    _pb_files_loaded = Signal(list)
    _pb_error = Signal(str)
    _status = Signal(str)
    # 设备信息后台线程 -> 主线程 (threading.Thread 无 Qt 事件循环,
    # 不能用 QTimer.singleShot 回填 UI, 必须用信号跨线程排队)
    _dev_card_ready = Signal(object, object, object)
    _info_table_ready = Signal(list)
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

        # 回放面板当前播放流 (按画面格索引登记, 支持多通道同时在线回放)
        self._pb_stream = None
        self._pb_audio = None
        self._pb_streams: dict = {}
        self._fs_pb_cell = None

        _apply_app_theme(QApplication.instance())
        self._setup_ui()
        self._wire_signals()
        self._apply_settings_to_ui()
        self._load_local_files()
        self._status.emit(
            f"就绪 | ffmpeg: {os.path.basename(self.ffmpeg) if self.ffmpeg else '未找到!'}")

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
        nav = self._build_nav_bar()
        root.addWidget(nav)

        # ====== 内容切换区 (QStackedWidget) ======
        self.stack = QStackedWidget()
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
        self.playback_panel = PlaybackPanel()
        self.stack.addWidget(self.playback_panel)  # index 1

        # ---- Page 2: 本地回放 (DiskPanel) ----
        self.disk_panel = DiskPanel()
        self.disk_panel.status_text.connect(self._status.emit)
        self.stack.addWidget(self.disk_panel)  # index 2

        # ====== 状态栏 ======
        self._build_statusbar()

    # ---- 顶部导航栏 ----------------------------------------------------
    def _build_nav_bar(self) -> QWidget:
        """顶部导航栏: [📹 实时预览] [🌐 在线回放] [💾 本地回放]，风格类似截图。"""
        bar = QWidget()
        bar.setStyleSheet(f"""
            QWidget#navBar {{
                background-color: {THEME['bg_panel']};
                border-bottom: 2px solid {THEME['border']};
            }}
            QPushButton {{
                background-color: transparent;
                color: {THEME['text_secondary']};
                border: 2px solid transparent;
                border-radius: 6px;
                padding: 8px 24px;
                font-size: 14px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                color: {THEME['text_primary']};
                background-color: {THEME['bg_card']};
            }}
            QPushButton:checked {{
                color: #fff;
                background-color: {THEME['accent']};
                border-color: {THEME['accent']};
            }}
            QLabel {{ color: {THEME['text_muted']}; font-size: 13px; }}
        """)
        bar.setObjectName("navBar")
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(12, 6, 12, 6)
        layout.setSpacing(8)

        # 左侧标题
        title = QLabel("DvrMangerTool")
        title.setStyleSheet(
            f"font-size: 16px; font-weight: bold; "
            f"color: {THEME['text_primary']};")
        layout.addWidget(title)

        layout.addStretch(1)

        # 导航按钮组
        self.nav_buttons: list = []
        nav_items = [
            ("📹 实时预览", 0),
            ("🌐 在线回放", 1),
            ("💾 本地回放", 2),
        ]
        for text, idx in nav_items:
            btn = QPushButton(text)
            btn.setCheckable(True)
            if idx == 0:
                btn.setChecked(True)
            btn.clicked.connect(lambda checked, i=idx: self._switch_nav(i))
            layout.addWidget(btn)
            self.nav_buttons.append(btn)

        layout.addStretch(1)

        return bar

    def _switch_nav(self, idx: int, auto_refresh_disk: bool = True) -> None:
        """切换导航页签。

        idx=2 (本地回放) 时默认自动刷新一次磁盘分区, 省去手点『刷新磁盘分区』。
        """
        for i, btn in enumerate(self.nav_buttons):
            btn.setChecked(i == idx)
        self.stack.setCurrentIndex(idx)
        if idx == 1:
            # 切到在线回放时，同步设备列表到搜索栏
            self._sync_devices_to_playback()
        elif idx == 2 and auto_refresh_disk:
            # 进入本地回放: 自动扫描一次分区 (内部有防重复保护);
            # 正在回放时不重扫, 以免打断播放
            if not self.disk_panel.has_active_playback():
                self.disk_panel.refresh_parts()

    def open_disk_tab(self, auto_refresh: bool = True) -> None:
        """切到『本地回放』页; auto_refresh=True 时立即扫描分区。

        提权重启后由 main.py 调用 (命令行参数 --disk-tab), 让用户不必再手点一次。
        """
        self._switch_nav(2, auto_refresh_disk=auto_refresh)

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
        sb.showMessage("就绪")

    # ------------------------------------------------------------------
    def _wire_signals(self) -> None:
        self._device_found.connect(self._add_device)
        self._scan_done.connect(lambda n: self._status.emit(
            f"扫描完成 | 发现 {n} 台设备"))
        self._files_loaded.connect(self._fill_files)
        self._pb_files_loaded.connect(self.playback_panel.fill_file_list)
        self._dev_card_ready.connect(self._fill_device_card)
        self._info_table_ready.connect(self._fill_info_table)
        self._local_file_ready.connect(self._add_local_file)
        self._pb_error.connect(
            lambda m: QMessageBox.warning(self, "查询失败", m))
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

        # ---- 录像回放面板信号 ----
        self.playback_panel.search_requested.connect(self._pb_on_search)
        self.playback_panel.play_file.connect(self._pb_play_file)
        self.playback_panel.download_file.connect(self._pb_download_file)
        self.playback_panel.audio_toggle.connect(self._pb_audio_toggle)
        self.playback_panel.playback_stop.connect(self._pb_stop_playback)
        self.playback_panel.playback_fullscreen.connect(
            self._pb_fullscreen_playback)
        # 切换选中的画面格 -> 音频跟随过去
        self.playback_panel.player_area.cell_activated.connect(
            lambda _i: self._pb_apply_audio_routing())
        # 某格手动改通道 -> 用该通道的录像重新起流
        self.playback_panel.channel_changed.connect(self._pb_on_channel_changed)

    # ================================================================
    #  设备发现
    # ================================================================
    def _port(self) -> int:
        try:
            return int(self.port_edit.text())
        except ValueError:
            return P.DEFAULT_PORT

    def start_scan(self) -> None:
        port = self._port()
        self.tree.clear()
        self.devices.clear()
        self._status.emit("正在搜索设备...")
        self.btn_scan.setEnabled(False)

        def run():
            try:
                found = discovery.discover(
                    port, on_found=lambda ip, devid:
                    self._device_found.emit(ip, devid or "", port))
            except Exception as e:
                self._status.emit(f"扫描出错: {e}")
                found = []
            self._scan_done.emit(len(found))
            self.btn_scan.setEnabled(True)

        threading.Thread(target=run, daemon=True).start()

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
            self._device_found.emit(ip, rec.get("devid") or "", port)
            self._status.emit(f"已添加 {ip}:{port}")
        else:
            self._status.emit(f"无法连接 {ip}:{port}")

    def _add_device(self, ip: str, devid: str, port: int) -> None:
        self._add_device_and_get(ip, devid, port)

    def _add_device_and_get(self, ip: str, devid: str, port: int) -> Optional[Device]:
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
            fetch_product_status(dev)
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
            dev = cell.device
            chn = cell.channel
            stype = cell.stream_type
            if dev is None and chn == 0:
                # 无记忆: 从设备树取当前选中设备
                dev = self._current_device()
                if dev is None:
                    QMessageBox.information(
                        self, "提示", "请先选择设备并指定通道")
                    return
                chn = 1   # 默认通道1
                stype = self.settings.default_stream
            if dev is not None:
                try:
                    cell.start_preview(dev, chn, stype, self.ffmpeg)
                    self._status.emit(
                        f"播放中: CH{chn:02d} - "
                        f"{'主' if stype == 0 else '子'}码流")
                except Exception as ex:
                    self._status.emit(f"启动失败: {ex}")
            else:
                self._status.emit("无可用的设备和通道信息")

    def _on_cell_audio_toggle(self, cell: VideoCell, on: bool) -> None:
        """格子音频开关切换 → 若正在播放则重启流以应用音频设置。"""
        if cell.is_playing and cell.device:
            # 重启预览以启用/禁用音频
            dev = cell.device
            chn = cell.channel
            stype = cell.stream_type
            try:
                cell.start_preview(dev, chn, stype, self.ffmpeg)
                self._status.emit(
                    f"音频{'开启' if on else '关闭'} | "
                    f"CH{chn:02d}")
            except Exception as ex:
                self._status.emit(f"音频切换失败: {ex}")
        else:
            state = "开" if on else "关"
            self._status.emit(f"音频{state} (下次播放时生效)")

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
        elif getattr(self, "_fs_pb_cell", None) is not None:
            # 回放面板全屏: 还原本格 (而不是"当前选中格", 避免中途切格后错位)
            self._fs_pb_cell.bridge.set_target(self._fs_pb_cell.video)
        else:
            self.playback_panel.bridge.set_target(
                self.playback_panel.video_widget)
        try:
            self._fs.close()
        except Exception:
            pass
        self._fs = None
        self._fs_cell = None
        self._fs_pb_cell = None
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
                ("电压(V)", info.get("voltage", "-")),
                ("温度(℃)", info.get("temperature", "-")),
            ]
            self._info_table_ready.emit(rows)

    def _fill_info_table(self, rows: list) -> None:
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
        chn = cell.channel
        cli = cell.device.client()
        try:
            xml = cli.send_command(P.build_capture(chn, store=1, upload=0))
        except Exception as e:
            self._status.emit(f"抓拍失败: {e}")
            return
        path = P.parse_capture_path(xml)
        if not path:
            self._status.emit("抓拍已下发, 但未返回文件路径")
            return
        dest = os.path.join(self._snap_dir,
                            os.path.basename(path) or "snap.jpg")
        threading.Thread(target=self._download_file_raw,
                         args=(path, dest), daemon=True).start()
        self._status.emit(f"抓拍成功, 保存到: {dest}")

    def _download_file_raw(self, path: str, dest: str) -> None:
        try:
            cli = self.current.client(read_timeout=30.0)
            sock = cli.open_stream(P.build_file_download(path, store=1))
            sock.settimeout(None)
            with open(dest, "wb") as f:
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    f.write(chunk)
            sock.close()
            self._status.emit(f"抓拍图片已保存: {dest}")
        except Exception as e:
            self._status.emit(f"抓拍下载失败: {e}")

    def request_key(self) -> None:
        if not self.current:
            return
        chn = self.chn_spin.value()
        self._send_no_reply(P.build_request_key(chn))
        self._status.emit(f"已发送请求关键帧 CH{chn:02d}")

    def _send_no_reply(self, xml: str) -> None:
        try:
            s = socket.create_connection((self.current.ip, self.current.port),
                                         timeout=3)
            s.sendall(xml.encode("utf-8"))
            s.close()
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
                         args=(chn, start_ts, end_ts), daemon=True).start()

    def _do_query(self, chn: int, start: int, end: int) -> None:
        try:
            if chn == 0:
                max_chn = (self.current.info or {}).get("VChnCount") or 16
                files = query_files_all(self.current, file_type=0,
                                        alarm=0, start=start, end=end,
                                        max_chn=max_chn)
            else:
                files = query_files(self.current, chn=chn, file_type=0,
                                    alarm=0, start=start, end=end)
        except Exception as e:
            self._status.emit(f"查询失败: {e}")
            files = []
        self._files_loaded.emit(files)
        self.btn_query.setEnabled(True)
        self._status.emit(f"查询完成 | 共 {len(files)} 个文件")

    def _fill_files(self, files: list) -> None:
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
        cell.stop_preview()

        xml = P.build_file_download(path, store=1)

        try:
            from ..audio_out import AudioPipeline
            audio = AudioPipeline(ffmpeg_path=self.ffmpeg)
        except Exception:
            audio = None

        ms = MediaStream(
            self.current.ip, self.current.port, xml,
            ffmpeg_path=self.ffmpeg,
            on_video_frame=cell.bridge.push,
            on_state=lambda s: self._status.emit(f"回放: {s}"),
            on_error=lambda e: self._status.emit(f"回放错误: {e}"),
            on_file=lambda p: self._status.emit(f"录像文件: {p}"),
            audio_pipeline=audio)
        ms.start()

        # 记录引用以便停止
        cell._stream = ms
        cell._audio = audio
        cell._playing = True
        cell.select(True)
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
        threading.Thread(target=self._do_download,
                         args=(path, dest), daemon=True).start()

    def _do_download(self, path: str, dest: str) -> None:
        try:
            ok = download_recording(
                self.current.ip, self.current.port,
                P.build_stream_download(path, store=1), dest,
                ffmpeg_path=self.ffmpeg,
                on_progress=lambda n: self.pb_progress.setValue(
                    min(99, int(n / 500000)) if n > 0 else 0))
            if ok:
                self.pb_progress.setValue(100)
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
        cell.select(True)
        self._status.emit(
            f"本地回放: {os.path.basename(path)} (格子 #{cell_idx + 1})")

    # ================================================================
    #  音频管线工厂
    # ================================================================
    def _new_audio(self):
        from ..audio_out import AudioPipeline
        return AudioPipeline(ffmpeg_path=self.ffmpeg)

    # ================================================================
    #  录像回放面板 (PlaybackPanel) 回调
    # ================================================================
    def _sync_devices_to_playback(self) -> None:
        """将当前设备列表同步到录像回放搜索栏。"""
        devs = [(d.devid or "?", d.ip, d.port) for d in self.devices]
        self.playback_panel.set_device_list(devs)

    def _pb_on_search(self, dev_data, chn, start_ts, end_ts,
                      file_type, codetype) -> None:
        """回放面板搜索按钮回调 → 查询设备录像列表。"""
        import os
        _LOG = os.path.join(os.environ.get("TEMP", "C:\\tmp"), "dvr_search.log")
        with open(_LOG, "a", encoding="utf-8") as _f:
            _f.write(f"[_pb_on_search] dev_data={dev_data!r} chn={chn} "
                     f"start={start_ts} end={end_ts} ft={file_type}\n")
            _f.write(f"  self.devices={[(d.ip,d.port) for d in self.devices]}\n")
        if not dev_data:
            QMessageBox.information(self, "提示", "请先选择设备")
            return
        devid, ip, port = dev_data
        # 找到对应的 Device 对象
        dev = None
        for d in self.devices:
            if d.ip == ip and d.port == port:
                dev = d
                break
        with open(_LOG, "a", encoding="utf-8") as _f:
            _f.write(f"  dev found: {dev is not None} (searching {ip}:{port})\n")
        if not dev:
            QMessageBox.information(self, "提示", f"设备不可用: {ip}:{port}")
            return

        self._status.emit("查询录像中...")
        threading.Thread(
            target=self._pb_do_query,
            args=(dev, chn, start_ts, end_ts, file_type),
            daemon=True).start()

    def _pb_do_query(self, dev: Device, chn: int, start: int, end: int,
                     ftype: int) -> None:
        """后台线程: 执行设备文件查询并填充表格。

        注意: 协议 1003 查询请求不含「码流类型」维度, 主/子码流由回放
        具体文件时决定, 因此查询时不传 codetype。
        """
        import os
        _LOG = os.path.join(os.environ.get("TEMP", "C:\\tmp"), "dvr_search.log")
        try:
            with open(_LOG, "a", encoding="utf-8") as _f:
                _f.write(f"[_pb_do_query] chn={chn} start={start} end={end} "
                         f"ftype={ftype} dev={dev.ip}:{dev.port}\n")
            if chn == 0:
                # 「所有通道」: 部分设备 chn=0 不是全部, 需遍历合并
                max_chn = (dev.info or {}).get("VChnCount") or 16
                with open(_LOG, "a", encoding="utf-8") as _f:
                    _f.write(f"  query_files_all max_chn={max_chn}\n")
                files = query_files_all(dev, file_type=ftype, alarm=0,
                                       start=start, end=end, max_chn=max_chn)
            else:
                files = query_files(dev, chn=chn, file_type=ftype,
                                    alarm=0, start=start, end=end)
            with open(_LOG, "a", encoding="utf-8") as _f:
                _f.write(f"  query returned {len(files)} files\n")
        except Exception as e:
            err = f"查询失败: {e}"
            with open(_LOG, "a", encoding="utf-8") as _f:
                _f.write(f"  EXCEPTION: {err}\n")
            self._status.emit(err)
            # 修复: 之前异常被吞, 用户只看到「共 0 个文件」, 难以判断
            # 后台线程里不能用 QTimer.singleShot 调 UI 方法
            # (threading.Thread 无 Qt 事件循环, singleShot 永不触发)
            # 改用 Qt 信号跨线程安全传递 -> 主线程执行
            self._pb_error.emit(err)
            self._pb_files_loaded.emit([])
            return
        # 用 Qt 信号把结果传回主线程填充 (cross-thread safe)
        self._pb_files_loaded.emit(files)
        if files:
            self._status.emit(f"查询完成 | 共 {len(files)} 个文件")
        else:
            self._status.emit(
                "查询完成 | 共 0 个文件 (请确认设备有录像, "
                "并适当调整日期/通道范围)")

    def _pb_play_file(self, f: dict) -> None:
        """双击/播放选中文件 → 在回放播放器中边获取边回放 (含音频)。"""
        import os as _os
        _log_path = _os.path.join(_os.environ.get("TEMP", ""), "dvr_pb.log")
        with open(_log_path, "a") as _fh:
            _fh.write(f"[PB-PLAY] ===== entered, f={f}\n")

        path = f.get("name", "")
        if not path:
            with open(_log_path, "a") as _fh:
                _fh.write(f"[PB-PLAY] name为空, f.keys={list(f.keys())}\n")
            QMessageBox.warning(self, "回放失败", "文件路径为空，无法回放")
            return

        # 确定使用哪个设备 (优先从搜索栏选中的设备)
        dev_data = self.playback_panel.search_panel.combo_dev.currentData()
        if not dev_data:
            if not self.current:
                QMessageBox.information(self, "提示", "请先选择设备")
                return
            dev = self.current
        else:
            devid, ip, port = dev_data
            dev = None
            for d in self.devices:
                if d.ip == ip and d.port == port:
                    dev = d
                    break
            if not dev:
                with open(_log_path, "a") as _fh:
                    _fh.write(f"[PB-PLAY] 设备未找到 ip={ip} port={port}, "
                              f"self.devices={[f'{d.ip}:{d.port}' for d in self.devices]}\n")
                QMessageBox.warning(self, "回放失败",
                                    f"在设备列表中找不到 {ip}:{port}")
                return

        with open(_log_path, "a") as _fh:
            _fh.write(f"[PB-PLAY] dev={dev.ip}:{dev.port}, path={path}\n")

        # 该文件属于哪个通道 -> 落在对应格; 多通道时各自独立播放, 互不影响
        try:
            chn = int(f.get("chn", 0))
        except (TypeError, ValueError):
            chn = 0
        cell_idx = self.playback_panel.player_area.cell_index_for_channel(chn)
        cell = self.playback_panel.player_area.grid.cells[cell_idx]

        # 让该格的下拉框与实际播放的通道保持一致
        if cell.channel != chn:
            combo = cell.combo
            combo.blockSignals(True)
            items = [combo.itemData(i) for i in range(combo.count())]
            if chn in items:
                combo.setCurrentIndex(items.index(chn))
            else:
                combo.addItem(f"CH{chn + 1:02d}", chn)
                combo.setCurrentIndex(combo.count() - 1)
            combo.blockSignals(False)

        # 只停这一格的旧流 (其它通道继续播放)
        self._pb_stop_cell(cell_idx)
        cell.set_state_text(f"CH{chn + 1:02d}")
        self.playback_panel.player_area.grid.set_active(cell_idx)

        xml = P.build_stream_download(path, store=1)
        audio_on = self.playback_player_area.is_audio_on

        try:
            from ..audio_out import AudioPipeline
            # 多路同时回放时音频只跟随当前选中格, 避免互相覆盖
            audio = AudioPipeline(ffmpeg_path=self.ffmpeg) if audio_on else None
        except Exception as _ae:
            audio = None
            with open(_log_path, "a") as _fh:
                _fh.write(f"[PB-PLAY] AudioPipeline异常: {_ae}\n")

        try:
            cell.bridge.resume()   # 允许本格本次回放的帧渲染
            cell.video.clear_view(f"CH{chn + 1:02d} 正在获取录像...")
            ms = MediaStream(
                dev.ip, dev.port, xml,
                ffmpeg_path=self.ffmpeg,
                on_video_frame=cell.bridge.push,
                on_state=lambda s: (
                    self._status.emit(f"回放: {s}"),
                    open(_log_path, "a").write(f"[PB-STATE] {s}\n")),
                on_error=lambda e, c=chn, ci=cell_idx: (
                    self._status.emit(f"回放错误: {e}"),
                    self.playback_panel.player_area.grid.cells[ci].video.clear_view(
                        f"CH{c + 1:02d} 回放错误: {e}"),
                    open(_log_path, "a").write(f"[PB-ERROR] {e}\n")),
                on_file=lambda p: self._status.emit(f"录像已保存: {p}"),
                audio_pipeline=audio)
            cell.player = ms
            ms.start()
        except Exception as _e:
            with open(_log_path, "a") as _fh:
                _fh.write(f"[PB-PLAY] MediaStream创建/启动异常: {_e}\n")
            QMessageBox.warning(self, "回放异常", f"启动回放失败:\n{_e}")
            return

        with open(_log_path, "a") as _fh:
            _fh.write(f"[PB-PLAY] MediaStream.start() 已调用 (格{cell_idx})\n")

        # 记录引用以便停止 (按格子索引)
        self._pb_streams[cell_idx] = (ms, audio)
        self.playback_panel.player_area.grid.set_active(cell_idx)
        self._pb_apply_audio_routing()
        running = sum(1 for c in self.playback_panel.player_area.grid.cells_in_use()
                      if c.player is not None)
        self._status.emit(
            f"开始回放 CH{chn + 1:02d} → 画面{cell_idx + 1} (共 {running} 路)")

    def _pb_on_channel_changed(self, cell_idx: int, chn: int) -> None:
        """用户把某画面格切到另一个通道: 若该格在播, 用该通道的录像重新起流。"""
        area = self.playback_panel.player_area
        cell = area.grid.cells[cell_idx]
        if cell.player is None or chn < 0:
            return
        target = None
        for f in self.playback_panel.files:
            try:
                if int(f.get("chn", -1)) == chn:
                    target = f
                    break
            except (TypeError, ValueError):
                continue
        if target is None:
            self._pb_stop_cell(cell_idx)
            self._status.emit(f"CH{chn + 1:02d} 在本次检索结果中没有录像")
            return
        area.grid.set_active(cell_idx)
        self._pb_play_file(target)

    def _pb_apply_audio_routing(self) -> None:
        """多路回放时只让当前选中格出声。"""
        area = self.playback_panel.player_area
        active = area.grid.active_index
        visible = {c.index for c in area.grid.cells_in_use()}
        for idx, entry in list(self._pb_streams.items()):
            if idx not in visible:
                # 该格已被分格收缩隐藏, 从登记表移除
                self._pb_streams.pop(idx, None)
                continue
            ms, audio = entry
            if ms is None:
                continue
            if idx == active:
                if ms.audio_pipeline is None and audio is not None:
                    try:
                        audio.start()
                    except Exception:
                        pass
                    ms.audio_pipeline = audio
            else:
                # 静音其它画面 (保留对象以便切回时恢复)
                ms.audio_pipeline = None

    @property
    def playback_player_area(self):
        return self.playback_panel.player_area

    def _pb_download_file(self, f: dict) -> None:
        """回放面板下载按钮回调。"""
        import os as _os
        _log_path = _os.path.join(_os.environ.get("TEMP", ""), "dvr_pb.log")
        with open(_log_path, "a") as _fh:
            _fh.write(f"[PB-DL] ===== entered, f={f}\n")

        path = f.get("name", "")
        if not path:
            QMessageBox.warning(self, "下载失败", "文件路径为空，无法下载")
            return

        # 与播放一致: 优先用回放搜索栏选中的设备, 否则退回 self.current
        dev_data = self.playback_panel.search_panel.combo_dev.currentData()
        if not dev_data:
            if not self.current:
                QMessageBox.information(self, "提示", "请先选择设备")
                return
            dev = self.current
        else:
            devid, ip, port = dev_data
            dev = None
            for d in self.devices:
                if d.ip == ip and d.port == port:
                    dev = d
                    break
            if not dev:
                QMessageBox.warning(self, "下载失败",
                                    f"在设备列表中找不到 {ip}:{port}")
                return

        with open(_log_path, "a") as _fh:
            _fh.write(f"[PB-DL] dev={dev.ip}:{dev.port}, path={path}\n")
        init = os.path.basename(path) or "rec.mp4"
        init_dir = self.settings.record_dir or ""
        dest, _ = QFileDialog.getSaveFileName(
            self, "保存录像",
            os.path.join(init_dir, init) if init_dir else init,
            "MP4 文件 (*.mp4)")
        if not dest:
            return
        self.playback_panel.set_download_progress(0)
        self._status.emit(f"下载中: {path}")
        threading.Thread(target=self._pb_do_download,
                         args=(dev, path, dest), daemon=True).start()

    def _pb_do_download(self, dev, path: str, dest: str) -> None:
        try:
            ok = download_recording(
                dev.ip, dev.port,
                P.build_stream_download(path, store=1), dest,
                ffmpeg_path=self.ffmpeg,
                on_progress=lambda n: self.playback_panel.set_download_progress(
                    min(99, int(n / 500000)) if n > 0 else 0))
            if ok:
                self.playback_panel.set_download_progress(100)
                self._status.emit(f"下载完成: {dest}")
                self._local_file_ready.emit(dest)
            else:
                self._status.emit("下载失败")
        except Exception as e:
            self._status.emit(f"下载出错: {e}")

    def _pb_audio_toggle(self, on: bool) -> None:
        """回放面板音频开关切换: 开启时只让当前选中格出声。"""
        state = "开启" if on else "关闭"
        for idx, entry in self._pb_streams.items():
            ms, _audio = entry
            if ms is None:
                continue
            if not on:
                ms.audio_pipeline = None
        if on:
            self._pb_apply_audio_routing()
        self._status.emit(f"音频{state}")

    def _pb_stop_cell(self, cell_idx: int) -> None:
        """停止在线回放的某一格 (其它通道继续播放)。"""
        entry = self._pb_streams.pop(cell_idx, None)
        if entry is not None:
            ms, audio = entry
            for obj in (ms, audio):
                if obj is None:
                    continue
                try:
                    obj.stop()
                except Exception:
                    pass
        area = self.playback_panel.player_area
        cell = area.grid.cells[cell_idx]
        cell.player = None
        cell.bridge.invalidate()
        cell.video.clear_view("双击下方文件开始回放")

    def _pb_stop_playback(self) -> None:
        """停止回放面板中的全部回放 (所有通道)。"""
        for idx in list(self._pb_streams.keys()):
            self._pb_stop_cell(idx)
        # 兜底: 清理未经 _pb_streams 登记的格
        for cell in self.playback_panel.player_area.grid.cells:
            if cell.player is not None:
                try:
                    cell.player.stop()
                except Exception:
                    pass
                cell.player = None
            cell.bridge.invalidate()
            cell.video.clear_view("双击下方文件开始回放")
        self._pb_streams.clear()
        self._pb_stream = None
        self._pb_audio = None
        self._status.emit("回放已停止")

    def _pb_fullscreen_playback(self) -> None:
        """回放面板全屏: 把当前选中格的画面放大到全屏窗。"""
        if self._fs is not None:
            self.exit_fullscreen()
            return
        area = self.playback_panel.player_area
        cell = area.grid.active_cell
        fs = FullscreenPlayer()
        cell.bridge.set_target(fs.video)
        self._fs = fs
        self._fs_pb_cell = cell     # 记录是哪一格, 退出时还原到该格
        self._fs.show()
        self._status.emit(f"画面{cell.index + 1}全屏 (ESC/双击 退出)")
