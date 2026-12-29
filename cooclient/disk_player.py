"""录像分区播放器 —— 支持按时间记录回放与按物理块(Unit)直读回放。

参考 MDVRPlayer 回放控制能力, 支持:
  - 记录模式 (DR_StartRead + DR_SeekTime 按秒定位)
  - 物理块直读模式 (DR_StartUnitRead 忽略损坏索引直接扫块回放, 可选通道过滤)
  - 暂停 / 继续 / 单帧步进 (Step Frame)
  - 倍速控制 (0.25X ~ 16X) 与『只播I帧』高速抽帧模式
  - 音频同步解码输出 (G711A / PCM, 独立状态开关)
  - 实时缓存最新 RGB24 帧以支持一键无损抓拍 PNG/JPG
"""

from __future__ import annotations

import threading
import time
from typing import Callable, Dict, Optional, Tuple

from collections import deque
from . import diskread
from .audio_out import AudioPipeline, AudioSink
from .decoder import FFmpegVideoDecoder
from .ffmpeg_locate import find_ffmpeg


class DiskPlayer:
    """播放录像分区中的一段记录 (Record) 或整个物理存储块 (Unit)。"""

    def __init__(
        self,
        part_idx: int,
        record: Optional[diskread.Record] = None,
        *,
        unit_id: Optional[int] = None,
        stream_factory=None,
        chn_filter: int = -1,
        seek_sec: int = 0,
        speed: float = 1.0,
        iframe_only: bool = False,
        audio_on: bool = False,
        ffmpeg_path: Optional[str] = None,
        on_video_frame: Optional[Callable[[bytes, int, int], None]] = None,
        on_resize: Optional[Callable[[int, int], None]] = None,
        on_state: Optional[Callable[[str], None]] = None,
        on_error: Optional[Callable[[Exception], None]] = None,
        on_progress: Optional[Callable[[int, int, int], None]] = None,
        on_stream_info: Optional[Callable[[Dict], None]] = None,
        on_metadata: Optional[Callable] = None,
    ) -> None:
        if record is None and unit_id is None:
            raise ValueError("record 与 unit_id 至少需要指定一个")
        self.stream_factory = stream_factory
        self._preroll = 0
        self._decoded_times = deque()
        self.part_idx = part_idx
        self.record = record
        self.unit_id = unit_id
        self.chn_filter = chn_filter
        self.seek_sec = max(0, int(seek_sec))
        self.ffmpeg = ffmpeg_path or find_ffmpeg()
        self.on_video_frame = on_video_frame
        self.on_resize = on_resize
        self.on_state = on_state
        self.on_error = on_error
        # on_progress(wall_ts, elapsed_sec, duration_sec) 时间为浮点秒(帧级精度)
        self.on_progress = on_progress
        self.on_stream_info = on_stream_info
        self.on_metadata = on_metadata

        self._speed = max(0.25, min(float(speed), 16.0))
        self._iframe_only = bool(iframe_only)
        self.volume = 1.0
        self._audio_on = bool(audio_on)
        self._paused = False
        self._step_once = False
        self._preview = False
        self._freeze_preview = False
        self._cond = threading.Condition()

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._video: Optional[FFmpegVideoDecoder] = None
        self._audio_pipe: Optional[AudioPipeline] = None
        self._pcm_sink: Optional[AudioSink] = None
        self._audio_type: Optional[int] = None

        self._frame_lock = threading.Lock()
        self._last_rgb: Optional[Tuple[bytes, int, int]] = None

    # ---- 控制属性与方法 --------------------------------------------------
    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def speed(self) -> float:
        return self._speed

    @property
    def iframe_only(self) -> bool:
        return self._iframe_only

    def set_speed(self, speed: float) -> None:
        with self._cond:
            self._speed = max(0.25, min(float(speed), 16.0))
            self._cond.notify_all()

    def set_iframe_only(self, enabled: bool) -> None:
        with self._cond:
            self._iframe_only = bool(enabled)
            self._cond.notify_all()

    def set_audio_enabled(self, enabled: bool) -> None:
        self._audio_on = bool(enabled)
        if not enabled:
            self._stop_audio()

    def preview_paused(self) -> None:
        """Prime the decoder after a paused seek until it emits one picture."""
        with self._cond:
            self._freeze_preview = False
            self._preview = True
            self._paused = True

    def pause(self) -> None:
        with self._cond:
            if not self._paused:
                self._paused = True
                if self.on_state:
                    self.on_state("paused")

    def resume(self) -> None:
        with self._cond:
            if self._paused:
                self._paused = False
                self._preview = False
                self._freeze_preview = False
                self._step_once = False
                self._cond.notify_all()
                if self.on_state:
                    self.on_state("playing")

    def toggle_pause(self) -> bool:
        """切换暂停/播放状态, 返回切换后是否处于暂停。"""
        if self._paused:
            self.resume()
        else:
            self.pause()
        return self._paused

    def step_frame(self) -> None:
        """单帧步进 (自动进入暂停并放行下一帧视频)。"""
        with self._cond:
            self._paused = True
            self._freeze_preview = False
            self._step_once = True
            self._cond.notify_all()
        if self.on_state:
            self.on_state("paused")

    def latest_frame(self) -> Optional[Tuple[bytes, int, int]]:
        """返回最近一帧解码后的 (rgb24_bytes, width, height), 供抓拍保存。"""
        with self._frame_lock:
            return self._last_rgb

    def start(self) -> None:
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        with self._cond:
            self._running = False
            self._paused = False
            self._cond.notify_all()
        if self._video is not None:
            self._video.request_stop()  # 等待进程退出和关闭管道留给 _run 的 finally
        self._stop_audio()

    # ---- 内部回调与辅助 --------------------------------------------------
    def _handle_decoded_frame(self, data: bytes, w: int, h: int) -> None:
        with self._cond:
            if self._preroll:
                self._preroll -= 1
                return
            if self._preview:
                self._preview = False
                self._freeze_preview = True
            elif self._freeze_preview:
                return
        if self.stream_factory and self._decoded_times:
            stamp = self._decoded_times.popleft()
            if self.on_progress:
                self.on_progress(self.record.start_time + stamp, stamp, self.record.duration)
        with self._frame_lock:
            self._last_rgb = (data, w, h)
        if self.on_video_frame:
            self.on_video_frame(data, w, h)

    def _wait_if_paused(self) -> bool:
        """若处于暂停则阻塞等待; 返回 False 表示播放器已停止。"""
        with self._cond:
            while self._running and self._paused and not self._step_once and not self._preview:
                self._cond.wait(timeout=0.25)
            if not self._running:
                return False
            if self._step_once:
                self._step_once = False
            return True

    def _stop_audio(self) -> None:
        pipe, self._audio_pipe = self._audio_pipe, None
        sink, self._pcm_sink = self._pcm_sink, None
        if pipe is not None:
            try:
                pipe.stop()
            except Exception:
                pass
        if sink is not None:
            try:
                sink.stop()
            except Exception:
                pass

    def _push_audio(self, f: diskread.Frame) -> None:
        # 倍速 != 1x 或只播 I 帧或关闭声音时不播音频, 防止变调爆音
        if self._paused or not self._audio_on or abs(self._speed - 1.0) > 0.05 or self._iframe_only:
            return
        try:
            fmt, payload = diskread.disk_audio(f, self._audio_type)
            if fmt == "s16le":
                if self._pcm_sink is None:
                    self._pcm_sink = AudioSink(sample_rate=8000, channels=1)
                    self._pcm_sink.start()
                self._pcm_sink.volume = self.volume
                self._pcm_sink.push(payload)
            elif fmt == "alaw":
                if self._audio_pipe is None:
                    self._audio_pipe = AudioPipeline(
                        ffmpeg_path=self.ffmpeg, sample_rate=8000, channels=1)
                    self._audio_pipe.start()
                self._audio_pipe.sink.volume = self.volume
                self._audio_pipe.push(payload)
        except Exception:
            self._audio_on = False

    # ---- 读帧 + 解码线程 ------------------------------------------------
    def _open_iterator(self):
        if self.stream_factory:
            return self.stream_factory(lambda: not self._running, self.seek_sec)
        if self.record is not None:
            return diskread.iter_stream(
                self.part_idx, self.record, seek_sec=self.seek_sec)
        assert self.unit_id is not None
        return diskread.iter_unit_stream(
            self.part_idx, self.unit_id, chn_filter=self.chn_filter)

    def _run(self) -> None:
        fps = 25.0
        last = time.perf_counter()
        first_pts: Optional[int] = 1 + self.seek_sec * 1000000 if self.stream_factory else None
        v_index = 0
        last_progress = None
        previous_video = None
        base_ts = self.record.start_time + self.seek_sec if self.record else 0
        total_dur = self.record.duration if self.record else 0

        try:
            for kind, obj in self._open_iterator():
                if not self._running:
                    break
                if kind == "info":
                    info: Dict = obj  # type: ignore[assignment]
                    self._audio_type = info.get("audio_type")
                    if info.get("frame_rate"):
                        fps = max(1.0, min(float(info["frame_rate"]), 120.0))
                    if self.record is not None:
                        codec = diskread.video_type_to_codec(info.get("video_type", 0))
                    else:
                        # unit_stream 头部无具体 record 的 EncodeParam, 用 auto 自动探测
                        codec = "auto"
                    self._ensure_decoder(codec)
                    if self.on_stream_info:
                        self.on_stream_info(info)
                elif kind == "frame":
                    if not self._wait_if_paused():
                        break
                    f: diskread.Frame = obj  # type: ignore[assignment]
                    if self.stream_factory and f.pts - 1 < self.seek_sec * 1000000:
                        if f.type in (diskread.FRAME_P, diskread.FRAME_I, diskread.FRAME_B):
                            with self._cond:
                                self._preroll += 1
                            self._video.push(f.data)
                        continue
                    if f.type in (diskread.FRAME_P, diskread.FRAME_I, diskread.FRAME_B):
                        # MDVRPlayer 策略: 勾选『只播I帧』或快放 >= 8X 时仅送关键帧解码
                        only_i = self._iframe_only or (self._speed >= 8.0)
                        if only_i and f.type != diskread.FRAME_I:
                            v_index += 1
                            continue

                        self._ensure_decoder("auto")
                        if self._video is not None:
                            if self.stream_factory:
                                self._decoded_times.append((f.pts - 1) / 1e6)
                            self._video.push(f.data)

                        # 计算当前回放进度与墙钟时间 (保留帧级小数秒, 保证轨迹图标平滑移动)
                        if first_pts is None and f.pts > 0:
                            first_pts = f.pts
                        if first_pts is not None and f.pts >= first_pts:
                            rel_sec = (f.pts - first_pts) / 1_000_000.0
                        else:
                            rel_sec = v_index / max(1.0, fps)
                        elapsed = self.seek_sec + rel_sec
                        wall_ts = (base_ts + rel_sec) if base_ts > 0 else 0.0
                        if not self.stream_factory and self.on_progress and (v_index % 2 == 0 or only_i):
                            progress = (wall_ts, elapsed, total_dur)
                            if progress != last_progress:
                                self.on_progress(*progress)
                                last_progress = progress

                        v_index += 1

                        # 按帧率与倍速节拍限速
                        eff_fps = max(1.0, fps * self._speed)
                        if only_i:
                            # 只播 I 帧时每帧代表约 1 个 GOP (约 1 秒), 按倍速缩放间隔
                            step_interval = max(0.03, 0.5 / max(1.0, self._speed))
                        else:
                            step_interval = 1.0 / eff_fps
                        if self.stream_factory:
                            if previous_video is not None and 0 < f.pts - previous_video <= 2000000:
                                step_interval = (f.pts - previous_video) / 1e6 / self._speed
                            previous_video = f.pts
                        now = time.perf_counter()
                        sleep_t = step_interval - (now - last)
                        if sleep_t > 0.002:
                            time.sleep(min(sleep_t, 0.5))
                        last = time.perf_counter()
                    elif f.type in (diskread.FRAME_G726, diskread.FRAME_PCM):
                        self._push_audio(f)
                    elif self.on_metadata and f.type in (diskread.FRAME_ALARM, diskread.FRAME_BINARY):
                        metadata = diskread.parse_metadata(f)
                        if metadata is not None:
                            offset = v_index / fps
                            if first_pts is not None and f.pts > 0:
                                offset = max(0, (f.pts - first_pts) / 1_000_000)
                            if total_dur and self.seek_sec + offset >= total_dur + 1:
                                continue
                            self.on_metadata(self, base_ts + offset, f.chn, metadata)
        except Exception as e:  # noqa: BLE001
            if self.on_error:
                self.on_error(e)
        finally:
            self._running = False
            if self._video is not None:
                self._video.stop()
            self._stop_audio()
            if self.on_state:
                self.on_state("stopped")

    def _ensure_decoder(self, codec: str) -> None:
        if self._video is not None:
            return
        self._video = FFmpegVideoDecoder(
            self.ffmpeg,
            self._handle_decoded_frame,
            self.on_resize,
            self.on_error,
            codec=codec,
        )
        self._video.start()
        if self.on_state:
            self.on_state("paused" if self._paused else "playing")
