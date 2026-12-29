"""本地回放多画面网格: 按通道数量自动 1 / 2 / 4 / 8 分格。

每个格子独立选通道、独立解码 (各自一个 DiskPlayer + FrameBridge),
但由 DiskPanel 统一驱动到同一时间轴, 实现多通道同步回放。

设计要点:
  - 分格数取决于实际通道数: 1 通道 1 格, 2 通道 2 格, 3~4 通道 4 格;
  - 点击格子选中它, 只有选中格出声 (避免多路音频互相覆盖);
  - 双击格子进入该格全屏。
"""

from __future__ import annotations

from typing import List, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from .play_view import FrameBridge, VideoWidget

THEME = {
    "bg_card": "#18222e",
    "border": "#273443",
    "accent": "#4aa3ff",
    "text_primary": "#e6edf3",
    "text_secondary": "#8b98a9",
    "text_muted": "#6b7787",
}


class PlaybackCell(QFrame):
    """单个回放格: 通道选择 + 视频画面 + 独立帧桥接。"""

    activated = Signal(int)
    channel_changed = Signal(int, int)
    double_clicked = Signal(int)

    def __init__(self, index: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.index = index
        self.player = None      # type: ignore[var-annotated]
        self.record = None      # type: ignore[var-annotated]

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QWidget()
        head.setStyleSheet(f"background-color: {THEME['bg_card']};")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(6, 2, 6, 2)
        hl.setSpacing(4)

        self.lbl_state = QLabel("空闲")
        self.lbl_state.setStyleSheet(
            f"color: {THEME['text_muted']}; font-size: 11px;")
        hl.addWidget(self.lbl_state)

        hl.addStretch(1)
        self.combo = QComboBox()
        self.combo.setMaximumWidth(150)
        self.combo.setToolTip("选择该画面播放的通道")
        hl.addWidget(self.combo)
        lay.addWidget(head)

        self.video = VideoWidget()
        self.video.setMinimumHeight(140)
        self.video.clear_view("空闲")
        # VideoWidget 是 QLabel, 必须显式转发点击事件到本格
        self.video.mousePressEvent = lambda _ev: self.activated.emit(self.index)
        self.video.mouseDoubleClickEvent = (
            lambda _ev: self.double_clicked.emit(self.index))
        lay.addWidget(self.video, 1)

        self.bridge = FrameBridge(self.video)
        self.combo.currentIndexChanged.connect(self._emit_channel)
        self.combo.currentIndexChanged.connect(self._sync_state_label)
        self.set_active(False)

    @property
    def channel(self) -> int:
        """当前选择的通道号, -1 表示未选择。"""
        data = self.combo.currentData()
        return -1 if data is None else int(data)

    @property
    def is_playing(self) -> bool:
        """本格是否正在播放 (在线回放的 MediaStream 或本地 DiskPlayer)。"""
        p = self.player
        if p is None:
            return False
        running = getattr(p, "is_running", None)
        if isinstance(running, bool):
            return running
        return True

    def _emit_channel(self, _idx: int) -> None:
        self.channel_changed.emit(self.index, self.channel)

    def _sync_state_label(self, _idx: int = 0) -> None:
        """未播放时让左上角状态跟随所选通道, 避免一直显示『空闲』。"""
        if self.player is None:
            chn = self.channel
            self.lbl_state.setText("空闲" if chn < 0 else f"CH{chn + 1:02d}")

    def set_channels(self, channels: List[int]) -> None:
        """重建通道下拉项。

        按通道数分配: 第 i 格默认绑定第 i 个通道; 通道数少于格数时,
        多出来的格子置为「空闲」(channel == -1), 避免同一个通道播两遍。
        """
        chans = list(channels)
        if not chans:
            chans = [0]
        self.combo.blockSignals(True)
        self.combo.clear()
        if self.index < len(chans):
            for ch in chans:
                self.combo.addItem(f"CH{ch + 1:02d}", ch)
            target = chans[self.index]
            self.combo.setCurrentIndex(chans.index(target))
        else:
            self.combo.addItem("空闲", -1)
        self.combo.blockSignals(False)
        self._sync_state_label()

    def set_active(self, active: bool) -> None:
        color = THEME["accent"] if active else THEME["border"]
        width = 2 if active else 1
        self.setStyleSheet(
            f"PlaybackCell {{ border: {width}px solid {color}; }}")

    def set_state_text(self, text: str) -> None:
        self.lbl_state.setText(text)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.activated.emit(self.index)
        super().mousePressEvent(event)


class PlaybackGrid(QWidget):
    """按通道数量自动分格的回放容器 (最多 8 格)。"""

    MAX_CELLS = 8

    cell_activated = Signal(int)
    channel_changed = Signal(int, int)
    cell_double_clicked = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(4)

        self.cells: List[PlaybackCell] = []
        for i in range(self.MAX_CELLS):
            cell = PlaybackCell(i, self)
            cell.activated.connect(self.set_active)
            cell.channel_changed.connect(self.channel_changed)
            cell.double_clicked.connect(self.cell_double_clicked)
            self.cells.append(cell)

        self._active = 0
        self._visible = 1
        self.set_layout(1)

    # ---- 布局与选中 ------------------------------------------------------
    @property
    def visible_count(self) -> int:
        return self._visible

    @property
    def active_index(self) -> int:
        return self._active

    @property
    def active_cell(self) -> PlaybackCell:
        return self.cells[self._active]

    def set_active(self, index: int) -> None:
        if 0 <= index < self.MAX_CELLS:
            self._active = index
            for cell in self.cells:
                cell.set_active(cell.index == index)
            self.cell_activated.emit(index)

    def set_layout(self, n: int) -> int:
        """按需切换 1 / 2 / 4 / 8 分格, 返回实际生效的格数。

        缩小时先停掉被隐藏格的流, 避免后台继续拉流浪费带宽。
        """
        n = next(size for size in (1, 2, 4, 8) if size >= min(n, self.MAX_CELLS))

        for i in range(n, self.MAX_CELLS):
            cell = self.cells[i]
            if cell.is_playing:
                try:
                    cell.player.stop()
                except Exception:
                    pass
                cell.player = None
                cell.bridge.invalidate()
                cell.video.clear_view("空闲")

        self._visible = n

        while self._grid.count():
            self._grid.takeAt(0)

        for i, cell in enumerate(self.cells):
            if i < n:
                cell.show()
            else:
                cell.hide()

        if n == 1:
            self._grid.addWidget(self.cells[0], 0, 0)
        elif n == 2:
            self._grid.addWidget(self.cells[0], 0, 0)
            self._grid.addWidget(self.cells[1], 0, 1)
        else:
            cols = n // 2
            for i in range(n):
                self._grid.addWidget(self.cells[i], i // cols, i % cols)

        if self._active >= n:
            self.set_active(0)
        else:
            self.set_active(self._active)
        return n

    def cells_in_use(self) -> List[PlaybackCell]:
        return self.cells[: self._visible]

    def set_channels(self, channels: List[int]) -> None:
        for cell in self.cells:
            cell.set_channels(channels)

    # ---- 批量操作 --------------------------------------------------------
    def clear_all(self, text: str) -> None:
        for cell in self.cells:
            # 先作废残留帧, 避免解码线程排队中的帧把清空的画面重新画出来
            cell.bridge.invalidate()
            cell.video.clear_view(text)
            cell.set_state_text("空闲")

    def stop_all(self) -> None:
        for cell in self.cells:
            if cell.player is not None:
                try:
                    cell.player.stop()
                except Exception:
                    pass
                cell.player = None
            cell.bridge.invalidate()

    def players(self):
        for cell in self.cells_in_use():
            if cell.player is not None and cell.player.is_running:
                yield cell
