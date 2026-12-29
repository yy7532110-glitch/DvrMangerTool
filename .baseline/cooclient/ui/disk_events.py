import math
from datetime import datetime, timezone

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QLabel,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import diskread


class Track(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(160, 90)
        self.points = []
        self.marks = set()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor('#07111f'))
        painter.setPen(QColor('#a5b4c8'))
        if not self.points:
            painter.drawText(self.rect(), Qt.AlignCenter, '暂无有效 GPS 定位')
            return
        painter.drawText(8, 17, '北 ↑')
        west, south = min(pt.longitude for pt in self.points), min(pt.latitude for pt in self.points)
        east, north = max(pt.longitude for pt in self.points), max(pt.latitude for pt in self.points)
        ratio = math.cos(math.radians((north + south) / 2))
        scale = min((self.width() - 32) / max((east - west) * ratio, 1e-6),
                    (self.height() - 44) / max(north - south, 1e-6))
        line = QPolygonF([QPointF(self.width()/2 + (pt.longitude - (west + east)/2) * ratio * scale,
                                  self.height()/2 + ((north + south)/2 - pt.latitude) * scale)
                          for pt in self.points])
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor('#46ccbb'), 2))
        painter.drawPolyline(line)
        painter.setPen(QPen(QColor('#ff615c'), 3))
        for index in self.marks:
            painter.drawEllipse(line[index], 7, 7)
        painter.setBrush(QColor('#facc15'))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(line.last(), 4, 4)


class DiskEvents(QWidget):
    seek = Signal(int)

    def __init__(self, video):
        super().__init__()
        self.badge = QLabel(video)
        self.badge.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.badge.setStyleSheet('background:#b91c1c;color:white;padding:3px;')
        self.badge.move(6, 6)
        self.filter = QComboBox()
        self.filter.addItem('全部报警', 0)
        for mask, name in diskread.ALARM_TYPE_BITS:
            self.filter.addItem(name, mask)
        self.filter.currentIndexChanged.connect(self._filter_rows)
        self.info = QLabel()
        self.info.setWordWrap(True)
        header = QHBoxLayout()
        header.addWidget(self.filter)
        header.addWidget(self.info, 1)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['时间', '通道', '报警类型', '状态', '持续'])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._jump)
        self.starts = set()
        self.table.setToolTip('双击定位至报警前 5 秒，物理块直读不支持跳转')
        self.track = Track()
        self.track.setToolTip('离线轨迹：黄色为当前位置，红圈为报警开始前 5 秒内最近的定位')
        body = QHBoxLayout()
        body.addWidget(self.table, 3)
        body.addWidget(self.track, 2)
        layout = QVBoxLayout(self)
        layout.addLayout(header)
        layout.addLayout(body, 1)
        self.reset()

    def reset(self, record=None):
        self.record = record
        self.active = {}
        self.starts.clear()
        self.last_fix = None
        self.track.points.clear()
        self.track.marks.clear()
        self.track.update()
        self.table.setRowCount(0)
        self.info.setText('等待 GPS 数据')
        self.badge.hide()

    def _filter_rows(self):
        for row in range(self.table.rowCount()):
            self._filter_row(row)

    def _filter_row(self, row):
        mask = self.filter.currentData()
        bits = int(self.table.item(row, 2).data(Qt.UserRole))
        self.table.setRowHidden(row, bool(mask and not (bits & mask)))

    def _jump(self, row, column):
        if self.record:
            self.seek.emit(max(self.record.start_time, self.table.item(row, 0).data(Qt.UserRole) - 5))

    def ingest(self, stamp, channel, item):
        if isinstance(item, diskread.GpsFix):
            self.last_fix = stamp
            self.track.points.append(item)
            self.track.update()
            self.info.setText(f'经度 {item.longitude:.6f}   纬度 {item.latitude:.6f}   '
                              f'{item.speed:.2f} km/h   航向 {item.heading:.1f}°   '
                              f'海拔 {item.altitude} m   卫星 {item.satellites}')
            return
        key = (channel, item.mask, item.special)
        if item.started and key in self.active:
            return
        if not item.started and key in self.active:
            row, start = self.active.pop(key)
            self.table.item(row, 3).setText('已结束')
            if stamp >= start:
                self.table.item(row, 4).setText(f'{stamp - start:.2f} s')
        else:
            row = self.table.rowCount()
            self.table.insertRow(row)
            clock = (datetime.fromtimestamp(stamp, timezone.utc).strftime('%H:%M:%S')
                     if self.record else f'+{stamp:.1f} s')
            name = ('特殊 · ' if item.special else '') + diskread.format_alarm_type(item.mask)
            values = [clock, f'CH{channel + 1:02d}', name, '开始' if item.started else '仅结束', '未配对']
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
            self.table.item(row, 0).setData(Qt.UserRole, int(stamp))
            self.table.item(row, 2).setData(Qt.UserRole, str(item.mask))
            self.table.item(row, 2).setToolTip(f'0x{item.mask:X} · 附加数据 {len(item.extra)} 字节')
            self._filter_row(row)
            if item.started:
                self.active[key] = (row, stamp)
                if self.record:
                    self.starts.add(int(stamp))
                if self.last_fix is not None and 0 <= stamp - self.last_fix <= 5:
                    self.track.marks.add(len(self.track.points) - 1)
                    self.track.update()
        self.badge.setText(' / '.join(diskread.format_alarm_type(key[1]) for key in self.active))
        self.badge.adjustSize()
        self.badge.setVisible(bool(self.active))
