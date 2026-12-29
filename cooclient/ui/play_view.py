"""视频渲染控件与线程安全帧桥接。"""

from __future__ import annotations

from functools import partial
from threading import Lock
from time import monotonic
from typing import Callable

from PySide6.QtCore import QObject, QSettings, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget, QVBoxLayout, QSizePolicy


class VideoSizing(QObject):
    """One display preference shared by the three players and fullscreen views."""

    changed = Signal(bool)

    def __init__(self, app):
        super().__init__(app)
        self.settings = QSettings("DvrMangerTool", "DvrMangerTool", self)
        self.fill = self.settings.value("video_fill", True, type=bool)

    def set_fill(self, fill):
        if self.fill != fill:
            self.fill = fill
            self.settings.setValue("video_fill", fill)
            self.changed.emit(fill)


def video_sizing():
    app = QApplication.instance()
    if not hasattr(app, "_video_sizing"):
        app._video_sizing = VideoSizing(app)
    return app._video_sizing


class FillButton(QPushButton):
    def __init__(self):
        super().__init__("铺满")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("铺满格子（不裁剪，画面可能拉伸）\n取消后按原比例显示")
        self.setStyleSheet("QPushButton:checked {background:#235081;color:#e6f4ff}")
        sizing = video_sizing()
        self.setChecked(sizing.fill)
        self.clicked.connect(sizing.set_fill)
        sizing.changed.connect(self.setChecked)


class VideoWidget(QLabel):
    """把 ffmpeg 解码出的 rgb24 裸帧渲染出来。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        # A scaled frame must not make its cell resist shrinking on the next layout.
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.setMinimumSize(80, 60)
        self.setStyleSheet("background:black; color:#888;")
        self.setAlignment(Qt.AlignCenter)
        self.setText("无视频信号")
        self._w = 0
        self._h = 0
        self.image = QImage()
        self.sizing = video_sizing()
        self.sizing.changed.connect(self.render_image)

    def set_frame(self, data: bytes, w: int, h: int) -> None:
        self.show_image(QImage(data, w, h, w * 3, QImage.Format_RGB888).copy())

    def show_image(self, img):
        if not img.isNull():
            self.image = img
            self._w, self._h = img.width(), img.height()
            self.render_image()

    @Slot()
    def render_image(self):
        size = self.contentsRect().size()
        if self.image.isNull() or not self.isVisible() or size.isEmpty():
            return
        mode = Qt.IgnoreAspectRatio if self.sizing.fill else Qt.KeepAspectRatio
        self.setPixmap(QPixmap.fromImage(self.image).scaled(size, mode, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.render_image()

    def showEvent(self, event):
        super().showEvent(event)
        self.render_image()

    def clear_view(self, text: str = "无视频信号") -> None:
        self._w = self._h = 0
        self.image = QImage()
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

    # Qt 事件队列只保留通知。若绘制慢于解码, 同格的新帧替换未显示的旧帧。
    frameReady = Signal()
    _callback = Signal(int, object, object)

    def __init__(self, video_widget: VideoWidget):
        super().__init__()
        self._video = video_widget
        self._gen = 0
        self._accepting = True
        self._lock = Lock()
        self._latest = None
        self._posted = False
        self._last_render = 0.0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._on_frame)
        self.frameReady.connect(self._on_frame, Qt.QueuedConnection)
        self._callback.connect(self._deliver, Qt.QueuedConnection)

    @Slot()
    def _on_frame(self) -> None:
        # 当设备突发推流或高速回放时, 每格最多约 60 次/秒。末帧也必须显示。
        now = monotonic()
        delay_ms = int((self._last_render + 1 / 60 - now) * 1000)
        if delay_ms > 0:
            self._timer.start(delay_ms)
            return
        with self._lock:
            frame, self._latest = self._latest, None
            self._posted = False
        if frame is not None and self._video is not None:
            self._last_render = now
            self._video.set_frame(*frame)

    def queued(self, callback: Callable) -> Callable:
        """把本次播放的状态/错误交给 GUI 线程，切换后忽略迟到的通知。"""
        gen = self._gen

        def post(*args):
            if gen == self._gen and self._accepting:
                self._callback.emit(gen, callback, args)

        return post

    @Slot(int, object, object)
    def _deliver(self, gen, callback, args) -> None:
        if self._accepting and gen == self._gen:
            callback(*args)

    def set_target(self, video_widget: VideoWidget) -> None:
        """切换帧渲染目标 (用于单通道全屏切换)。"""
        self._video = video_widget

    def push(self, data: bytes, w: int, h: int) -> None:
        self._push(self._gen, data, w, h)

    def _push(self, gen: int, data: bytes, w: int, h: int) -> None:
        with self._lock:
            if not self._accepting or gen != self._gen:
                return
            self._latest = data, w, h
            if self._posted:
                return
            self._posted = True
        self.frameReady.emit()

    def invalidate(self) -> None:
        """作废已排队与后续的帧 (停止预览时调用)。"""
        with self._lock:
            self._gen += 1
            self._accepting = False
            self._latest = None

    def resume(self) -> Callable[[bytes, int, int], None]:
        """创建绑定本次播放的回调。旧解码线程即使仍在输出也不能覆盖新画面。"""
        with self._lock:
            self._gen += 1
            self._accepting = True
            self._latest = None
            return partial(self._push, self._gen)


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
