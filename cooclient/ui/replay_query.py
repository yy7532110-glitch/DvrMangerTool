"""On-demand date, block and directory queries."""

import calendar
import threading

from PySide6.QtCore import QDate, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyledItemDelegate,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from .. import diskread
from ..platform_util import relaunch_as_admin
from .recordings import Clip, duration, group_rows, read_folder, wall
from .replay_widgets import box, button, icon, label, panel


class Calendar(QCalendarWidget):
    def __init__(self):
        super().__init__()
        self.days = set()
        self.chosen = None
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.setFirstDayOfWeek(Qt.Monday)
        header = QTextCharFormat()
        header.setForeground(QColor("#8b98a9"))
        for day in (
            Qt.Monday,
            Qt.Tuesday,
            Qt.Wednesday,
            Qt.Thursday,
            Qt.Friday,
            Qt.Saturday,
            Qt.Sunday,
        ):
            self.setWeekdayTextFormat(day, header)
        self.setDateRange(QDate(1990, 1, 1), QDate(2099, 12, 31))
        self.setFixedHeight(226)
        self.setStyleSheet(
            "QCalendarWidget QWidget {background:#111720} QCalendarWidget QToolButton {background:#1b232e;padding:0 4px}"
        )
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def paintCell(self, p, rect, date):
        if date.month() != self.monthShown():
            return
        p.save()
        p.fillRect(rect, QColor("#111720"))
        p.setRenderHint(QPainter.Antialiasing)
        selected = date.toPython() == self.chosen
        marked = date.toPython() in self.days
        if selected:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2f8ae6"))
            p.drawRoundedRect(rect.adjusted(2, 1, -2, -1), 6, 6)
        p.setPen(QColor("#e6edf3" if selected or marked else "#51687f"))
        p.drawText(rect.adjusted(0, 0, 0, -3), Qt.AlignCenter, str(date.day()))
        if marked:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#3fb950"))
            p.drawEllipse(rect.center().x() - 2, rect.bottom() - 6, 5, 5)
        p.restore()


class RowPainter(QStyledItemDelegate):
    def sizeHint(self, opt, index):
        return QSize(40, 36 if index.parent().isValid() else 42)

    def paint(self, p, opt, index):
        tree = self.parent()
        item = tree.itemFromIndex(index)
        clips = item.clips
        child = item.parent() is not None
        n = sum(c in tree.checked for c in clips)
        r = opt.rect
        col = index.column()
        p.save()
        p.setClipRect(r)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(r, QColor("#22303f" if n else "#111720" if child else "#121821"))
        p.setPen(QColor("#1f2935"))
        p.drawLine(r.bottomLeft(), r.bottomRight())

        def badge(rect, text, fg, bg, border=None, radius=6):
            p.setPen(QPen(QColor(border), 1) if border else Qt.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(rect, radius, radius)
            p.setPen(QColor(fg))
            p.drawText(rect, Qt.AlignCenter, text)

        if col == 0:
            if n:
                p.fillRect(r.x(), r.y(), 3 if child else 2, r.height(), QColor("#4aa3ff"))
            badge(
                QRectF(r.center().x() - 7, r.center().y() - 7, 15, 15),
                ("✓" if n == len(clips) else "−") if n else "",
                "#ffffff",
                "#2f8ae6" if n else "#161e28",
                "#4aa3ff" if n else "#51687f",
                4,
            )
        elif col == 6:
            for i, c in enumerate(clips):
                rect = QRectF(r.x() + i * 45 + 2, r.center().y() - 11, 42, 22)
                active = c in tree.checked
                if child:
                    p.fillRect(
                        rect.x(),
                        rect.y() + 3,
                        3,
                        16,
                        QColor(("#66baff", "#3fb950", "#e3b341", "#b48cff")[(c.channel - 1) % 4]),
                    )
                    p.setPen(QColor("#e6edf3"))
                    p.drawText(rect, Qt.AlignCenter, f"CH{c.channel}")
                else:
                    badge(
                        rect,
                        f"CH{c.channel}",
                        "#d6edff" if active else "#8b98a9",
                        "#263e57" if active else "#1f2935",
                        "#4aa3ff" if active else None,
                        11,
                    )
        else:
            text = item.text(col)
            if col in (3, 4, 5, 9, 10):
                p.setFont(QFont("Consolas", 9))
            if col == 2 and item.childCount():
                text = "▾" if item.isExpanded() else "▸"
            if col == 7 and text != "普通":
                alarm = text.startswith("报警")
                text = p.fontMetrics().elidedText(text, Qt.ElideRight, r.width() - 8)
                badge(
                    QRectF(r.x() + 2, r.center().y() - 11, r.width() - 4, 22),
                    text,
                    "#ff8a96" if alarm else "#e3b341",
                    "#38232e" if alarm else "#332e21",
                )
            else:
                p.setPen(
                    QColor(
                        "#e3b341"
                        if col == 8 and "不完整" in text
                        else "#8b98a9"
                        if col in (1, 7, 8, 10)
                        else "#e6edf3"
                    )
                )
                p.drawText(
                    r.adjusted(2, 0, -2, 0),
                    Qt.AlignCenter,
                    p.fontMetrics().elidedText(text, Qt.ElideMiddle, r.width() - 4),
                )
        p.restore()


class Results(QTreeWidget):
    changed = Signal()
    play = Signal(list)

    def __init__(self):
        super().__init__()
        self.checked = set()
        self.before = None
        self.setColumnCount(11)
        self.setHeaderLabels(
            [
                "",
                "序号",
                "",
                "开始时间",
                "结束时间",
                "时长",
                "通道",
                "类型 / 报警",
                "状态",
                "大小(MB)",
                "文件名 / 文件数",
            ]
        )
        self.header().setDefaultAlignment(Qt.AlignCenter)
        self.header().setMinimumSectionSize(20)
        self.header().setFixedHeight(36)
        self.setRootIsDecorated(False)
        self.setIndentation(0)
        self.setSelectionMode(self.SelectionMode.NoSelection)
        self.setExpandsOnDoubleClick(False)
        self.setHorizontalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.setItemDelegate(RowPainter(self))
        for i, w in enumerate([34, 38, 24, 75, 75, 72, 184, 114, 70, 70, 125]):
            self.setColumnWidth(i, w)
        self.all = QCheckBox(self.header().viewport())
        self.all.resize(20, 24)
        self.all.move(10, 6)
        self.header().sectionResized.connect(self.move_check)
        self.horizontalScrollBar().valueChanged.connect(self.move_check)
        self.all.clicked.connect(self.toggle_all)
        self.rows = []

    def move_check(self, *_):
        self.all.move(self.columnViewportPosition(0) + 10, 6)

    def toggle_all(self):
        self.checked = set() if len(self.checked) == len(self.rows) else set(self.rows)
        self.sync()

    def sync(self):
        self.all.setEnabled(bool(self.rows))
        self.all.setCheckState(
            Qt.Unchecked
            if not self.checked
            else Qt.Checked
            if len(self.checked) == len(self.rows)
            else Qt.PartiallyChecked
        )
        self.viewport().update()
        self.changed.emit()

    def fill(self, rows):
        opened = {
            item.key
            for i in range(self.topLevelItemCount())
            if (item := self.topLevelItem(i)).isExpanded()
        }
        self.clear()
        self.before = None
        self.rows = rows
        self.checked.intersection_update(rows)
        groups = group_rows(rows)
        self.setColumnWidth(6, max(184, 4 + 45 * max((len(g.clips) for g in groups), default=0)))

        def add(parent, clips, start, end, num):
            alarms = list(dict.fromkeys(a for c in clips for a in c.alarm.split("/") if a))
            kind = "手动" if any(c.manual for c in clips) else "普通"
            if alarms:
                kind = (
                    "报警·"
                    + alarms[0].removesuffix("报警")
                    + (f"(+{len(alarms) - 1})" if len(alarms) > 1 else "")
                )
            bad = any(c.bad for c in clips)
            size = sum(c.size for c in clips)
            name = clips[0].name if len(clips) == 1 else f"共 {len(clips)} 个文件"
            item = QTreeWidgetItem(
                parent,
                [
                    "",
                    num,
                    "",
                    wall(start),
                    wall(end),
                    duration(end - start),
                    "",
                    kind,
                    ("含不完整" if len(clips) > 1 else "不完整") if bad else "完整",
                    f"{size / 1048576:.1f}" if size else "—",
                    name,
                ],
            )
            if any(c.remote for c in clips):
                item.setText(8, "—")
                if any(not c.length for c in clips):
                    item.setText(4, "—")
                    item.setText(5, "—")
            item.clips = clips
            item.key = start
            for i, ts in ((3, start), (4, end)):
                item.setToolTip(i, wall(ts, "%Y-%m-%d %H:%M:%S"))
            item.setToolTip(7, " / ".join(alarms))
            item.setToolTip(10, name)
            return item

        for i, g in enumerate(groups, 1):
            item = add(self, g.clips, g.start, g.end, str(i))
            if len(g.clips) > 1:
                for c in g.clips:
                    add(item, [c], c.start, c.end, "")
                item.setExpanded(g.start in opened)
        self.sync()

    def hit(self, e):
        pos = e.position().toPoint()
        item = self.itemAt(pos)
        if item is None:
            return None, []
        col = self.columnAt(pos.x())
        if col == 2 and item.childCount():
            return item, []
        if col == 6:
            index = (pos.x() - self.columnViewportPosition(6)) // 45
            if 0 <= index < len(item.clips):
                return item, [item.clips[index]]
        return item, item.clips

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        item, clips = self.hit(e)
        if item is None:
            return
        if not clips:
            item.setExpanded(not item.isExpanded())
            return
        self.before = (item, self.checked.copy())
        if self.checked.issuperset(clips):
            self.checked.difference_update(clips)
        else:
            self.checked.update(clips)
        self.sync()

    def mouseDoubleClickEvent(self, e):
        item, clips = self.hit(e)
        if not clips:
            return
        if self.before and self.before[0] is item:
            self.checked = self.before[1]
            self.sync()
        self.play.emit([c for c in clips if c in self.checked] or clips)


class Query(QWidget):
    play = Signal(list)
    export = Signal(list)
    status = Signal(str)
    result = Signal(object, str, object)

    def __init__(self):
        super().__init__()
        self.cancel = threading.Event()
        self.date_token = None
        self.mode = None
        self.folder = ""
        self.rows = []
        self.context = ""
        self.scanning = False
        self.result.connect(self.receive)
        root = box(self)
        self.side = panel(root, style="deep")
        self.modes = {}
        for key, text in [
            ("calendar", "录像盘日历搜索"),
            ("blocks", "录像盘顺序搜索"),
            ("folder", "选择文件夹"),
        ]:
            b = button(self.side, text, lambda _, k=key: self.select(k), "mode", key)
            b.setCheckable(True)
            self.modes[key] = b
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.side.addWidget(self.progress)
        self.progress.hide()
        self.detail = label(self.side, "", "mut")
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet("color:#3fb950")
        self.stack = QStackedWidget()
        self.side.addWidget(self.stack, 1)
        intro = QWidget()
        self.stack.addWidget(intro)
        hints = panel(box(intro, True), style="low", pad=12, gap=10)
        for title, desc in [
            ("录像盘日历搜索", "先查有录像的日期，再点选某天读取录像。"),
            ("录像盘顺序搜索", "按存储顺序扫描录像块，点击编号读取明细。"),
            ("选择文件夹", "打开已复制到电脑的 AVI / MP4 文件。"),
        ]:
            label(hints, title)
            label(hints, desc, "mut").setWordWrap(True)
        hints.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        form = QWidget()
        scroll.setWidget(form)
        self.stack.addWidget(scroll)
        self.conditions = conditions = box(form, True)
        self.cal = Calendar()
        conditions.addWidget(self.cal)
        self.cal.clicked.connect(lambda d: self.day(d.toPython()))
        self.cal.currentPageChanged.connect(
            lambda *_: self.select("calendar") if self.mode == "calendar" else None
        )
        label(conditions, "筛选条件", "heading")
        self.filters = []
        for name, choices in [
            ("通道", ["全部"] + [f"CH{i}" for i in range(1, 5)]),
            ("录像类型", ["全部", "普通", "报警", "手动"]),
            (
                "报警细分",
                ["不限", "急刹", "碰撞", "超速"]
                + [x for _, x in diskread.ALARM_TYPE_BITS if x not in ("碰撞报警", "超速报警")],
            ),
        ]:
            row = box()
            conditions.addLayout(row)
            label(row, name).setFixedWidth(65)
            combo = QComboBox()
            combo.addItems(choices)
            self.filters.append(combo)
            row.addWidget(combo, 1)
            combo.currentIndexChanged.connect(self.filter)
        self.filters[2].setEnabled(False)
        conditions.addStretch()
        self.blocks = QListWidget()
        self.blocks.setUniformItemSizes(True)
        self.block_index = -1
        self.stack.addWidget(self.blocks)
        self.blocks.itemClicked.connect(lambda item: self.load_blocks(self.blocks.row(item)))
        folder = QWidget()
        self.stack.addWidget(folder)
        f = box(folder, True)
        self.path = label(f, "未选择文件夹", "mut")
        self.path.setWordWrap(True)
        self.pick = button(f, "选择…", self.choose_folder)
        f.addStretch()
        right = panel(root, pad=0, gap=0, stretch=1)
        tools = panel(right, False, 10, 6, "low")
        self.stats = label(tools, "尚未选择检索方式", "", 1)
        self.hint = label(tools, "请先选择录像", "mut")
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索文件名 / 时间段 …")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(169)
        tools.addWidget(self.search)
        self.search.textChanged.connect(self.filter)
        self.play_btn = button(
            tools, "播放", lambda: self.play.emit(self.selection()), "primary", "play"
        )
        self.export_btn = button(
            tools, "导出", lambda: self.export.emit(self.selection()), image="export"
        )
        self.tree = Results()
        right.addWidget(self.tree)
        self.tree.changed.connect(self.summary)
        self.tree.play.connect(self.play)
        self.overview = QListWidget()
        self.overview.setUniformItemSizes(True)
        self.overview.itemClicked.connect(
            lambda item: self.load_blocks(self.overview.row(item) + 1)
        )
        right.addWidget(self.overview, 1)
        self.empty = QWidget()
        right.addWidget(self.empty, 1)
        empty = box(self.empty, True, 16, 12)
        empty.addStretch()
        mark = label(empty)
        mark.setPixmap(icon("search", "#51687f").pixmap(50, 50))
        self.title = label(empty, "", "heading")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(260)
        empty.addWidget(self.bar, 0, Qt.AlignCenter)
        self.note = label(empty, "", "mut")
        for w in (mark, self.title, self.note):
            w.setAlignment(Qt.AlignCenter)
            w.setWordWrap(True)
        self.chips = QGridLayout()
        empty.addLayout(self.chips)
        empty.addStretch()
        self.foot = label(right, "", "mut")
        self.foot.setFixedHeight(34)
        self.foot.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.tree.fill([])
        self.message("尚未搜索录像", "从左侧选择一种检索方式，开始查找录像", "尚未选择检索方式")

    def resizeEvent(self, e):
        self.side.parentWidget().setFixedWidth(272 if self.width() <= 1220 else 300)
        self.hint.setVisible(self.width() > 1230)

    def selection(self):
        return [c for c in self.tree.rows if c in self.tree.checked]

    def summary(self):
        n = len(self.tree.checked)
        total = len(self.tree.rows)
        groups = self.tree.topLevelItemCount()
        self.play_btn.setEnabled(n > 0)
        self.export_btn.setEnabled(n > 0)
        self.hint.setText(f"已选 {n} 条，按相同时段同步回放" if n else "请先选择录像")
        self.stats.setText(f"共 {total} 条 · {groups} 个时段 · 已选 {n} 条 · {self.context}")
        self.stats.setToolTip(self.stats.text())
        self.foot.setText(
            f"   {groups} 个时段 / 共 {total} 条录像     同一起始时间的多通道已合并为时段 · 单击行勾选整组，点通道徽标单独勾选"
        )

    def message(self, title, note, stats, dates=False, busy=False):
        self.title.setText(title)
        self.note.setText(note)
        self.stats.setText(stats)
        self.stats.setToolTip(stats)
        self.foot.setText(
            "   仅扫描录像日期 / 点击具体日期后才读取当天录像文件" if dates or busy else ""
        )
        self.overview.hide()
        self.empty.show()
        self.tree.hide()
        self.bar.setVisible(busy)
        while self.chips.count():
            self.chips.takeAt(0).widget().deleteLater()
        if dates:
            across_years = len({d.year for d in self.cal.days}) > 1
            for i, d in enumerate(sorted(self.cal.days)):
                stamp = d.strftime("%Y-%m-%d" if across_years else "%m-%d")
                b = QPushButton(f"{stamp} 周{'一二三四五六日'[d.weekday()]}")
                b.setObjectName("chip")
                b.clicked.connect(lambda _, day=d: self.day(day))
                self.chips.addWidget(b, i // 6, i % 6)

    def filter(self, *_):
        ch, kind, alarm = self.filters
        alarm.setEnabled(kind.currentText() == "报警")
        if not self.overview.isHidden():
            keyword = self.search.text().strip().casefold()
            for i in range(self.overview.count()):
                self.overview.item(i).setHidden(
                    keyword not in self.overview.item(i).text().casefold()
                )
        if not self.rows:
            return
        q = self.search.text().strip().casefold()
        rows = []
        for c in self.rows:
            if self.mode == "calendar":
                if ch.currentIndex() and ch.currentText() != f"CH{c.channel}":
                    continue
                if kind.currentIndex() and kind.currentText() != c.kind:
                    continue
                if (
                    alarm.isEnabled()
                    and alarm.currentIndex()
                    and alarm.currentText() not in c.alarm.split("/")
                ):
                    continue
            if c.matches(q):
                rows.append(c)
        self.tree.fill(rows)
        if rows:
            self.tree.show()
            self.empty.hide()
        else:
            self.message(
                "没有符合搜索关键字的录像" if q else "没有符合条件的录像",
                "试试更换关键字或清空搜索" if q else "试试调整筛选条件",
                self.context,
            )

    def select(self, mode):
        if mode == "blocks" and self.scanning:
            return
        if mode != self.mode:
            self.search.clear()
        if self.date_token:
            self.date_token.set()
        self.date_token = None
        self.mode = mode
        self.scanning = mode == "blocks"
        for k, b in self.modes.items():
            b.setChecked(k == mode)
            b.setEnabled(not (self.scanning and k == "blocks"))
        self.stack.setCurrentIndex(list(self.modes).index(mode) + 1)
        self.detail.clear()
        self.progress.setVisible(mode != "folder")
        self.progress.setValue(0)
        self.bar.setValue(0)
        if mode == "folder":
            self.reset()
            self.folder = ""
            self.path.setText("未选择文件夹")
            self.pick.setText("选择…")
            self.message("尚未选择文件夹", "点击左侧「选择…」打开录像目录", "未选择文件夹")
        elif mode == "calendar":
            self.cal.days = set()
            self.cal.chosen = None
            self.cal.updateCells()
            self.month = (self.cal.yearShown(), self.cal.monthShown())
            self.month_text = "%d 年 %02d 月" % self.month
            self.detail.setText("正在扫描日期…")
            self.launch("dates", self.month)
            self.date_token = self.cancel
        else:
            self.blocks.clear()
            self.overview.clear()
            self.units = []
            self.launch("units", None)

    def reset(self):
        self.cancel.set()
        self.cancel = threading.Event()
        self.rows = []
        self.tree.fill([])

    def day(self, day):
        if self.cancel is self.date_token:
            self.cancel = threading.Event()
        self.cal.chosen = day
        self.cal.updateCells()
        self.progress.hide()
        self.context = str(day)
        self.launch("day", day)

    def choose_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择录像文件夹", self.folder)
        if path:
            self.load_folder(path)

    def load_folder(self, path):
        self.folder = path
        self.path.setText(path)
        self.path.setToolTip(path)
        self.pick.setText("更换…")
        self.context = path
        self.launch("folder", path)

    def load_blocks(self, index):
        if index < 0:
            return
        self.scanning = False
        self.modes["blocks"].setEnabled(True)
        self.block_index = index
        self.blocks.setCurrentRow(index)
        self.context = (
            "全部录像块" if index == 0 else f"录像块 #{self.units[index - 1][1].unit_id:02}"
        )
        self.launch("block", self.units[:] if index == 0 else [self.units[index - 1]])

    def launch(self, action, arg):
        self.reset()
        if action == "dates":
            self.message(
                "正在扫描 " + self.month_text + " 有录像的日期…",
                "只读取日期，不读取具体录像文件",
                "正在搜索日期 · " + self.month_text,
                busy=True,
            )
        else:
            text = "正在扫描录像块…" if action == "units" else "正在读取" + self.context + "明细…"
            self.message(text, "", text)
        threading.Thread(target=self.work, args=(self.cancel, action, arg), daemon=True).start()

    def work(self, token, action, arg):
        def send(key, data):
            if not token.is_set():
                self.result.emit(token, key, data)

        try:
            if action == "folder":
                send("rows", list(read_folder(arg, token)))
                return
            if action == "block":
                rows = []
                for part, u in arg:
                    if token.is_set():
                        return
                    rows.extend(Clip.disk(part, r) for r in diskread.list_records(part, u.unit_id))
                send("rows", rows)
                return
            parts = diskread.list_partitions()
            if not parts:
                raise RuntimeError("未发现录像分区，请检查录像盘连接和读取权限")
            send("parts", len(parts))
            dates = set()
            rows = []
            units = []
            for part in range(len(parts)):
                if token.is_set():
                    return
                if action == "dates":
                    dates.update(d for d in diskread.list_dates(part) if (d.year, d.month) == arg)
                    send("dates", (dates.copy(), int(100 * (part + 1) / len(parts))))
                elif action == "day":
                    start = calendar.timegm(arg.timetuple())
                    rows.extend(
                        Clip.disk(part, r)
                        for r in diskread.search_records(part, start, start + 86399)
                        if r.end_time > start
                    )
                else:
                    units.extend((part, u) for u in diskread.list_units(part, include_bad=True))
            if action == "day":
                send("rows", rows)
            if action == "units":
                units.sort(key=lambda pair: (pair[0], pair[1].unit_time))
                # Unit indexes have start times only. The next boundary is provisional.
                batches = []
                for i, (part, u) in enumerate(units):
                    if token.is_set():
                        return
                    nxt = units[i + 1] if i + 1 < len(units) else None
                    end = "≈" + wall(nxt[1].unit_time) if nxt and nxt[0] == part else "—"
                    batches.append(
                        f"#{u.unit_id:02}    {wall(u.unit_time, '%m-%d %H:%M:%S')} – {end}"
                    )
                    if (i + 1) * 4 // len(units) > i * 4 // len(units):
                        send("units", (units[: i + 1], (i + 1) * 4 // len(units) * 25, batches))
                        batches = []
                if not units:
                    send("units", ([], 100, []))
        except Exception as ex:
            send("error", ex)

    def receive(self, token, key, data):
        if token.is_set():
            return
        if token is not self.cancel:
            if token is self.date_token and key == "dates":
                marked, _ = data
                if self.cal.chosen:
                    marked.discard(self.cal.chosen)
                self.cal.days.update(marked)
                self.cal.updateCells()
                self.detail.setText(f"● 有录像 {len(self.cal.days)} 天")
            return
        if key == "error":
            self.scanning = False
            self.modes["blocks"].setEnabled(True)
            self.progress.hide()
            self.detail.clear()
            self.message("检索失败", str(data), "检索失败")
            self.status.emit(str(data))
            if isinstance(data, diskread.RawDiskPermissionError):
                if (
                    QMessageBox.question(
                        self, "需要管理员权限", "读取录像盘需要管理员权限。以管理员身份重新启动？"
                    )
                    == QMessageBox.Yes
                ):
                    if relaunch_as_admin(["--disk-tab"]):
                        QApplication.quit()
        elif key == "parts":
            self.status.emit(f"已检测到 {data} 个录像分区")
            self.progress.setValue(5)
            self.bar.setValue(5)
        elif key == "dates":
            self.cal.days, pct = data
            self.cal.updateCells()
            self.progress.setValue(pct)
            self.bar.setValue(pct)
            self.title.setText(f"正在扫描 {self.month_text} 有录像的日期… {pct}%")
            n = len(self.cal.days)
            self.detail.setText(
                f"正在扫描日期 · {pct}%" if pct < 100 else f"● 有录像 {n} 天 / 已扫描日期"
            )
            if pct == 100:
                self.message(
                    self.month_text + (f" · {n} 天有录像" if n else " 没有录像"),
                    "选择日期查看当天录像" if n else "试试切换上一个月 / 下一个月",
                    f"{n} 天有录像 · 请选择日期",
                    True,
                )
        elif key == "units":
            self.units, pct, batch = data
            self.scanning = pct < 100
            self.modes["blocks"].setEnabled(not self.scanning)
            self.progress.setValue(pct)
            self.detail.setText(f"扫描进度 {pct}% · {len(self.units)} 个录像块")
            if not self.blocks.count():
                self.blocks.addItem("全部录像块")
            self.blocks.addItems(batch)
            self.overview.addItems(batch)
            if self.units:
                self.empty.hide()
                self.overview.show()
                self.stats.setText(self.detail.text() + " · 点击录像块读取明细")
                self.foot.setText("   ≈ 表示下一块的起始边界，读取明细后显示实际结束时间")
                self.filter()
            else:
                self.message("没有录像块", "请检查录像盘", self.detail.text())
        elif key == "rows":
            self.rows = data
            if self.mode == "blocks" and self.block_index > 0 and data:
                part, u = self.units[self.block_index - 1]
                begin = min(c.start for c in data)
                end = max(c.end for c in data)
                self.blocks.item(self.block_index).setText(
                    f"#{u.unit_id:02}    {wall(begin, '%m-%d %H:%M:%S')} – {wall(end)}"
                )
            if self.mode == "calendar":
                (self.cal.days.add if data else self.cal.days.discard)(self.cal.chosen)
                self.cal.updateCells()
                self.detail.setText(f"● 有录像 {len(self.cal.days)} 天")
                for ch in sorted({c.channel for c in data}):
                    if self.filters[0].findText(f"CH{ch}") < 0:
                        self.filters[0].addItem(f"CH{ch}")
            if data:
                self.filter()
            elif self.mode == "folder":
                self.message("该文件夹中没有可用的 AVI / MP4 录像文件", self.folder, self.folder)
            else:
                self.message(
                    self.context + " 没有录像",
                    "本月有录像的日期（点击切换）" if self.mode == "calendar" else "",
                    self.context,
                    self.mode == "calendar",
                )
