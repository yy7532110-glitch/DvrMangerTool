"""单格视频单元 (VideoCell) —— 矩阵中的一个画面格子。

每个 Cell 独立管理自己的 MediaStream / FrameBridge 生命周期，
支持: 点击选中、通道标签、播放/停止、覆盖层(无信号/加载中/错误)。
"""

from __future__ import annotations

from PySide6.QtCore import (
    Qt, QObject, Signal, QSize, QPropertyAnimation, QEasingCurve)
from PySide6.QtGui import (
    QFont, QColor, QPalette, QLinearGradient, QPainter, QPen,
    QPixmap, QIcon, QPainterPath)
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QSizePolicy, QGraphicsDropShadowEffect)

from .play_view import VideoWidget, FrameBridge


class VideoCell(QWidget):
    """一个视频画面格子。可独立预览某一通道。"""

    # 用户点击本格时发射 (self,)
    clicked = Signal(object)

    # 用户双击本格时发射 (self,)
    double_clicked = Signal(object)

    # 用户点击底部栏的播放/停止按钮时发射 (self,)
    play_stop_requested = Signal(object)

    # 用户点击底部栏音频开关按钮时发射 (self, bool_on)
    audio_toggle_requested = Signal(object, bool)

    # 用户右键本格时发射 (self, global_pos)
    context_menu_requested = Signal(object, object)

    def __init__(self, index: int = 0, parent=None):
        super().__init__(parent)
        self._index = index
        self._selected = False
        self._playing = False
        self._channel_label = ""
        self._stream: object = None   # MediaStream 实例
        self._local: object = None     # LocalFilePlayer 实例 (本地回放)
        self._audio: object = None     # AudioPipeline 实例
        self._device = None           # Device 对象
        self._chn = 1
        self._stream_type = 0         # 0=主码流 1=子码流
        self._audio_on = False        # 音频默认关闭

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(160, 120)

        # ---- 布局 ----
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(0)

        # 视频渲染区
        self.video = VideoWidget()
        self.video.setStyleSheet("""
            VideoWidget {
                background-color: #0a1628;
                border: 2px solid #1a3a5c;
                border-radius: 4px;
            }
            VideoWidget[selected="true"] {
                border: 3px solid #00a8ff;
            }
        """)
        layout.addWidget(self.video)

        # 底部通道标签栏 (覆盖在视频底部的浮层: 左侧文字 + 右侧播放/停止按钮)
        # 平时隐藏, 仅鼠标悬停 / 正在播放 / 选中时才显示, 避免遮挡视频画面
        self.bar = QWidget(self)
        self.bar.setAttribute(Qt.WA_TranslucentBackground)
        self.bar.setStyleSheet("""
            QWidget#cellBar {
                background-color: rgba(13, 33, 55, 205);
                border-top-left-radius: 0px;
                border-top-right-radius: 0px;
                border-bottom-left-radius: 4px;
                border-bottom-right-radius: 4px;
            }
            QWidget#cellBar[selected="true"] {
                background-color: rgba(10, 61, 98, 225);
            }
        """)
        self.bar.setObjectName("cellBar")
        bar_layout = QHBoxLayout(self.bar)
        bar_layout.setContentsMargins(4, 2, 4, 2)
        bar_layout.setSpacing(4)

        # 通道文字标签
        self.bar_label = QLabel(f"  {index + 1}  ")
        self.bar_label.setAlignment(Qt.AlignCenter)
        self.bar_label.setStyleSheet("""
            QLabel {
                color: #8ecae6;
                font-size: 12px;
                padding: 0px;
                background: transparent;
            }
            QLabel[selected="true"] {
                color: #ffffff;
                font-weight: bold;
            }
        """)
        self.bar_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        bar_layout.addWidget(self.bar_label, 1)  # stretch=1 占满剩余空间

        # 播放 / 停止切换按钮
        self.btn_toggle = QPushButton("▶")
        self.btn_toggle.setFixedSize(26, 20)
        self.btn_toggle.setCursor(Qt.PointingHandCursor)
        self.btn_toggle.setToolTip("播放 / 停止")
        self.btn_toggle.setStyleSheet("""
            QPushButton {
                background-color: #1a3a5c;
                color: #00d4aa;
                border: 1px solid #2a5a8c;
                border-radius: 3px;
                font-size: 11px;
                font-weight: bold;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #2a5a8c;
                color: #00ffcc;
            }
            QPushButton:pressed {
                background-color: #0a3d62;
            }
        """)
        self.btn_toggle.clicked.connect(lambda: self.play_stop_requested.emit(self))
        bar_layout.addWidget(self.btn_toggle, 0)  # 不拉伸

        # 音频开关按钮 (默认关闭 🔇)
        self.btn_audio = QPushButton("🔇")
        self.btn_audio.setFixedSize(26, 20)
        self.btn_audio.setCursor(Qt.PointingHandCursor)
        self.btn_audio.setToolTip("音频: 关闭 (点击开启)")
        self.btn_audio.setStyleSheet("""
            QPushButton {
                background-color: #1a3a5c;
                color: #888888;
                border: 1px solid #2a5a8c;
                border-radius: 3px;
                font-size: 11px;
                padding: 0px;
            }
            QPushButton:hover {
                background-color: #2a5a8c;
                color: #aaaaaa;
            }
            QPushButton:pressed {
                background-color: #0a3d62;
            }
        """)
        self.btn_audio.clicked.connect(self._toggle_audio)
        bar_layout.addWidget(self.btn_audio, 0)

        # 桥接器
        self.bridge = FrameBridge(self.video)

        # 点击事件
        self.video.mousePressEvent = self._on_mouse_press
        # 双击事件 (用于单通道全屏)
        self.video.mouseDoubleClickEvent = self._on_video_double

        # 右键菜单 (CustomContextMenu 策略, 右击时发射信号)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.video.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self.context_menu_requested.emit(
                self, self.mapToGlobal(pos)))
        self.video.customContextMenuRequested.connect(
            lambda pos: self.context_menu_requested.emit(
                self, self.video.mapToGlobal(pos)))

        # 样式初始化
        self._apply_style()

    # ---- 公共 API --------------------------------------------------------
    @property
    def index(self) -> int:
        return self._index

    @property
    def is_selected(self) -> bool:
        return self._selected

    @property
    def is_playing(self) -> bool:
        return self._playing

    @property
    def channel_info(self) -> str:
        return self._channel_label

    @property
    def device(self):
        """当前预览所属设备 (Device 实例), 未播放时为 None。"""
        return self._device

    @property
    def stream_type(self) -> int:
        """当前码流类型: 0=主码流, 1=子码流。"""
        return self._stream_type

    @property
    def channel(self) -> int:
        """当前预览通道号。"""
        return self._chn

    @property
    def is_audio_on(self) -> bool:
        """音频开关状态。"""
        return self._audio_on

    def select(self, on: bool = True) -> None:
        """设置选中状态（边框高亮）。"""
        self._selected = on
        self.video.setProperty("selected", "true" if on else "false")
        self.bar.setProperty("selected", "true" if on else "false")
        self.bar_label.setProperty("selected", "true" if on else "false")
        # 强制重新应用 stylesheet (动态属性变更后需 repolish)
        self.video.style().unpolish(self.video)
        self.video.style().polish(self.video)
        self.bar.style().unpolish(self.bar)
        self.bar.style().polish(self.bar)
        self.bar_label.style().unpolish(self.bar_label)
        self.bar_label.style().polish(self.bar_label)
        self.update()
        self._update_bar_visibility()

    def set_channel_label(self, text: str) -> None:
        """设置底部显示的通道文字，如 'CH01 - 主码流'。"""
        self._channel_label = text
        self.bar_label.setText(f"  {text}  ")

    def _update_toggle_btn(self) -> None:
        """根据 _playing 状态更新底部按钮文字和样式。"""
        if self._playing:
            self.btn_toggle.setText("⏹")
            self.btn_toggle.setToolTip("停止")
            self.btn_toggle.setStyleSheet("""
                QPushButton {
                    background-color: #5c1a1a;
                    color: #ff6b6b;
                    border: 1px solid #8c2a2a;
                    border-radius: 3px;
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #8c2a2a;
                    color: #ff9999;
                }
                QPushButton:pressed {
                    background-color: #3d0a0a;
                }
            """)
        else:
            self.btn_toggle.setText("▶")
            self.btn_toggle.setToolTip("播放")
            self.btn_toggle.setStyleSheet("""
                QPushButton {
                    background-color: #1a3a5c;
                    color: #00d4aa;
                    border: 1px solid #2a5a8c;
                    border-radius: 3px;
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #2a5a8c;
                    color: #00ffcc;
                }
                QPushButton:pressed {
                    background-color: #0a3d62;
                }
            """)

    def _toggle_audio(self) -> None:
        """切换音频开/关状态。"""
        self._audio_on = not self._audio_on
        self._update_audio_btn()
        # 如果正在播放，通知父级（由父级决定是否重启流）
        self.audio_toggle_requested.emit(self, self._audio_on)

    def _update_audio_btn(self) -> None:
        """根据音频开关状态更新按钮外观。"""
        if self._audio_on:
            self.btn_audio.setText("🔊")
            self.btn_audio.setToolTip("音频: 开启 (点击关闭)")
            self.btn_audio.setStyleSheet("""
                QPushButton {
                    background-color: #0a4a2e;
                    color: #00d68f;
                    border: 1px solid #1a7a4e;
                    border-radius: 3px;
                    font-size: 11px;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #1a6a3e;
                    color: #00ff99;
                }
                QPushButton:pressed {
                    background-color: #062e1a;
                }
            """)
        else:
            self.btn_audio.setText("🔇")
            self.btn_audio.setToolTip("音频: 关闭 (点击开启)")
            self.btn_audio.setStyleSheet("""
                QPushButton {
                    background-color: #1a3a5c;
                    color: #888888;
                    border: 1px solid #2a5a8c;
                    border-radius: 3px;
                    font-size: 11px;
                    padding: 0px;
                }
                QPushButton:hover {
                    background-color: #2a5a8c;
                    color: #aaaaaa;
                }
                QPushButton:pressed {
                    background-color: #0a3d62;
                }
            """)

    def start_preview(self, device, chn: int, stream_type: int = 0,
                      ffmpeg_path: str = None) -> None:
        """在本格中启动某设备某通道的实时预览。

        Args:
            device: Device 实例
            chn: 通道号 (1-16)
            stream_type: 0=主码流, 1=子码流
            ffmpeg_path: ffmpeg 可执行文件路径
        """
        from ..media import MediaStream
        from .. import protocol as P

        self.stop_preview()

        self._device = device
        self._chn = chn
        self._stream_type = stream_type
        self._playing = True
        self._update_toggle_btn()
        self._update_bar_visibility()

        label = f"CH{chn:02d} - {'主' if stream_type == 0 else '子'}码流"
        self.set_channel_label(label)
        self.video.clear_view("连接中...")
        self.bridge.resume()   # 允许新流的帧渲染

        xml = P.build_real_play(chn, stream_type, 1)

        # 音频管线 (仅当用户开启音频时才创建)
        audio = None
        if self._audio_on:
            try:
                from ..audio_out import AudioPipeline
                audio = AudioPipeline(ffmpeg_path=ffmpeg_path)
            except Exception:
                pass
        self._audio = audio

        self._stream = MediaStream(
            device.ip, device.port, xml,
            ffmpeg_path=ffmpeg_path,
            on_video_frame=self.bridge.push,
            on_state=lambda s: self._on_state(s),
            on_error=lambda e: self._on_error(e),
            audio_pipeline=audio)
        self._stream.start()

    def stop_preview(self) -> None:
        """停止本格的预览 (实时/回放/本地文件)。"""
        self._playing = False
        self._update_toggle_btn()
        self._update_bar_visibility()
        if self._stream:
            try:
                self._stream.stop()
            except Exception:
                pass
            self._stream = None
        if self._local:
            try:
                self._local.stop()
            except Exception:
                pass
            self._local = None
        if self._audio:
            try:
                self._audio.stop()
            except Exception:
                pass
            self._audio = None
        self._audio = None
        # 先作废残留帧, 否则解码线程排队中的帧会把清空的画面重新画出来
        self.bridge.invalidate()
        self._device = None
        self.video.clear_view("无视频信号")

    def start_local_file(self, path: str, ffmpeg_path: str = None) -> None:
        """在本格中播放一个本地录像文件 (使用 LocalFilePlayer)。"""
        from ..local_player import LocalFilePlayer

        self.stop_preview()

        self._device = None
        self._chn = 0
        self._stream_type = 0
        self._playing = True
        self._update_toggle_btn()
        self._update_bar_visibility()

        self.set_channel_label("本地回放")
        self.video.clear_view("加载中...")
        self.bridge.resume()   # 允许本地文件的帧渲染

        self._local = LocalFilePlayer(
            path, ffmpeg_path=ffmpeg_path,
            on_video_frame=self.bridge.push,
            on_state=lambda s: self._on_state(s),
            on_error=lambda e: self._on_error(e))
        self._local.start()

    # ---- 内部回调 --------------------------------------------------------
    def _on_state(self, state: str) -> None:
        if state == "playing":
            self.video.clear_view("")  # 清除"连接中"
        elif state in ("stopped",):
            if not self._playing:
                self.video.clear_view("无视频信号")
                self._update_toggle_btn()

    def _on_error(self, err: Exception) -> None:
        self.video.clear_view(f"错误: {err}")

    def _on_mouse_press(self, event) -> None:
        """点击选中本格并通知父级。"""
        self.clicked.emit(self)

    def _on_video_double(self, event) -> None:
        """双击视频区域 → 通知父级 (用于单通道全屏)。"""
        self.double_clicked.emit(self)

    def mouseDoubleClickEvent(self, event) -> None:
        """双击格子其它区域(如标签栏)也能触发全屏。"""
        self.double_clicked.emit(self)
        super().mouseDoubleClickEvent(event)

    # ---- 浮层显隐 --------------------------------------------------------
    def enterEvent(self, event) -> None:
        self._update_bar_visibility()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._update_bar_visibility()
        super().leaveEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.bar is not None:
            bar_h = 24
            r = self.rect()
            self.bar.setGeometry(r.x(), r.bottom() - bar_h, r.width(), bar_h)

    def _update_bar_visibility(self) -> None:
        """根据 播放 / 选中 / 鼠标悬停 状态决定底部浮层是否可见。

        空闲且未悬停 / 未选中时隐藏, 让视频画面完整不被遮挡。
        """
        if self._playing or self._selected or self.underMouse():
            self.bar.show()
        else:
            self.bar.hide()

    # ---- 样式 ------------------------------------------------------------
    def _apply_style(self) -> None:
        pass  # 样式已通过 inline stylesheet 设置

    def paintEvent(self, event) -> None:
        """绘制选中时的外发光效果。"""
        super().paintEvent(event)
        if not self._selected:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pen = QPen(QColor("#00a8ff"), 3, Qt.SolidLine, Qt.SquareCap, Qt.MiterJoin)
        painter.setPen(pen)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.drawRoundedRect(rect, 6, 6)
        painter.end()
