"""参数配置对话框。

编辑 AppSettings 中的各项参数, 确定后写回并持久化。
UI 采用与主控一致的中性黑灰暗色主题。
"""

from __future__ import annotations

import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QFormLayout, QHBoxLayout,
    QLineEdit, QPushButton, QComboBox, QFileDialog, QDialogButtonBox,
    QLabel)

from ..config import AppSettings
from ..ffmpeg_locate import find_ffmpeg

THEME = {
    "bg_panel": "#121821",
    "bg_card": "#18222e",
    "border": "#273443",
    "text_primary": "#e6edf3",
    "text_secondary": "#8b98a9",
    "accent": "#4aa3ff",
}


class SettingsDialog(QDialog):
    def __init__(self, settings: AppSettings, parent: QWidget = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("参数配置")
        self.setMinimumWidth(480)
        self.resize(480, 430)
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        self.setStyleSheet(f"""
            QDialog {{ background-color: {THEME['bg_panel']}; }}
            QLabel {{ color: {THEME['text_secondary']}; font-size: 13px; }}
            QLineEdit {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 5px 8px;
            }}
            QComboBox {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_primary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 4px 8px;
                min-width: 120px;
            }}
            QComboBox::drop-down {{ border: none; width: 20px; }}
            QComboBox QAbstractItemView {{
                background-color: {THEME['bg_panel']};
                color: {THEME['text_primary']};
                selection-background-color: {THEME['accent']};
            }}
            QPushButton {{
                background-color: {THEME['bg_card']};
                color: {THEME['text_secondary']};
                border: 1px solid {THEME['border']};
                border-radius: 4px;
                padding: 5px 12px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {THEME['accent']};
                color: #fff;
            }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.setSpacing(10)

        # 设备命令端口
        self.device_port = QLineEdit(str(self.settings.device_port))
        self.device_port.setToolTip("设备 TCP 命令端口 (如 5677)")
        form.addRow("设备命令端口:", self.device_port)

        # Web 管理端口
        self.web_port = QLineEdit(str(self.settings.web_port))
        self.web_port.setToolTip("设备内嵌 Web 管理页面端口 (通常为 80)")
        form.addRow("Web 管理端口:", self.web_port)

        # Web 页面路径
        self.web_path = QLineEdit(self.settings.web_path)
        self.web_path.setPlaceholderText("/login.html")
        self.web_path.setToolTip("Web 管理入口路径, 拼接为 http://IP:端口/path")
        form.addRow("Web 页面路径:", self.web_path)

        # 默认码流
        self.default_stream = QComboBox()
        self.default_stream.addItems(["主码流", "子码流"])
        self.default_stream.setCurrentIndex(self.settings.default_stream)
        form.addRow("默认码流:", self.default_stream)

        # 启动分格
        self.startup_layout = QComboBox()
        self.startup_layout.addItems(["1 分格", "4 分格", "9 分格", "16 分格"])
        idx = {1: 0, 4: 1, 9: 2, 16: 3}.get(self.settings.startup_layout, 1)
        self.startup_layout.setCurrentIndex(idx)
        form.addRow("启动分格:", self.startup_layout)

        # 抓拍目录
        self.snapshot_dir = QLineEdit(self.settings.snapshot_dir)
        self.snapshot_dir.setPlaceholderText("(默认: 程序目录/snapshots)")
        form.addRow("抓拍保存目录:", self._with_browse(self.snapshot_dir,
                                                       "选择抓拍目录"))

        # 录像目录
        self.record_dir = QLineEdit(self.settings.record_dir)
        self.record_dir.setPlaceholderText("(默认: 程序目录/recordings)")
        form.addRow("录像保存目录:", self._with_browse(self.record_dir,
                                                       "选择录像目录"))

        # ffmpeg 路径
        auto = find_ffmpeg() or ""
        self.ffmpeg_path = QLineEdit(self.settings.ffmpeg_path or auto)
        self.ffmpeg_path.setPlaceholderText("(默认: 自动探测)")
        form.addRow("ffmpeg 路径:", self._with_browse(
            self.ffmpeg_path, "选择 ffmpeg.exe",
            filter_="可执行文件 (*.exe);;所有文件 (*.*)"))

        root.addLayout(form)

        hint = QLabel("提示: 修改后点击「确定」立即生效并自动保存。")
        hint.setStyleSheet(f"color: {THEME['text_secondary']}; font-size: 11px;")
        root.addWidget(hint)

        # 按钮
        box = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        box.button(QDialogButtonBox.Ok).setText("确定")
        box.button(QDialogButtonBox.Cancel).setText("取消")
        root.addWidget(box)

    # ------------------------------------------------------------------
    def _with_browse(self, line: QLineEdit, title: str,
                     filter_: str = "") -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)
        h.addWidget(line)
        btn = QPushButton("浏览")
        btn.clicked.connect(lambda: self._browse(line, title, filter_))
        h.addWidget(btn)
        return w

    def _browse(self, line: QLineEdit, title: str, filter_: str) -> None:
        cur = line.text() or os.getcwd()
        if filter_:
            path = QFileDialog.getOpenFileName(self, title, cur, filter_)[0] \
                if "exe" in filter_ else \
                QFileDialog.getExistingDirectory(self, title, cur)
        else:
            path = QFileDialog.getExistingDirectory(self, title, cur)
        if path:
            line.setText(path)

    # ------------------------------------------------------------------
    def accept(self) -> None:
        try:
            self.settings.device_port = int(self.device_port.text() or 5677)
        except ValueError:
            self.settings.device_port = 5677
        try:
            self.settings.web_port = int(self.web_port.text() or 80)
        except ValueError:
            self.settings.web_port = 80
        # Web 路径: 归一化为以 "/" 开头, 为空时回退默认
        _wp = (self.web_path.text() or "").strip()
        if not _wp:
            _wp = "/login.html"
        if not _wp.startswith("/"):
            _wp = "/" + _wp
        self.settings.web_path = _wp
        self.settings.default_stream = self.default_stream.currentIndex()
        self.settings.startup_layout = [1, 4, 9, 16][
            self.startup_layout.currentIndex()]
        self.settings.snapshot_dir = self.snapshot_dir.text().strip()
        self.settings.record_dir = self.record_dir.text().strip()
        self.settings.ffmpeg_path = self.ffmpeg_path.text().strip()
        self.settings.save()
        super().accept()
