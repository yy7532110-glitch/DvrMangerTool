"""Serial export queue. Publish a completed file only after a successful mux."""

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from .. import diskread
from ..config import AppSettings
from ..ffmpeg_locate import find_ffmpeg
from ..platform_util import hidden_subprocess_kwargs
from .recordings import Clip, duration, wall
from .replay_widgets import Track, box, button, label, panel

STATES = {
    "idle": "待导出",
    "wait": "等待中",
    "run": "导出中",
    "done": "已完成",
    "cancel": "已取消",
    "fail": "失败",
}


@dataclass
class Task:
    clip: Clip
    start: int
    end: int
    state: str = "idle"
    pct: int = 0
    speed: float = 0
    error: str = ""

    @property
    def full(self):
        return (self.start, self.end) == (self.clip.start, self.clip.end)

    @property
    def name(self):
        if self.clip.remote:
            c = self.clip
            return f"CH{c.channel}_{wall(self.start, '%Y%m%d_%H%M%S')}-{wall(self.end, '%H%M%S')}.mp4"
        if self.full:
            return self.clip.name
        return f"{Path(self.clip.name).stem}_{wall(self.start, '%H%M%S')}-{wall(self.end, '%H%M%S')}.mp4"

    @property
    def size(self):
        return self.clip.size * (self.end - self.start) / max(1, self.clip.length)


def parse_range(clip, begin, end):
    times = []
    for value in (begin, end):
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d:[0-5]\d", value):
            raise ValueError("请输入有效的 HH:MM:SS 时间")
        h, m, s = map(int, value.split(":"))
        ts = clip.start // 86400 * 86400 + h * 3600 + m * 60 + s
        if ts < clip.start:
            ts += 86400
        if ts > clip.end:
            raise ValueError("时间必须落在原文件范围内")
        times.append(ts)
    if times[1] <= times[0]:
        raise ValueError("结束时间必须晚于开始时间，最短 1 秒")
    return tuple(times)


@contextmanager
def staged_output(directory, suffix):
    # Windows keeps the file ACL on a same-volume rename. Python 3.13 creates
    # TemporaryDirectory with an admin-only DACL when running elevated.
    # Create the publishable file directly in the chosen folder so its normal
    # inheritance applies without ever granting access beyond the folder ACL.
    fd, name = tempfile.mkstemp(dir=directory, prefix=".dvr-", suffix=suffix)
    os.close(fd)
    path = Path(name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


def write_task(task, directory, ffmpeg, cancel, report, cache=None):
    clip = task.clip
    directory.mkdir(parents=True, exist_ok=True)
    dest = directory / task.name
    if dest.exists():
        raise FileExistsError(f"目标文件已存在，未覆盖 {dest}")
    with (
        staged_output(directory, dest.suffix) as output,
        tempfile.TemporaryDirectory(dir=directory, prefix=".dvr-work-") as tmp,
    ):
        source = clip.path
        if clip.remote:
            source = output if task.full else Path(tmp) / "source.mp4"
            weight = 1 if task.full else .65
            with cache.read(clip.remote) as entry:
                entry.wait(cancel.is_set, lambda n, size: report(n, size, weight * .85))
                if cancel.is_set():
                    return
                if entry.mp4:
                    with entry.path.open("rb") as src, source.open("wb") as dst:
                        while chunk := src.read(1024 * 1024):
                            if cancel.is_set():
                                return
                            dst.write(chunk)
                elif not diskread._mux_stream_to_mp4(
                    entry.frames(cancel.is_set), str(source), ffmpeg,
                    cancel_check=cancel.is_set,
                ) and not cancel.is_set():
                    raise RuntimeError("网络录像封装失败")
                if cancel.is_set():
                    return
        elif clip.record:
            source = output if task.full else Path(tmp) / "source.mp4"
            ok = diskread.export_record_mp4(
                clip.part,
                clip.record,
                str(source),
                ffmpeg,
                lambda count: report(count, clip.size, 1 if task.full else 0.65),
                cancel.is_set,
            )
            if cancel.is_set():
                return
            if not ok:
                raise RuntimeError("读取或封装录像失败")
        elif task.full:
            with source.open("rb") as src, output.open("wb") as dst:
                while not cancel.is_set():
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)
                    report(dst.tell(), clip.size, 1)
            if not cancel.is_set():
                shutil.copystat(source, output)
        if not task.full and not cancel.is_set():
            # Decode from the preceding keyframe for accurate, second-level cuts.
            cmd = [
                ffmpeg,
                "-nostdin",
                "-y",
                "-loglevel",
                "error",
                "-ss",
                str(task.start - clip.start),
                "-i",
                str(source),
                "-t",
                str(task.end - task.start),
                "-map",
                "0:v:0",
                "-map",
                "0:a?",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(output),
            ]
            with subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **hidden_subprocess_kwargs(),
            ) as proc:
                while proc.poll() is None:
                    if cancel.wait(0.12):
                        proc.kill()
                        return
                    if output.exists():
                        report(output.stat().st_size, task.size, 0.35 if clip.record or clip.remote else 1)
                if proc.returncode:
                    raise RuntimeError("FFmpeg 裁剪失败")
        if cancel.is_set():
            return
        if not output.stat().st_size:
            raise RuntimeError("导出文件为空")
        if os.name == "nt":
            output.rename(dest)
        else:
            os.link(output, dest)


class Export(QWidget):
    cache = None
    back = Signal()
    changed = Signal()
    toast = Signal(str)
    progress = Signal(object, int, float)
    finished = Signal(object, str)

    def __init__(self):
        super().__init__()
        self.tasks = []
        self.directory = None
        self.cancel = threading.Event()
        self.current = None
        self.percent = 0
        self.progress.connect(self.update_task)
        self.finished.connect(self.finish)
        root = box(self, True)
        self.empty = QWidget()
        root.addWidget(self.empty)
        empty = box(self.empty, True)
        empty.addStretch()
        label(empty, "暂无导出任务", "heading").setAlignment(Qt.AlignCenter)
        button(empty, "去查询页选择", self.back.emit, "primary").setFixedWidth(170)
        empty.setAlignment(empty.itemAt(2).widget(), Qt.AlignCenter)
        empty.addStretch()
        self.main = QWidget()
        root.addWidget(self.main)
        body = box(self.main, True)
        self.summary = label(body, "", "heading")
        self.summary.setFixedHeight(30)
        bar = panel(body, False)
        label(bar, "导出路径")
        self.path = label(bar, "", "mono", 1)
        self.pick = button(bar, "选择路径…", self.choose)
        self.hint = label(bar, "", "mut")
        self.start = button(bar, "开始导出", self.begin, "primary", "export")
        card = panel(body)
        self.card = card.parentWidget()
        row = box()
        card.addLayout(row)
        label(row, "时间段选择", "heading")
        self.file = label(row, "", "mono", 1)
        self.original = label(row, "", "mut")
        row = box()
        card.addLayout(row)
        self.inputs = []
        for text in ("开始时间", "结束时间"):
            label(row, text, "mut")
            field = QLineEdit()
            field.setFixedWidth(105)
            field.setAlignment(Qt.AlignCenter)
            field.textEdited.connect(self.validate)
            row.addWidget(field)
            self.inputs.append(field)
        self.validation = label(row, "", "", 1)
        self.apply = button(row, "应用时间段并重新导出", self.apply_range)
        self.track = Track(True)
        self.track.changed.connect(self.fill_times)
        card.addWidget(self.track)
        label(card, "拖动两端或输入时间，点击应用后任务回到待导出状态。最短 1 秒。", "mut")
        total = panel(body, False)
        label(total, "总进度")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        total.addWidget(self.bar, 1)
        self.rate = label(total, "", "mono")
        self.stop = button(total, "全部取消", self.abort)
        self.open = button(total, "打开导出目录", self.open_dir)
        self.clear = button(total, "清除任务", lambda: self.replace([]))
        self.table = QTableWidget(0, 6)
        body.addWidget(self.table, 1)
        self.table.setEditTriggers(self.table.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(38)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for i, w in enumerate((0, 170, 110, 110, 95, 92)):
            if i:
                self.table.setColumnWidth(i, w)
        self.replace([])

    def replace(self, clips):
        count = sum(t.state in ("run", "idle", "wait") for t in self.tasks)
        if (
            count
            and clips
            and QMessageBox.question(
                self,
                "替换导出任务",
                f"有 {count} 个进行中或未开始的任务。继续将替换原任务并丢弃进度，是否继续？",
            )
            != QMessageBox.Yes
        ):
            return False
        self.abort()
        self.tasks = [Task(c, c.start, c.end) for c in clips]
        self.directory = None
        self.empty.setVisible(not clips)
        self.main.setVisible(bool(clips))
        single = len(clips) == 1
        self.card.setVisible(single)
        self.table.setHorizontalHeaderLabels(
            ["文件名", "导出时间段" if single else "大小(MB)", "进度", "速度", "剩余", "状态"]
        )
        self.table.setRowCount(len(clips))
        for i, c in enumerate(clips):
            for col in range(6):
                item = QTableWidgetItem()
                item.setTextAlignment(Qt.AlignCenter if col else Qt.AlignVCenter | Qt.AlignLeft)
                self.table.setItem(i, col, item)
            progress = QProgressBar()
            progress.setTextVisible(False)
            band = QWidget()
            line = box(band, False, 4)
            line.addWidget(progress, 1)
            band.value = label(line, "0%", "mono")
            band.bar = progress
            self.table.setCellWidget(i, 2, band)
        if single:
            c = clips[0]
            self.file.setText(c.name)
            self.file.setToolTip(c.name)
            self.original.setText(f"原文件  {wall(c.start)} – {wall(c.end)}")
            self.fill_times(c.start, c.end)
        self.refresh()
        return True

    def fill_times(self, a, b):
        for field, ts in zip(self.inputs, (a, b)):
            field.setText(wall(ts))
        self.validate()

    def validate(self):
        c = self.tasks[0].clip
        try:
            a, b = parse_range(c, *(w.text() for w in self.inputs))
            self.track.set_range(c.start, c.end, a, b)
            self.validation.setText("选区时长  " + duration(b - a))
            ok = True
        except ValueError as error:
            self.validation.setText(str(error))
            ok = False
        for field in self.inputs:
            field.setStyleSheet("font:14px Consolas;" + ("" if ok else "border-color:#f47067"))
        self.validation.setStyleSheet("color:" + ("#8b98a9" if ok else "#f47067"))
        self.apply.setEnabled(ok)

    def apply_range(self):
        if (
            self.current
            and QMessageBox.question(self, "应用时间段", "将停止当前导出并丢弃进度，是否继续？")
            != QMessageBox.Yes
        ):
            return
        self.abort()
        self.tasks[0] = Task(self.tasks[0].clip, self.track.lo, self.track.hi)
        self.refresh()

    def choose(self):
        day = wall(self.tasks[0].clip.start, "%Y%m%d")
        menu = QMenu(self)
        for path in (Path("D:/DVR_Export") / day, Path("D:/DVR_Export"), Path("E:/录像备份") / day):
            menu.addAction(str(path)).setData(str(path))
        custom = menu.addAction("浏览其他目录…")
        choice = menu.exec(self.pick.mapToGlobal(self.pick.rect().bottomLeft()))
        if choice and not self.current and self.tasks:
            value = (
                QFileDialog.getExistingDirectory(self, "选择导出路径", str(self.directory or ""))
                if choice == custom
                else choice.data()
            )
            if value:
                self.directory = Path(value)
                self.refresh()
        menu.deleteLater()

    def open_dir(self):
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.directory))):
                self.toast.emit("无法打开导出目录")
        except OSError as error:
            self.toast.emit(str(error))

    def begin(self):
        if not self.directory or self.current:
            return
        for t in self.tasks:
            if t.state != "done":
                t.state = "wait"
                t.pct = t.speed = 0
                t.error = ""
        self.next_task()

    def next_task(self):
        self.current = next((t for t in self.tasks if t.state == "wait"), None)
        if self.current:
            self.current.state = "run"
            self.cancel = threading.Event()
            ffmpeg = AppSettings().effective_ffmpeg(find_ffmpeg())
            threading.Thread(
                target=self.run,
                args=(self.current, self.directory, ffmpeg, self.cancel),
                daemon=True,
            ).start()
        self.refresh()

    def run(self, task, directory, ffmpeg, token):
        last = time.monotonic()
        previous = 0

        def report(count, total, weight):
            nonlocal last, previous
            now = time.monotonic()
            if count < previous:
                previous = 0
            if now - last < 0.12 or token.is_set():
                return
            pct = (0.65 if weight == 0.35 else 0) + weight * count / max(1, total) if total else 0
            self.progress.emit(token, min(99, int(pct * 100)), (count - previous) / (now - last))
            last, previous = now, count

        error = ""
        try:
            write_task(task, directory, ffmpeg, token, report, self.cache)
        except Exception as ex:
            error = str(ex)
        if not token.is_set():
            self.finished.emit(token, error)

    def update_task(self, token, pct, speed):
        if token is self.cancel and self.current:
            self.current.pct = max(pct, self.current.pct)
            self.current.speed = speed
            self.refresh()

    def finish(self, token, error):
        if token is not self.cancel or not self.current:
            return
        task = self.current
        task.state = "fail" if error else "done"
        task.speed = 0
        task.error = error
        if not error:
            task.pct = 100
        self.toast.emit("导出失败 · " + error if error else "已完成 · " + task.name)
        self.next_task()
        if self.complete:
            self.toast.emit("全部导出完成")

    def abort(self):
        self.cancel.set()
        self.current = None
        for task in self.tasks:
            if task.state in ("run", "wait"):
                task.state = "cancel"
                task.speed = 0
        self.refresh()

    @property
    def complete(self):
        return bool(self.tasks) and all(t.state == "done" for t in self.tasks)

    def refresh(self):
        n = len(self.tasks)
        self.percent = 0
        if not n:
            self.changed.emit()
            return
        total = sum(t.size for t in self.tasks)
        weights = [t.size or total / max(1, n) or 1 for t in self.tasks]
        self.percent = int(sum(t.pct * w for t, w in zip(self.tasks, weights)) / sum(weights))
        self.summary.setText(
            f"  已选 {n} 个文件 · 预计总大小 {total / 1048576:.1f} MB   ·   "
            + ("原文件时长 " + duration(self.tasks[0].clip.length) if n == 1 else "按完整文件导出")
        )
        self.path.setText(str(self.directory or "未选择导出路径"))
        self.path.setToolTip(self.path.text())
        self.pick.setEnabled(not self.current)
        self.pick.setText("更改路径…" if self.directory else "选择路径…")
        self.open.setEnabled(bool(self.directory))
        self.stop.setEnabled(bool(self.current))
        self.clear.setVisible(not self.current)
        self.start.setEnabled(bool(self.directory) and not self.current and not self.complete)
        retry = any(t.state in ("fail", "cancel") for t in self.tasks)
        self.start.setText(
            "全部已完成"
            if self.complete
            else "导出中…"
            if self.current
            else "继续导出"
            if retry
            else "开始导出"
        )
        self.hint.setText(
            "请先选择导出路径"
            if not self.directory
            else "全部已导出"
            if self.complete
            else "正在导出"
            if self.current
            else "存在未完成任务"
            if retry
            else "就绪"
        )
        self.hint.setStyleSheet("color:#e3b341" if not self.directory else "")
        self.bar.setValue(self.percent)
        speed = self.current.speed if self.current else 0

        def rate(v):
            return f"{v / 1048576:.2f} MB/s" if v else "—"

        def eta(size, v):
            return duration(size / v) if v and size else "—"

        self.rate.setText(
            f"{self.percent}%   {rate(speed)}   剩余 {eta(total * (1 - self.percent / 100), speed)}"
        )
        for i, t in enumerate(self.tasks):
            band = self.table.cellWidget(i, 2)
            band.bar.setValue(t.pct)
            band.value.setText(f"{t.pct}%")
            values = [
                t.name + ("  [不完整片段]" if t.clip.bad else ""),
                f"{wall(t.start)} – {wall(t.end)}" if n == 1 else f"{t.size / 1048576:.1f}",
                None,
                rate(t.speed),
                eta(t.size * (1 - t.pct / 100), t.speed),
                STATES[t.state],
            ]
            for col, value in enumerate(values):
                if value is None:
                    continue
                item = self.table.item(i, col)
                item.setText(value)
                item.setToolTip(t.error or value)
            self.table.item(i, 5).setForeground(
                QColor(
                    {"done": "#3fb950", "run": "#4aa3ff", "fail": "#f47067"}.get(t.state, "#8b98a9")
                )
            )
        self.changed.emit()
