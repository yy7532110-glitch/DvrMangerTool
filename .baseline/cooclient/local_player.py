"""本地录像文件播放器。

通过 ffprobe 探测分辨率/帧率, ffmpeg 把本地视频解码为 rgb24 裸帧,
经 on_video_frame 回调推给 VideoWidget 渲染; 音频以 best-effort 方式
用 sounddevice 播放 (失败不影响视频)。

与实时预览/设备回放共用同一套 VideoWidget + FrameBridge 渲染管线,
因此「单通道全屏」对本地回放同样生效。
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import Callable, Optional

from .ffmpeg_locate import find_ffmpeg, find_ffprobe
from .platform_util import hidden_subprocess_kwargs


class LocalFilePlayer:
    """播放一个本地视频文件 (mp4/avi/mkv/...)。"""

    def __init__(self,
                 path: str,
                 ffmpeg_path: Optional[str] = None,
                 on_video_frame: Optional[Callable[[bytes, int, int], None]] = None,
                 on_state: Optional[Callable[[str], None]] = None,
                 on_error: Optional[Callable[[Exception], None]] = None,
                 on_eof: Optional[Callable[[], None]] = None,
                 with_audio: bool = True) -> None:
        self.path = path
        self.ffmpeg = ffmpeg_path or find_ffmpeg()
        self.on_video_frame = on_video_frame
        self.on_state = on_state
        self.on_error = on_error
        self.on_eof = on_eof
        self.with_audio = with_audio
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._video_proc: Optional[subprocess.Popen] = None
        self._audio_proc: Optional[subprocess.Popen] = None
        self._audio_thread: Optional[threading.Thread] = None
        self._audio_stream = None
        self._nw = hidden_subprocess_kwargs()

    # ---- 探测 -------------------------------------------------------------
    def _probe(self):
        """返回 (width, height, fps)。失败返回 (0, 0, 25)。"""
        probe = find_ffprobe()
        if not probe:
            return 0, 0, 25
        try:
            out = subprocess.run(
                [probe, "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height,r_frame_rate",
                 "-of", "default=noprint_wrappers=1", self.path],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, **self._nw).stdout or ""
            w = h = 0
            fps = 25.0
            for line in out.splitlines():
                if line.startswith("width="):
                    w = int(line.split("=", 1)[1])
                elif line.startswith("height="):
                    h = int(line.split("=", 1)[1])
                elif line.startswith("r_frame_rate="):
                    fr = line.split("=", 1)[1]
                    if "/" in fr:
                        a, b = fr.split("/", 1)
                        fps = float(a) / float(b) if float(b) else 25.0
                    else:
                        fps = float(fr)
            if w <= 0 or h <= 0:
                return 0, 0, 25
            return w, h, max(1.0, min(fps, 120.0))
        except Exception:
            return 0, 0, 25

    # ---- 生命周期 ---------------------------------------------------------
    def start(self) -> None:
        if not self.ffmpeg or not os.path.isfile(self.path):
            if self.on_error:
                self.on_error(FileNotFoundError(self.path))
            return
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        try:
            if self._video_proc:
                self._video_proc.terminate()
        except Exception:
            pass
        self._stop_audio()

    # ---- 视频解码线程 -----------------------------------------------------
    def _run(self) -> None:
        w, h, fps = self._probe()
        if w == 0:
            w, h = 1280, 720  # 探测失败时的兜底分辨率
        if self.on_state:
            self.on_state("playing")
        if self.with_audio:
            self._start_audio()
        cmd = [self.ffmpeg, "-i", self.path,
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        try:
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, **self._nw)
            self._video_proc = proc
            frame_size = w * h * 3
            interval = 1.0 / fps
            last = time.time()
            while self._running:
                data = proc.stdout.read(frame_size)
                if not data or len(data) < frame_size:
                    break
                if self.on_video_frame:
                    self.on_video_frame(data, w, h)
                # 按帧率限速, 保证回放速度正确
                now = time.time()
                sleep_t = interval - (now - last)
                if sleep_t > 0:
                    time.sleep(sleep_t)
                last = time.time()
            try:
                proc.stdout.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
            if self.on_eof:
                self.on_eof()
            if self.on_state:
                self.on_state("stopped")
        except Exception as e:  # noqa: BLE001
            if self.on_error:
                self.on_error(e)
        finally:
            self._stop_audio()

    # ---- 音频 (best-effort) ----------------------------------------------
    def _start_audio(self) -> None:
        try:
            import sounddevice as sd
            probe = find_ffprobe()
            sr = 44100
            if probe:
                try:
                    out = subprocess.run(
                        [probe, "-v", "error", "-select_streams", "a:0",
                         "-show_entries", "stream=sample_rate",
                         "-of", "default=noprint_wrappers=1", self.path],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        text=True, **self._nw).stdout or ""
                    for line in out.splitlines():
                        if line.startswith("sample_rate="):
                            sr = int(line.split("=", 1)[1])
                except Exception:
                    pass
            self._audio_stream = sd.RawOutputStream(
                samplerate=sr, channels=1, dtype="int16")
            self._audio_stream.start()
            self._audio_proc = subprocess.Popen(
                [self.ffmpeg, "-i", self.path, "-f", "s16le",
                 "-ar", str(sr), "-ac", "1", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **self._nw)
            self._audio_thread = threading.Thread(
                target=self._audio_run, daemon=True)
            self._audio_thread.start()
        except Exception:
            self._audio_stream = None
            self._audio_proc = None

    def _audio_run(self) -> None:
        try:
            while self._running and self._audio_proc:
                chunk = self._audio_proc.stdout.read(4096)
                if not chunk:
                    break
                if self._audio_stream is not None:
                    try:
                        self._audio_stream.write(chunk)
                    except Exception:
                        pass
        except Exception:
            pass

    def _stop_audio(self) -> None:
        try:
            if self._audio_proc:
                self._audio_proc.terminate()
        except Exception:
            pass
        try:
            if self._audio_stream is not None:
                self._audio_stream.stop()
                self._audio_stream.close()
        except Exception:
            pass
        self._audio_proc = None
        self._audio_stream = None
