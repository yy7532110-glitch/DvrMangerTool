"""视频渲染控件与线程安全帧桥接。"""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QWidget, QVBoxLayout, QSizePolicy


class VideoWidget(QLabel):
    """把 ffmpeg 解码出的 rgb24 裸帧渲染出来。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(80, 60)
        self.setStyleSheet("background:black; color:#888;")
        self.setAlignment(Qt.AlignCenter)
        self.setText("无视频信号")
        self._w = 0
        self._h = 0

    def set_frame(self, data: bytes, w: int, h: int) -> None:
        # rgb24 -> QImage (QImage 会引用 data, 随即被 QPixmap 拷贝, 安全)
        img = QImage(data, w, h, w * 3, QImage.Format_RGB888)
        pix = QPixmap.fromImage(img)
        if not self.hasScaledContents():
            pix = pix.scaled(self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.setPixmap(pix)
        self._w, self._h = w, h

    def clear_view(self, text: str = "无视频信号") -> None:
        self._w = self._h = 0
        self.setPixmap(QPixmap())
        self.setText(text)

    @property
    def resolution(self) -> str:
        return f"{self._w}x{self._h}" if self._w else ""


class FrameBridge(QObject):
    """解码线程 -> GUI 线程 的安全桥接 (QueuedConnection)。

    支持在单通道全屏时把渲染目标切换到全屏窗口的 VideoWidget,
    退出全屏再切回原格子。

    另外用「代数(generation)」机制作废过期帧: 停止预览时调用 invalidate(),
    已经排队但尚未处理的帧会在槽函数里被丢弃, 避免画面清空后又被残留帧
    重新绘制出来 (表现为"点了停止但画面还在")。重新开始播放时调用 resume()。
    """

    frameReady = Signal(bytes, int, int, int)   # data, w, h, generation

    def __init__(self, video_widget: VideoWidget):
        super().__init__()
        self._video = video_widget
        self._gen = 0
        self._accepting = True
        self.frameReady.connect(self._on_frame, Qt.QueuedConnection)

    def _on_frame(self, data: bytes, w: int, h: int, gen: int) -> None:
        # 代数不匹配或已停止: 丢弃该帧 (停止瞬间残留的排队帧)
        if gen != self._gen or not self._accepting:
            return
        if self._video is not None:
            self._video.set_frame(data, w, h)

    def set_target(self, video_widget: VideoWidget) -> None:
        """切换帧渲染目标 (用于单通道全屏切换)。"""
        self._video = video_widget

    def push(self, data: bytes, w: int, h: int) -> None:
        if not self._accepting:
            return
        # 在 emit 时就捕获当前代数, 使排队中的帧归属本次播放
        self.frameReady.emit(data, w, h, self._gen)

    def invalidate(self) -> None:
        """作废已排队与后续的帧 (停止预览时调用)。"""
        self._gen += 1
        self._accepting = False

    def resume(self) -> None:
        """恢复接收新帧 (开始播放时调用)。"""
        self._gen += 1
        self._accepting = True


class FullscreenPlayer(QWidget):
    """单通道全屏播放窗口。ESC 键或鼠标双击退出全屏。"""

    exit_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setStyleSheet("background:black;")
        self.video = VideoWidget()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.video)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.exit_requested.emit()
        else:
            super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.exit_requested.emit()
