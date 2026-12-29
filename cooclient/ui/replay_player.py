"""Synchronized local replay for DVR and ordinary video files."""

import math
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSlider,
    QWidget,
)

from dataclasses import replace
from .. import diskread
from ..config import DEFAULT_AMAP_KEY, MAP_NAMES, AppSettings
from ..disk_player import DiskPlayer
from ..ffmpeg_locate import find_ffmpeg
from ..platform_util import hidden_subprocess_kwargs
from .play_view import FillButton, FrameBridge, VideoWidget
from .recordings import duration, group_rows, wall
from .replay_sensors import Sensors
from .replay_widgets import Track, box, button, icon, label, panel
from .trajectory_map import TrajectoryMap
from .trajectory_model import TrajectoryModel

GRIDS = (1, 4, 8, 9, 16, 20)


class Tile(VideoWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.bridge = FrameBridge(self)
        self.channel = QLabel(self)
        self.channel.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setToolTip("单击选中 · 双击放大或还原 · F 全屏 · Esc 退出")
        self.channel.setStyleSheet(
            "background:rgba(7,19,34,180);color:#e6edf3;padding:2px 6px;border-radius:8px"
        )
        self.channel.move(6, 6)
        self.active(False)

    def active(self, on):
        self.setStyleSheet(
            "background:qradialgradient(cx:.5,cy:.4,radius:.8,fx:.5,fy:.4,stop:0 #232f3d,stop:.6 #1a232e,stop:1 #121a23);color:#8b98a9;border-radius:8px;"
            + ("border:2px solid #4aa3ff" if on else "border:2px solid transparent")
        )


class FileStream(QObject):
    """Qt Multimedia player with the same clock controls as DiskPlayer."""

    def __init__(self, clip, tile, offset, speed, on_progress, on_end, on_error):
        super().__init__(tile)
        self.player = p = QMediaPlayer(self)
        self.sink = QVideoSink(p)
        p.setVideoSink(self.sink)
        self.output = QAudioOutput(p)
        p.setAudioOutput(self.output)
        self.output.setMuted(True)
        self.stopped = False
        self.offset = offset
        self.ready = False
        self.paused = False
        self.progress = on_progress
        self.end = on_end
        self.error = on_error
        self.tile = tile
        self.clip = clip
        self.speed = speed
        self.sink.videoFrameChanged.connect(self.frame)
        p.mediaStatusChanged.connect(self.status)
        p.positionChanged.connect(self.position)
        p.errorOccurred.connect(self.failed)

    def failed(self, _, msg):
        if not self.stopped:
            self.error(msg)

    def frame(self, frame):
        if not self.stopped and frame.isValid():
            self.tile.show_image(frame.toImage())

    def position(self, ms):
        if self.ready and not self.stopped:
            self.progress(self.clip.start + ms / 1000)

    def status(self, state):
        if self.stopped:
            return
        if state == QMediaPlayer.LoadedMedia and not self.ready:
            self.player.setPosition(int(self.offset * 1000))
            self.ready = True
            self.player.setPlaybackRate(self.speed)
            if self.paused:
                self.player.pause()
            else:
                self.player.play()
        if state == QMediaPlayer.EndOfMedia:
            self.end()

    def start(self):
        self.player.setSource(QUrl.fromLocalFile(str(self.clip.path)))

    def stop(self):
        self.stopped = True
        self.player.stop()
        self.deleteLater()

    def pause(self):
        self.paused = True
        if self.ready:
            self.player.pause()

    def resume(self):
        self.paused = False
        if self.ready:
            self.player.play()

    def set_speed(self, speed):
        self.speed = speed
        self.player.setPlaybackRate(speed)

    def set_audio_enabled(self, on):
        self.output.setMuted(not on)
        self.output.setVolume(self.volume)


def thumbnail(clip, ffmpeg):
    args = [ffmpeg, "-loglevel", "error"]
    data = None
    if clip.path:
        args += ["-i", str(clip.path)]
    else:
        frames = diskread.iter_stream(clip.part, clip.record)
        try:
            for kind, obj in frames:
                if kind == "frame" and obj.type == diskread.FRAME_I:
                    data = obj.data
                    break
        finally:
            frames.close()
        if not data:
            return QImage()
        args += ["-i", "pipe:0"]
    args += [
        "-frames:v",
        "1",
        "-vf",
        "scale=128:68:force_original_aspect_ratio=decrease,pad=128:68:(ow-iw)/2:(oh-ih)/2",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "pipe:1",
    ]
    result = subprocess.run(
        args, input=data, capture_output=True, timeout=10, **hidden_subprocess_kwargs()
    )
    return QImage.fromData(result.stdout)


class Player(QWidget):
    cache = None
    toast = Signal(str)
    preview = Signal(object, int, QImage)
    error = Signal(str)

    def __init__(self):
        super().__init__()
        self.groups = []
        self.players = []
        self.state = "stopped"
        self.focus = -1
        self.full = False
        self.previous_grid = None
        self.full_grid = None
        self.muted = False
        self.token = threading.Event()
        self.preview.connect(self.set_preview)
        self.error.connect(self.toast)
        self.seek_timer = QTimer(self)
        self.seek_timer.setSingleShot(True)
        self.seek_timer.timeout.connect(self.commit_seek)
        self.clock = QTimer(self)
        self.clock.setInterval(100)
        self.clock.timeout.connect(self.tick)
        root = box(self, True)
        self.mid = box()
        root.addLayout(self.mid, 1)
        self.video = QWidget()
        self.video.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        self.mid.addWidget(self.video, 155)
        col = box(self.video, True, gap=6)
        self.grid = QGridLayout()
        self.grid.setSpacing(4)
        col.addLayout(self.grid, 1)
        self.tiles = [Tile() for _ in range(20)]
        for tile in self.tiles:
            tile.setParent(self.video)
            tile.hide()
        self.controls = panel(col, False, 5, 4, "low")
        self.lines = []
        for _ in range(2):
            row = box(gap=3)
            self.lines.append(row)
            self.controls.addLayout(row)
        left, right = self.lines
        self.toggle = button(left, "暂停", self.toggle_play, "primary", "pause")
        self.stop_btn = button(left, "", self.stop, image="stop")
        self.stop_btn.setToolTip("停止并回到起点")
        self.speed = QComboBox()
        for rate in (0.5, 1, 2, 4):
            self.speed.addItem(f"{rate:g}X", rate)
        self.speed.setCurrentIndex(1)
        self.speed.setFixedWidth(58)
        self.speed.activated.connect(self.change_speed)
        left.addWidget(self.speed)
        self.prev = button(left, "上一组", lambda: self.load(self.index - 1))
        self.next = button(left, "下一组", lambda: self.load(self.index + 1))
        self.snap = button(left, "抓图", self.snapshot)
        self.grid_title = label(right, "分格", "mut")
        self.grid_buttons = {}
        for n in GRIDS:
            b = button(right, str(n), lambda _, k=n: self.set_grid(k))
            b.setCheckable(True)
            b.setFixedWidth(25)
            self.grid_buttons[n] = b
        right.addStretch()
        self.mute = button(right, "", self.toggle_mute, image="volume")
        self.mute.setToolTip("静音 / 取消静音 (M)")
        self.volume = QSlider(Qt.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.valueChanged.connect(self.volume_changed)
        right.addWidget(self.volume)
        right.addWidget(FillButton())
        self.fs = button(right, "全屏", self.fullscreen)
        self.fs.setToolTip("选中通道后单路全屏，未选中时整组全屏 (F)")
        self.controls.parentWidget().setStyleSheet("QPushButton {padding:0 4px;min-height:30px}")
        status = panel(col, True, 6, 3, "low")
        row = box(gap=5)
        status.addLayout(row)
        self.pill = label(row)
        self.channels = label(row, "", "mut")
        self.interval = label(row, "", "mono", 1)
        self.times = label(row, "", "mono")
        row = box()
        status.addLayout(row)
        label(row, "进度", "mut")
        self.track = Track()
        row.addWidget(self.track, 1)
        self.track.changed.connect(lambda _, t: self.seek(t))
        self.track.committed.connect(self.commit_seek)
        self.help = label(row, "双击放大 · F 全屏 · Esc 还原 · 空格 暂停 · ←/→ ±5 秒 · M 静音", "mut")
        thumb = panel(self.mid, pad=5)
        thumb.parentWidget().setFixedWidth(158)
        self.count = label(thumb)
        self.thumbs = QListWidget()
        self.thumbs.setViewMode(QListWidget.IconMode)
        self.thumbs.setMovement(QListWidget.Static)
        self.thumbs.setResizeMode(QListWidget.Adjust)
        self.thumbs.setIconSize(QSize(122, 64))
        self.thumbs.setGridSize(QSize(136, 118))
        self.thumbs.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.thumbs.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.thumbs.itemClicked.connect(self.choose)
        thumb.addWidget(self.thumbs, 1)
        map_col = panel(self.mid, stretch=100, pad=6)
        self.map_panel = map_col.parentWidget()
        self.map_panel.setMinimumWidth(300)
        self.map_panel.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        row = box(gap=3)
        map_col.addLayout(row)
        label(row, "轨迹地图", "heading")
        row.addStretch()
        self.map_buttons = {}
        for provider, name in MAP_NAMES.items():
            b = button(row, name, lambda _, p=provider: self.switch_map(p))
            b.setStyleSheet("padding:0 6px")
            b.setCheckable(True)
            self.map_buttons[provider] = b
        button(row, "收起", self.toggle_map)
        self.model = TrajectoryModel(self)
        self.map = TrajectoryMap(self.model)
        self.map.alarmClicked.connect(self.seek)
        map_col.addWidget(self.map, 1)
        map_footer = box()
        map_col.addLayout(map_footer)
        self.points = label(map_footer, "轨迹点 0 个", "mut", 1)
        button(map_footer, "地图设置", self.map_settings)
        self.sync_map_buttons()
        self.expand = button(self.mid, "展\n开\n地\n图", self.toggle_map)
        self.expand.setFixedWidth(40)
        self.expand.hide()
        self.sensors = Sensors()
        root.addWidget(self.sensors)
        self.sensors.chart.seek.connect(self.seek)
        self.volume.setFixedWidth(40)
        QApplication.instance().installEventFilter(self)

    @property
    def group(self):
        return self.groups[self.index]

    def sync_map_buttons(self):
        for provider, b in self.map_buttons.items():
            b.setChecked(provider == self.map.provider)

    def switch_map(self, provider):
        self.sync_map_buttons()
        settings = AppSettings()
        if not settings.map_key(provider):
            self.map_settings(requested=provider)
            return
        settings.select_map(provider)
        self.map.refresh_config()
        self.sync_map_buttons()

    def map_settings(self, checked=False, *, requested=None):
        settings = AppSettings()
        dialog = QDialog(self)
        dialog.setWindowTitle("地图设置")
        dialog.setMinimumWidth(456)
        form = box(dialog, True, 16, 9)
        label(form, "地图服务与 API 密钥", "heading")
        current = self.map.provider
        fields, resets = {}, {}
        captions = {
            "amap": "高德 · Web 服务 Key",
            "baidu": "百度 · 服务端 AK",
            "google": "谷歌 · Maps Static API Key",
        }
        for provider, caption in captions.items():
            label(form, caption)
            line = box()
            form.addLayout(line)
            field = QLineEdit()
            field.setEchoMode(QLineEdit.Password)
            existing = settings.map_key(provider)
            bundled = provider == "amap" and existing and existing == DEFAULT_AMAP_KEY
            field.setPlaceholderText(
                "使用内置默认密钥" if bundled else "已配置，留空不变" if existing else "尚未配置"
            )
            line.addWidget(field, 1)
            title = "恢复默认" if provider == "amap" else "清除密钥"
            reset = QPushButton(title)
            reset.setAutoDefault(False)
            reset.setCursor(Qt.PointingHandCursor)
            reset.setFixedWidth(84)
            reset.setCheckable(True)
            reset.setStyleSheet("""
                QPushButton {background:#183858;color:#91cdff;border:1px solid #397ab5}
                QPushButton:hover {background:#235081;color:white}
                QPushButton:checked {background:#255d94;color:white;border-color:#72baff}
                QPushButton:disabled {background:#1b2531;color:#8796aa;border-color:#303e50}
            """)
            can_reset = bool(DEFAULT_AMAP_KEY if provider == "amap" else existing)
            reset.setEnabled(can_reset)
            if provider != "amap" and not existing:
                field.textChanged.connect(lambda text, b=reset: b.setEnabled(bool(text) or b.isChecked()))

            def toggle_reset(on, edit=field, btn=reset, action=title, p=provider,
                             original=field.placeholderText()):
                if on:
                    edit.setProperty("draft", edit.text())
                    edit.clear()
                    edit.setPlaceholderText("保存后使用内置默认密钥" if p == "amap" else "保存后清除密钥")
                else:
                    edit.setText(edit.property("draft"))
                    edit.setPlaceholderText(original)
                edit.setDisabled(on)
                btn.setText("撤销" if on else action)

            reset.toggled.connect(toggle_reset)
            line.addWidget(reset)
            fields[provider], resets[provider] = field, reset
        adjust = QCheckBox("设备输出 WGS84 坐标（已是 GCJ-02 时取消勾选）")
        adjust.setChecked(settings.amap_adjust_gcj02)
        form.addWidget(adjust)
        hint = (f"填写{MAP_NAMES[requested]}密钥并保存后切换地图。" if requested
                else "在轨迹地图上方切换地图服务。")
        note = label(form, hint, "mut")
        actions = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        actions.button(QDialogButtonBox.Save).setText("保存")
        actions.button(QDialogButtonBox.Cancel).setText("取消")

        def save():
            selected = requested or current
            keys = {
                p: ""
                if resets[p].isChecked()
                else fields[p].text().strip() or getattr(settings, p + "_key")
                for p in MAP_NAMES
            }
            if not requested and not keys[selected] and selected != "amap":
                selected = "amap"
            if not keys[selected] and not (selected == "amap" and DEFAULT_AMAP_KEY):
                note.setText("请先填写" + captions[selected] + "。")
                note.setStyleSheet("color:#e3b341")
                fields[selected].setFocus()
                return
            settings.save_map(
                keys["amap"], adjust.isChecked(), baidu=keys["baidu"], google=keys["google"]
            )
            settings.select_map(selected)
            dialog.accept()

        actions.accepted.connect(save)
        actions.rejected.connect(dialog.reject)
        form.addWidget(actions)
        if requested:
            fields[requested].setFocus()
        if dialog.exec() == QDialog.Accepted:
            self.map.refresh_config()
            self.sync_map_buttons()
            self.toast.emit("地图设置已保存" if self.map.provider == current
                            else "已切换至" + MAP_NAMES[self.map.provider] + "地图")
        dialog.deleteLater()

    def toggle_map(self):
        show = self.map_panel.isHidden()
        self.map_panel.setVisible(show)
        self.expand.setVisible(not show)

    def set_preview(self, token, i, img):
        if token != self.token or img.isNull():
            return
        pix = QPixmap.fromImage(img).scaled(122, 64, Qt.KeepAspectRatio)
        p = QPainter(pix)
        p.setBrush(QColor(7, 19, 34, 190))
        p.setPen(Qt.white)
        p.drawEllipse(pix.width() - 22, pix.height() - 22, 19, 19)
        p.drawText(pix.width() - 17, pix.height() - 8, "▶")
        p.end()
        self.thumbs.item(i).setIcon(QIcon(pix))

    def previews(self, token, clips, ffmpeg):
        for i, c in enumerate(clips):
            if token.is_set():
                return
            if c.remote:
                continue
            try:
                img = thumbnail(c, ffmpeg)
            except Exception:
                continue
            if not token.is_set():
                self.preview.emit(token, i, img)

    def open(self, clips):
        self.token.set()
        self.token = threading.Event()
        self.groups = group_rows(clips, playback=True)
        self.previewed = set()
        self.speed.setCurrentIndex(1)
        self.thumbs.clear()
        ordered = []
        for i, g in enumerate(self.groups):
            for j, c in enumerate(g.clips):
                ordered.append(c)
                text = f"CH{c.channel}" + (f"    组{i + 1}" if len(self.groups) > 1 else "")
                item = QListWidgetItem(icon("play"), text + f"\n{wall(c.start)} – {wall(c.end)}")
                item.setTextAlignment(Qt.AlignCenter)
                item.setToolTip(f"{c.name}\n点击高亮通道或切换到第 {i + 1} 组")
                item.setData(Qt.UserRole, (i, j))
                self.thumbs.addItem(item)
        self.count.setText(f"可播放视频缩略图  共 {len(clips)} 个")
        self.load(0)
        if all(c.remote for c in ordered):
            return
        threading.Thread(
            target=self.previews, args=(self.token, ordered, self.ffmpeg), daemon=True
        ).start()

    def choose(self, item):
        group, index = item.data(Qt.UserRole)
        if self.index != group:
            self.load(group)
        else:
            self.focus = index if self.focus != index or self.grid_size == 1 else -1
            if self.grid_size > 1 and self.focus >= self.grid_size:
                self.set_grid(next((n for n in GRIDS if n > self.focus), 20))
            self.set_grid(self.grid_size)
            self.audio()

    def set_grid(self, n):
        if n == 1 and getattr(self, "grid_size", 1) > 1:
            self.previous_grid = self.grid_size
        elif n > 1:
            self.previous_grid = None
            self.full_grid = None
        self.grid_size = n
        cols = 4 if n == 8 else math.ceil(math.sqrt(n))
        for k, b in self.grid_buttons.items():
            b.setChecked(k == n)
        for i in range(5):
            self.grid.setColumnStretch(i, int(i < cols))
            self.grid.setRowStretch(i, int(i < n // cols))
        for i, tile in enumerate(self.tiles):
            self.grid.removeWidget(tile)
            # With more streams than cells, the focused thumbnail occupies the last cell.
            slot = n - 1 if i == self.focus and i >= n else i
            visible = slot < n and not (i == n - 1 and self.focus >= n)
            if visible:
                self.grid.addWidget(tile, slot // cols, slot % cols)
            tile.setVisible(visible)
            tile.active(i == self.focus)

    def load(self, index):
        self.release()
        self.index = index
        g = self.group
        self.focus = -1
        self.grid_size = 1
        self.previous_grid = self.full_grid = None
        self.now = g.start
        self.prev.setEnabled(index > 0)
        self.next.setEnabled(index + 1 < len(self.groups))
        self.channels.setToolTip(
            f"同步回放 · {len(g.clips)} 路 · 第 {index + 1}/{len(self.groups)} 组"
        )
        self.channels.setText(self.channels.toolTip())
        self.interval.setText(f"同步时段 {wall(g.start)} – {wall(g.end)}")
        self.interval.setToolTip(self.interval.text())
        self.adjust_status(self.video.width())
        while len(self.tiles) < len(g.clips):
            tile = Tile()
            tile.setParent(self.video)
            self.tiles.append(tile)
        self.set_grid(next((n for n in GRIDS if n >= len(g.clips)), 20))
        for i, tile in enumerate(self.tiles):
            tile.clear_view("正在加载…" if i < len(g.clips) else "无视频")
            tile.channel.setText(f"CH{g.clips[i].channel}" if i < len(g.clips) else "")
            tile.channel.adjustSize()
            tile.channel.setVisible(i < len(g.clips))
        self.model.clear()
        self.model.set_record(diskread.Record(index, 0, g.start, g.end, 0, 0, 0))
        self.sensors.reset(g)
        self.points.setText("轨迹点 0 个")
        self.start_streams(True)

    def start_streams(self, playing):
        self.release()
        self.entries = {}
        if any(c.remote for c in self.group.clips):
            for i, c in enumerate(self.group.clips):
                if c.remote:
                    self.entries[i] = self.cache.acquire(c.remote)
            self.set_state("playing" if playing else "paused")
            self.await_headers(self.entries)
        else:
            self.open_streams(playing)

    def await_headers(self, entries):
        if entries is not self.entries:
            return
        if any(not e.done and e.mp4 is not False for e in entries.values()):
            self.pill.setText("正在缓存…")
            QTimer.singleShot(100, self, lambda: self.await_headers(entries))
            return
        self.open_streams(self.state == "playing")

    def open_streams(self, playing):
        self.ffmpeg = AppSettings().effective_ffmpeg(find_ffmpeg())
        self.positions = {}
        self.ended = set()
        self.failed = set()
        self.last_sync = time.monotonic()
        speed = self.speed.currentData()
        for i, c in enumerate(self.group.clips):
            tile = self.tiles[i]
            bridge = tile.bridge
            frame = bridge.resume()
            progress = bridge.queued(lambda stamp, *_, k=i: self.positions.update({k: stamp}))
            ended = bridge.queued(
                lambda state="stopped", k=i: self.ended.add(k) if state == "stopped" else None
            )
            error = bridge.queued(lambda ex, k=i: self.fail(k, ex))
            offset = self.now - c.start
            entry = self.entries.get(i)
            if entry and entry.mp4 and not entry.error:
                c = replace(c, path=entry.path)
            if c.path:
                player = FileStream(c, tile, offset, speed, progress, ended, error)
            else:
                player = DiskPlayer(
                    c.part,
                    diskread.Record(0, c.channel - 1, c.start, c.end, c.size, 0, 0)
                    if entry else c.record,
                    stream_factory=entry.frames if entry else None,
                    seek_sec=int(offset),
                    speed=speed,
                    ffmpeg_path=self.ffmpeg,
                    on_video_frame=frame,
                    on_progress=progress,
                    on_state=ended,
                    on_error=error,
                    on_metadata=bridge.queued(self.metadata),
                )
            self.players.append(player)
        self.audio()
        for player in self.players:
            if not playing:
                if isinstance(player, DiskPlayer):
                    player.preview_paused()
                else:
                    player.pause()
            player.start()
        self.set_state("playing" if playing else "paused")
        self.clock.start()

    def fail(self, index, error):
        if index in self.failed:
            return
        self.failed.add(index)
        self.ended.add(index)
        self.tiles[index].clear_view("回放失败")
        self.toast.emit(f"CH{self.group.clips[index].channel} · {error}")

    def metadata(self, player, ts, channel, item):
        if player not in self.players or not self.group.start <= ts <= self.group.end:
            return
        if isinstance(item, diskread.GpsFix):
            if self.model.add_point(ts, item):
                self.points.setText(f"轨迹点 {len(self.model.points)} 个")
        elif isinstance(item, diskread.AlarmFrame) and item.started:
            self.model.add_alarm(ts, diskread.format_alarm_type(item.mask))
        self.sensors.ingest(ts, item)

    def release(self):
        self.clock.stop()
        self.seek_timer.stop()
        for tile in self.tiles:
            tile.bridge.invalidate()
        for player in self.players:
            player.stop()
        self.players = []
        for entry in getattr(self, "entries", {}).values():
            entry.release()
        self.entries = {}
        self.track.buffered = 0

    def set_state(self, state):
        self.state = state
        playing = state == "playing"
        self.toggle.setText("暂停" if playing else "播放")
        self.toggle.setIcon(icon("pause" if playing else "play"))
        self.pill.setText(
            {"playing": "● 播放中", "paused": "已暂停", "ended": "已结束", "stopped": "已停止"}[
                state
            ]
        )
        color = {"playing": "#4aa3ff", "paused": "#e3b341"}.get(state, "#8b98a9")
        self.pill.setStyleSheet(
            f"color:{color};background:#1f2935;border-radius:8px;padding:2px 5px"
        )
        self.model.set_playback_state(state)
        self.model.set_speed(self.speed.currentData())
        self.display()

    def display(self):
        g = self.group
        self.times.setText(f"当前 {wall(self.now)} / 时长 {duration(g.length)}")
        self.track.set_range(g.start, g.end, g.start, self.now)
        self.sensors.update_time(self.now)
        self.model.set_progress(self.now, self.now - g.start, g.length)

    def tick(self):
        if self.state != "playing" or self.seek_timer.isActive() or self.track.handle:
            return
        if self.entries:
            first = sum(len(g.clips) for g in self.groups[:self.index])
            for index in self.entries:
                image = self.tiles[index].image
                if first + index not in self.previewed and not image.isNull():
                    self.set_preview(self.token, first + index, image)
                    self.previewed.add(first + index)
            total = sum(e.source.size for e in self.entries.values())
            received = sum(e.available for e in self.entries.values())
            self.track.buffered = min(1 if e.done and not e.error else
                                      min(.99, e.available / e.source.size) if e.source.size else 0
                                      for e in self.entries.values())
            self.track.update()
            if all(e.done for e in self.entries.values()):
                self.pill.setText("● 播放中")
            else:
                self.pill.setText(f"缓存 {min(99, received * 100 // total)}%" if total else "缓存中…")
        alive = [i for i in range(len(self.players)) if i not in self.ended]
        if alive:
            if not all(i in self.positions for i in alive):
                return
            self.now = max(self.now, min(self.group.end, min(self.positions[i] for i in alive)))
            for i in alive:
                player = self.players[i]
                drift = self.positions[i] - self.now
                if isinstance(player, FileStream):
                    if drift > 0.25 and time.monotonic() - self.last_sync > 1:
                        player.player.setPosition(
                            int((self.now - self.group.clips[i].start) * 1000)
                        )
                        self.last_sync = time.monotonic()
                elif drift > 0.18 and not player.is_paused:
                    player.pause()
                elif drift < 0.06 and player.is_paused:
                    player.resume()
            self.display()
            if self.now < self.group.end:
                return
        failed = len(self.failed) == len(self.players)
        self.release()
        if self.index + 1 < len(self.groups):
            self.toast.emit(f"切换至第 {self.index + 2} 组")
            self.load(self.index + 1)
        elif failed:
            self.now = self.group.start
            self.set_state("stopped")
        else:
            self.now = self.group.end
            self.set_state("ended")
            self.toast.emit(f"回放结束（共 {len(self.groups)} 组）")

    def toggle_play(self):
        if self.state == "playing":
            for p in self.players:
                p.pause()
            self.set_state("paused")
        elif self.state == "ended":
            self.load(0)
        elif not self.players and getattr(self, "entries", None):
            self.set_state("playing")
        elif not self.players:
            self.start_streams(True)
        else:
            for p in self.players:
                p.resume()
            self.set_state("playing")

    def stop(self):
        self.release()
        self.now = self.group.start
        for tile in self.tiles:
            tile.clear_view("无视频" if not tile.channel.text() else "已停止")
        self.set_state("stopped")

    def change_speed(self):
        rate = self.speed.currentData()
        for p in self.players:
            p.set_speed(rate)
        self.model.set_speed(rate)
        self.toast.emit("播放倍速 " + self.speed.currentText())

    def seek(self, ts):
        self.now = max(self.group.start, min(self.group.end, round(ts)))
        if self.state in ("ended", "stopped") and self.now < self.group.end:
            self.set_state("paused")
        self.display()
        if not self.track.handle:
            self.seek_timer.start(140)

    def commit_seek(self):
        self.seek_timer.stop()
        if self.now >= self.group.end:
            self.release()
            self.set_state("ended")
        else:
            self.start_streams(self.state == "playing")

    def audio(self):
        self.mute.setIcon(icon("mute" if self.muted or not self.volume.value() else "volume"))
        for i, p in enumerate(self.players):
            p.volume = self.volume.value() / 100
            p.set_audio_enabled(i == max(0, self.focus) and not self.muted and p.volume > 0)

    def volume_changed(self):
        self.muted = False
        self.audio()

    def toggle_mute(self):
        self.muted = not self.muted
        self.audio()

    def snapshot(self):
        i = max(0, self.focus)
        image = self.tiles[i].image
        if image.isNull():
            self.toast.emit("当前画面尚无可抓取的视频帧")
            return
        c = self.group.clips[i]
        dest = Path(AppSettings().snapshot_dir or "snapshots") / wall(c.start, "%Y%m%d")
        filename = dest / f"{Path(c.name).stem}_{wall(self.now, '%H%M%S')}.png"

        def save():
            try:
                dest.mkdir(parents=True, exist_ok=True)
                if not image.save(str(filename)):
                    raise OSError("保存图片失败")
                self.toast.emit(f"已抓图 · {filename.resolve()}")
            except OSError as ex:
                self.toast.emit(str(ex))

        threading.Thread(target=save, daemon=True).start()

    def fullscreen(self):
        self.full = not self.full
        self.fs.setText("退出" if self.full else "全屏")
        if self.full:
            if self.focus >= 0 and self.grid_size > 1:
                self.full_grid = self.grid_size
                self.set_grid(1)
            self.mid.removeWidget(self.video)
            self.video.setWindowFlag(Qt.Window, True)
            self.video.showFullScreen()
            self.video.activateWindow()
        else:
            self.video.hide()
            self.video.setWindowFlag(Qt.Window, False)
            self.mid.insertWidget(0, self.video, 155)
            if self.full_grid:
                self.set_grid(self.full_grid)
            self.video.show()
        self.video.setFocus()

    def adjust_status(self, width):
        compact = width < 615
        text = self.channels.toolTip()
        if compact:
            text = text.replace("同步回放 · ", "").replace("第 ", "")
        self.channels.setText(text)
        interval = self.interval.toolTip()
        self.interval.setText(interval.removeprefix("同步时段 ") if compact else interval)

    def eventFilter(self, obj, event):
        if (event.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick)
                and isinstance(obj, Tile) and obj in self.tiles and self.groups
                and event.button() == Qt.LeftButton):
            index = self.tiles.index(obj)
            if index >= len(self.group.clips):
                return False
            self.focus = index
            self.video.setFocus()
            for tile in self.tiles:
                tile.active(tile is obj)
            self.audio()
            if event.type() == QEvent.MouseButtonDblClick:
                if self.grid_size > 1:
                    self.set_grid(1)
                elif self.full:
                    self.fullscreen()
                elif self.previous_grid:
                    self.set_grid(self.previous_grid)
                else:
                    self.fullscreen()
            return True
        if obj is self.video and event.type() == QEvent.Resize:
            width = self.video.width()
            self.controls.setDirection(
                self.controls.Direction.TopToBottom
                if width < 635
                else self.controls.Direction.LeftToRight
            )
            self.grid_title.setVisible(width > 675)
            self.volume.setFixedWidth(40 if width <= 675 else 68)
            self.help.setVisible(width > 520)
            self.channels.setVisible(width > 400)
            self.adjust_status(width)
        if self.full and obj is self.video and event.type() == QEvent.Close:
            event.ignore()
            self.fullscreen()
            return True
        if event.type() != QEvent.KeyPress or not self.isVisible() or not self.groups:
            return False
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return False
        if (
            isinstance(QApplication.focusWidget(), (QComboBox, QLineEdit))
            and event.key() != Qt.Key_Escape
        ):
            return False
        if event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return False
        actions = {
            Qt.Key_Space: self.toggle_play,
            Qt.Key_F: self.fullscreen,
            Qt.Key_M: self.toggle_mute,
            Qt.Key_Left: lambda: self.seek(self.now - 5),
            Qt.Key_Right: lambda: self.seek(self.now + 5),
        }
        if self.full:
            actions[Qt.Key_Escape] = self.fullscreen
        elif self.previous_grid:
            actions[Qt.Key_Escape] = lambda: self.set_grid(self.previous_grid)
        if event.key() in actions:
            actions[event.key()]()
            return True
        return False

    def resizeEvent(self, e):
        self.sensors.normal_height = min(230, max(140, self.height() // 3))
        if self.sensors.expanded:
            self.sensors.setFixedHeight(self.sensors.normal_height)

    def leave(self):
        if self.full:
            self.fullscreen()
        if self.state == "playing":
            self.toggle_play()
            self.toast.emit("已暂停回放")

    def shutdown(self):
        self.token.set()
        self.release()
        if self.full:
            self.fullscreen()
        self.map.shutdown()
        QApplication.instance().removeEventFilter(self)
