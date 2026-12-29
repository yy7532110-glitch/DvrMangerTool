"""视频分格矩阵 (VideoGrid) —— 管理 1/2/4/8/16 格布局。

- 内部维护一组 VideoCell，按当前布局排列。
- 切换分格时保留已有 cell 实例（避免重建 MediaStream）。
- 提供 cell_clicked 信号供上层绑定通道。
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QWidget, QGridLayout, QSizePolicy,
    QApplication)

from .video_cell import VideoCell

# 预定义布局: (rows, cols)
_LAYOUTS: dict[int, Tuple[int, int]] = {
    1: (1, 1),
    2: (1, 2),
    4: (2, 2),
    8: (2, 4),
    9: (3, 3),
    16: (4, 4),
}

# 用户可选的分格选项（按界面按钮顺序）
LAYOUT_OPTIONS = [1, 2, 4, 9, 16]

# 布局网格的最大行列数 (16 格即 4x4), 用于重置残留的行列拉伸
_MAX_GRID_DIM = 4


class VideoGrid(QWidget):
    """多画面视频网格。

    Usage::
        grid = VideoGrid()
        grid.set_layout(4)          # 2x2
        grid.cell_clicked.connect(on_click)
    """

    # (cell, index) 当用户点击某个格子时发射
    cell_clicked = Signal(object, int)

    # (cell) 当用户双击某个格子时发射
    cell_double_clicked = Signal(object)

    # (cell) 当用户点击底部栏播放/停止按钮时发射
    cell_play_stop_requested = Signal(object)

    # (cell, bool_on) 当用户点击音频开关按钮时发射
    cell_audio_toggle_requested = Signal(object, bool)

    # (cell, global_pos) 当用户右键某个格子时发射
    cell_context_menu = Signal(object, object)

    # (n) 分格数发生变化时发射 (含自动分格), 供工具栏按钮同步选中态
    layout_changed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._layout = QGridLayout(self)
        self._layout.setSpacing(4)
        self._layout.setContentsMargins(4, 4, 4, 4)

        self._cells: List[VideoCell] = []
        self._order: List[int] = list(range(16))  # 各格子在网格里占用的顺序
        self._current_layout = 1      # 当前分格数
        self._max_cells = 16          # 预分配最大 16 个 cell
        self._selected_index = -1     # 当前选中的格索引
        self._manual_layout = False   # 用户是否手工指定过分格

        # 预创建所有 cell (最多 16 个)
        for i in range(self._max_cells):
            cell = VideoCell(index=i)
            cell.clicked.connect(self._on_cell_clicked)
            cell.double_clicked.connect(self._on_cell_double)
            cell.play_stop_requested.connect(self._on_cell_play_stop)
            cell.audio_toggle_requested.connect(self._on_cell_audio_toggle)
            cell.context_menu_requested.connect(self._on_cell_context_menu)
            self._cells.append(cell)
            cell.hide()  # 初始全部隐藏

        # 默认显示 4 分格
        self.set_layout(4)

    # ---- 公共 API --------------------------------------------------------
    @property
    def current_layout(self) -> int:
        return self._current_layout

    @property
    def selected_index(self) -> int:
        return self._selected_index

    @property
    def selected_cell(self) -> Optional[VideoCell]:
        if self.is_visible(self._selected_index):
            return self._cells[self._selected_index]
        return None

    @property
    def cells(self) -> List[VideoCell]:
        """返回当前可见的 cell 列表 (按网格实际排布顺序)。"""
        return [self._cells[i] for i in self._order[: self._current_layout]
                if not self._cells[i].isHidden()]

    @property
    def manual_layout(self) -> bool:
        return self._manual_layout

    def set_layout(self, n: int, manual: bool = False) -> None:
        """切换分格模式。支持: 1, 2, 4, 8, 9, 16。

        manual=True 表示用户手工点选, 之后不再被『按通道数自动分格』覆盖,
        直到全部预览停止或再次自动分格。
        """
        n = min(n, self._max_cells)
        if n not in _LAYOUTS:
            n = max(k for k in _LAYOUTS if k <= n) or 1
        if manual:
            self._manual_layout = True

        rows, cols = _LAYOUTS[n]

        # 正在播放的格子优先排到前排, 这样缩小分格时不会把在播画面挤出可见区
        playing = [c.index for c in self._cells if c.is_playing]
        idle = [c.index for c in self._cells if not c.is_playing]
        order = playing + idle
        visible = order[:n]
        hidden = order[n:]

        for idx in hidden:
            if self._cells[idx].is_playing:
                self._cells[idx].stop_preview()

        self._current_layout = n
        self._order = order + [i for i in range(self._max_cells)
                               if i not in order]

        # 码流切换或同格换台通常不改变排列, 避免整组控件隐藏再显示。
        if (self._layout.count() == len(visible)
                and all(self._layout.itemAt(i).widget() is self._cells[idx]
                        for i, idx in enumerate(visible))):
            if self._selected_index not in visible:
                self._select_cell(visible[0])
            self.layout_changed.emit(n)
            return

        # 清除旧布局
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget():
                item.widget().hide()

        # 按新排列放置可见 cell
        for slot, idx in enumerate(visible):
            cell = self._cells[idx]
            r, c = divmod(slot, cols)
            self._layout.addWidget(cell, r, c)
            cell.show()

        # 关键: 先清零全部行列拉伸, 再给当前行列设 1。
        # 否则从多格切到少格时, 旧布局残留的 stretch 会把空间继续分给
        # 已不存在格子的行/列, 表现为单画面只占左上角一小块而不铺满。
        for r in range(_MAX_GRID_DIM):
            self._layout.setRowStretch(r, 0)
        for c in range(_MAX_GRID_DIM):
            self._layout.setColumnStretch(c, 0)
        for r in range(rows):
            self._layout.setRowStretch(r, 1)
        for c in range(cols):
            self._layout.setColumnStretch(c, 1)

        # 隐藏超出部分
        for idx in hidden:
            self._cells[idx].hide()

        # 选中态若已不可见, 落到第一个可见格
        if self._selected_index not in visible:
            self._select_cell(visible[0] if visible else 0)

        self.layout_changed.emit(n)

    def auto_layout_for_playing(self) -> int:
        """按正在播放的通道数自动选择分格, 返回生效格数。

        1 路 → 单画面铺满; 2 路 → 二分屏; 3~4 路 → 四分格; 5~9 → 九分格;
        更多 → 十六分格。用户手工选过分格后不再自动覆盖。

        即使格数没变也会重排一次, 保证所有在播画面都在可见区内
        (否则可能出现"在播但看不见"的格子)。
        """
        if self._manual_layout:
            return self._current_layout
        count = sum(1 for c in self._cells if c.is_playing)
        if count <= 1:
            n = 1
        elif count == 2:
            n = 2
        elif count <= 4:
            n = 4
        elif count <= 9:
            n = 9
        else:
            n = 16
        self.set_layout(n)
        return self._current_layout

    def reset_manual_layout(self) -> None:
        """清除手工分格标记, 让自动分格重新生效。"""
        self._manual_layout = False

    def select_cell(self, index: int) -> None:
        """程序化选中某格。"""
        self._select_cell(index)

    def get_cell(self, index: int) -> Optional[VideoCell]:
        """按索引取格子 (可能暂未显示, 供启动预览后自动扩大分格用)。"""
        if 0 <= index < self._max_cells:
            return self._cells[index]
        return None

    def is_visible(self, index: int) -> bool:
        return index in self._order[: self._current_layout]

    def find_next_available_cell(self, start_from: int = -1) -> int:
        """查找本次预览该使用哪个格子。

        分两种模式:
          - 手工固定分格 (用户点过分格按钮): 只在当前可见格中找。
            格子占满时替换当前选中格 —— 单画面即『换台』(停掉旧通道播新通道),
            多画面即覆盖当前选中的那个画面。
          - 自动分格: 在全部格中找空位, 启动后按在播路数撑大布局。
        """
        if self._manual_layout:
            pool = list(self._order[: self._current_layout])
        else:
            pool = list(range(self._max_cells))
        if not pool:
            return 0

        if start_from not in pool:
            start_from = self._selected_index
        try:
            pos = pool.index(start_from)
        except ValueError:
            pos = -1

        # 选中格本身空闲时直接用它, 不必跳到下一格
        if pos >= 0 and not self._cells[pool[pos]].is_playing:
            return pool[pos]

        # 先找空位
        for i in range(pos + 1, len(pool)):
            if not self._cells[pool[i]].is_playing:
                return pool[i]
        for i in range(0, pos + 1):
            if not self._cells[pool[i]].is_playing:
                return pool[i]

        # 全部占满: 替换当前选中格 (单画面换台 / 多画面覆盖当前画面)
        if self._selected_index in pool:
            return self._selected_index
        return pool[(pos + 1) % len(pool)]

    def stop_all(self) -> None:
        """停止所有格子的预览。"""
        for cell in self._cells:
            cell.stop_preview()
        self._select_cell(-1)
        self._manual_layout = False

    def start_preview_on(self, index: int, device, chn: int,
                         stream_type: int = 0,
                         ffmpeg_path: str = None) -> bool:
        """在指定格子启动预览 (该格原有的流会先被停止)。返回是否成功。

        自动分格模式下, 成功后会按在播路数调整分格
        (1 路铺满 / 2 路二分屏 / 4 路四分格);
        用户手工固定分格时保持其设置, 不会把布局撑大。
        """
        if self._manual_layout and not self.is_visible(index):
            # 手工固定分格时不允许撑大布局, 改为落在当前可见格中
            fallback = self._selected_index
            if not self.is_visible(fallback):
                fallback = self._order[0] if self._order else 0
            index = fallback

        cell = self.get_cell(index)
        if not cell or not device:
            return False
        try:
            cell.start_preview(device, chn, stream_type, ffmpeg_path)
            self._select_cell(index)
            if not self._manual_layout:
                self.auto_layout_for_playing()
            return True
        except Exception:
            return False

    # ---- 内部 ------------------------------------------------------------
    def _on_cell_clicked(self, cell: VideoCell) -> None:
        self._select_cell(cell.index)
        self.cell_clicked.emit(cell, cell.index)

    def _on_cell_double(self, cell: VideoCell) -> None:
        self._select_cell(cell.index)
        self.cell_double_clicked.emit(cell)

    def _on_cell_play_stop(self, cell: VideoCell) -> None:
        self._select_cell(cell.index)
        self.cell_play_stop_requested.emit(cell)

    def _on_cell_audio_toggle(self, cell: VideoCell, on: bool) -> None:
        self._select_cell(cell.index)
        self.cell_audio_toggle_requested.emit(cell, on)

    def _on_cell_context_menu(self, cell: VideoCell, global_pos) -> None:
        self._select_cell(cell.index)
        self.cell_context_menu.emit(cell, global_pos)

    def _select_cell(self, index: int) -> None:
        # 取消旧选中
        old = self._selected_index
        if old == index:
            return
        if 0 <= old < len(self._cells):
            self._cells[old].select(False)
        # 新选中
        self._selected_index = index
        if 0 <= index < len(self._cells):
            self._cells[index].select(True)
