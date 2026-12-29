"""Remote calendar query using the same filters, tree and selection as local replay."""
import calendar
import datetime as dt
import threading

from PySide6.QtCore import QSignalBlocker, Signal
from PySide6.QtWidgets import QComboBox, QDateTimeEdit, QScrollArea, QWidget

from ..device import query_files, query_files_all
from ..network_replay import NetworkSource
from .recordings import Clip
from .replay_query import Query
from .replay_widgets import box, button

# The device stores a wall clock encoded as epoch seconds, matching wall().
def device_stamp(value):
    return calendar.timegm(value.timetuple())


def online_clips(device, files):
    rows = []
    seen = set()
    for f in files:
        start = int(f.get("date") or 0)
        length = max(0, int(f.get("time") or 0))
        channel = int(f.get("chn") or 0) + 1
        path = f.get("name", "")
        key = (path, start, channel)
        if not path or key in seen:
            continue
        seen.add(key)
        size = max(0, int(f.get("size") or 0))
        source = NetworkSource(device.ip, device.port, path, start, channel, size,
                               length, device.devid or "")
        alarm = int(f.get("alarmtype") or 0)
        rows.append(Clip(path.replace(chr(92), "/").split("/")[-1], start, start + length,
                         channel, size, alarm=str(alarm) if alarm else "", remote=source))
    return rows


class OnlineQuery(Query):
    scan = Signal()
    add_device = Signal()

    def __init__(self, cache):
        super().__init__()
        self.cache = cache
        for b in self.modes.values():
            b.hide()
        self.mode = "calendar"
        self.stack.setCurrentIndex(1)
        # A custom range may contain several months of date buttons.
        self.date_view = QScrollArea()
        self.date_view.setWidgetResizable(True)
        self.date_view.setFrameShape(QScrollArea.NoFrame)
        layout = self.empty.parentWidget().layout()
        layout.replaceWidget(self.empty, self.date_view)
        self.date_view.setWidget(self.empty)
        self.empty = self.date_view
        self.controls = QWidget()
        top = box(self.controls, True)
        self.side.insertWidget(0, self.controls)
        self.btn_scan = button(top, "搜索设备", self.scan.emit, "primary", "search")
        self.combo_dev = QComboBox()
        self.combo_dev.setPlaceholderText("请选择设备")
        top.addWidget(self.combo_dev)
        actions = box()
        top.addLayout(actions)
        self.manual = button(actions, "手动添加设备", self.add_device.emit)
        button(actions, "查询本月", lambda: self.select("calendar"))
        self.combo_dev.currentIndexChanged.connect(self.device_changed)
        self.by_day = {}
        self.device = None
        self.device_changed()
        self.filters[1].removeItem(3)
        self.filters[2].clear()
        self.filters[2].addItem("不限")
        form = self.conditions
        extra = QWidget()
        form.insertWidget(1, extra)
        times = box(extra, True)
        self.begin = QDateTimeEdit()
        self.end = QDateTimeEdit()
        for widget in (self.begin, self.end):
            widget.setDisplayFormat("yyyy-MM-dd HH:mm:ss")
            widget.setCalendarPopup(True)
            times.addWidget(widget)
        self.set_month()
        self.btn_search = button(times, "搜索录像", self.search_range, "primary", "search")
        button(self.side, "清理回放缓存", self.clear_cache)

    def clear_cache(self):
        remaining = self.cache.clear()
        self.status.emit("已清理闲置缓存" + ("，使用中的录像将保留" if remaining else ""))

    def set_devices(self, devices):
        old = self.device
        with QSignalBlocker(self.combo_dev):
            self.combo_dev.clear()
            for i, dev in enumerate(devices):
                self.combo_dev.addItem(f"{dev.devid or 'DVR'} ({dev.ip}:{dev.port})", dev)
                if old and (dev.ip, dev.port) == (old.ip, old.port):
                    self.combo_dev.setCurrentIndex(i)
            if devices and self.combo_dev.currentIndex() < 0:
                self.combo_dev.setCurrentIndex(0)
        if old is not self.combo_dev.currentData():
            self.device_changed()

    def device_changed(self, *_):
        self.device = self.combo_dev.currentData()
        self.reset()
        self.bounds = None
        self.by_day.clear()
        self.cal.days.clear()
        self.cal.chosen = None
        self.cal.updateCells()
        self.search.clear()
        self.filters[0].clear()
        self.filters[0].addItem("全部")
        self.filters[1].setCurrentIndex(0)
        self.detail.clear()
        self.progress.hide()
        if self.device:
            try:
                count = int(self.device.info.get("VChnCount") or 16)
            except ValueError:
                count = 16
            self.channel_count = max(1, min(count, 64))
            self.filters[0].addItems([f"CH{i+1}" for i in range(self.channel_count)])
            self.message("请选择录像日期", "点击「搜索录像」查找有录像的日期，再点选某天查看录像段", "尚未查询")
        else:
            self.message("请选择设备", "搜索或手动添加设备后查询录像", "尚未选择设备")

    def day(self, day):
        if not self.device:
            self.status.emit("请先搜索或选择设备")
            return
        start = dt.datetime.combine(day, dt.time())
        end = dt.datetime.combine(day, dt.time(23, 59, 59))
        if self.bounds and self.bounds[0].date() <= day <= self.bounds[1].date():
            start = max(start, self.bounds[0])
            end = min(end, self.bounds[1])
        self.reset()
        self.progress.hide()
        self.detail.setText(f"● 有录像 {len(self.cal.days)} 天" if self.cal.days else "")
        self.cal.chosen = day
        with QSignalBlocker(self.cal):
            self.cal.setCurrentPage(day.year, day.month)
        self.cal.updateCells()
        self.context = str(day)
        if day in self.by_day:
            self.receive(self.cancel, "online", self.by_day[day])
            return
        self.message("正在读取当天录像段…", self.context, self.context, busy=True)
        self.bar.setRange(0, 0)
        self.foot.setText("   点击其他日期可切换查询")
        threading.Thread(target=self.request, args=(self.cancel, self.device,
                         device_stamp(start), device_stamp(end), self.channel_count), daemon=True).start()

    def set_month(self):
        year, month = self.cal.yearShown(), self.cal.monthShown()
        first = dt.date(year, month, 1)
        last = first.replace(day=calendar.monthrange(year, month)[1])
        self.begin.setDateTime(dt.datetime.combine(first, dt.time()))
        self.end.setDateTime(dt.datetime.combine(last, dt.time(23, 59, 59)))

    def select(self, mode):
        self.set_month()
        if self.device:
            self.search_range()

    def search_range(self):
        if not self.device:
            self.status.emit("请先搜索或选择设备")
            return
        a, b = [w.dateTime().toPython() for w in (self.begin, self.end)]
        if a > b:
            self.status.emit("开始时间不能晚于结束时间")
            return
        self.reset()
        self.bounds = (a, b)
        self.by_day.clear()
        self.cal.chosen = None
        self.cal.days.clear()
        with QSignalBlocker(self.cal):
            self.cal.setCurrentPage(a.year, a.month)
        self.cal.updateCells()
        self.context = str(a.date()) if a.date() == b.date() else f"{a:%Y-%m-%d} 至 {b:%Y-%m-%d}"
        self.detail.setText("正在查询录像日期…")
        self.message("正在查询录像日期…", self.context, self.context, busy=True)
        self.foot.setText("   先显示有录像的日期，点击日期后显示当天录像段")
        self.bar.setRange(0, 0)
        threading.Thread(target=self.request, args=(self.cancel, self.device,
                         device_stamp(a), device_stamp(b), self.channel_count, True), daemon=True).start()

    def request(self, token, dev, start, end, channels, dates_only=False):
        try:
            # Some DVRs retain one additional recorded channel beyond VChnCount.
            files = query_files_all(dev, start=start, end=end, max_chn=channels,
                                    cancel=token.is_set)
            if files and not token.is_set() and dev.info.get("VChnCount"):
                try:
                    extra = query_files(dev, chn=channels + 1, start=start, end=end, read_timeout=5)
                    files.extend(f for f in extra if f.get("chn") == channels)
                except OSError:
                    pass
            if token.is_set():
                return
            clips = online_clips(dev, files)
            if dates_only:
                # Cache directory entries only. Video data is fetched on play/export.
                index = {}
                for clip in clips:
                    day = dt.date(1970, 1, 1) + dt.timedelta(days=clip.start // 86400)
                    if start // 86400 <= clip.start // 86400 <= end // 86400:
                        index.setdefault(day, []).append(clip)
                self.result.emit(token, "calendar_days", index)
            else:
                self.result.emit(token, "online", [c for c in clips if c.start // 86400 == start // 86400])
        except Exception as exc:
            if not token.is_set():
                self.result.emit(token, "error", exc)

    def receive(self, token, key, data):
        if token is not self.cancel or token.is_set():
            return
        if key == "calendar_days":
            self.by_day = data
            self.cal.days = set(data)
            self.cal.updateCells()
            count = len(data)
            self.detail.setText(f"● 有录像 {count} 天")
            summary = f"{self.context} · 有录像 {count} 天"
            self.message(f"有录像 {count} 天" if count else "未查到录像日期",
                         "点击日期查看当天录像段" if count else "请调整日期范围或切换设备",
                         summary, dates=bool(count))
            self.foot.setText("   点击日历或日期按钮查看当天录像段 · 再次搜索可刷新录像目录")
            self.status.emit(summary)
            return
        if key != "online":
            return super().receive(token, key, data)
        self.rows = data
        if self.cal.chosen:
            if data:
                self.by_day[self.cal.chosen] = data
            (self.cal.days.add if data else self.cal.days.discard)(self.cal.chosen)
        self.cal.updateCells()
        self.detail.setText(f"● 已查到 {len(self.cal.days)} 天有录像")
        for ch in sorted({c.channel for c in data}):
            if self.filters[0].findText(f"CH{ch}") < 0:
                self.filters[0].addItem(f"CH{ch}")
        alarm = self.filters[2]
        with QSignalBlocker(alarm):
            previous = alarm.currentText()
            alarm.clear()
            alarm.addItems(["不限"] + sorted({c.alarm for c in data if c.alarm}))
            alarm.setCurrentIndex(max(0, alarm.findText(previous)))
        if data:
            self.filter()
        else:
            self.message("当天没有查到录像", "请选择其他日期，或调整时间范围", self.context,
                         dates=bool(self.cal.days))
        self.status.emit(f"查询完成 | 共 {len(data)} 条录像")
