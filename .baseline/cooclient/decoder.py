"""基于 ffmpeg 的视频解码器 (无 GUI 依赖), 支持 H264 / HEVC 自动识别。

把提取出的 Annex-B NALU 喂给 ffmpeg, 由其解码为 rgb24 裸流,
再通过回调把每帧原始字节(宽*高*3)交给上层渲染。
分辨率通过解析 ffmpeg 启动时打印到 stderr 的流信息获得。

codec 取值: 'h264' / 'hevc' / 'auto'(默认)。'auto' 模式下先缓冲视频
NALU, 检测到一个 I 帧(含 SPS/VPS)后确定编码, 再启动 ffmpeg。
"""

from __future__ import annotations

import os
import re
import subprocess
import threading
from typing import Callable, Optional

from .ffmpeg_locate import find_ffmpeg
from .protocol import (CODEC_H264, CODEC_HEVC, CODEC_UNKNOWN,
                       detect_stream_codec)
from .platform_util import hidden_subprocess_kwargs


class FFmpegVideoDecoder:
    def __init__(self,
                 ffmpeg_path: Optional[str] = None,
                 on_frame: Optional[Callable[[bytes, int, int], None]] = None,
                 on_resize: Optional[Callable[[int, int], None]] = None,
                 on_error: Optional[Callable[[Exception], None]] = None,
                 codec: str = "auto"):
        self.ffmpeg = ffmpeg_path or find_ffmpeg()
        self.on_frame = on_frame
        self.on_resize = on_resize
        self.on_error = on_error
        self.codec = codec  # 'h264' / 'hevc' / 'auto'
        self.detected_codec = CODEC_UNKNOWN
        self.proc: Optional[subprocess.Popen] = None
        self.width = 0
        self.height = 0
        self._stdout_buf = bytearray()
        self._stderr_text = ""
        self._running = False
        self._launched = False
        self._frame_bytes = 0
        # auto 模式下缓冲未识别编码前的视频 NALU; 上限保护防止无限增长。
        self._pending: Optional[bytearray] = None
        self._pending_cap = 8 * 1024 * 1024

    def start(self) -> None:
        if not self.ffmpeg or not os.path.isfile(self.ffmpeg):
            raise RuntimeError("未找到 ffmpeg, 请在 PATH 中安装或设置 FFMPEG_PATH")
        self._running = True
        if self.codec != "auto":
            self._launch(self.codec)
        else:
            # 等待首个 I 帧来确定编码
            self._pending = bytearray()

    def _launch(self, codec: str) -> None:
        if self._launched:
            return
        c = codec if codec in (CODEC_H264, CODEC_HEVC) else CODEC_H264
        self.detected_codec = c
        cmd = [
            self.ffmpeg, "-loglevel", "info",
            "-f", c, "-i", "pipe:0",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1",
        ]
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, **hidden_subprocess_kwargs())
        self._launched = True
        threading.Thread(target=self._read_stderr, daemon=True).start()
        threading.Thread(target=self._read_stdout, daemon=True).start()

    def _read_stderr(self) -> None:
        try:
            assert self.proc is not None
            for raw in self.proc.stderr:
                self._stderr_text += raw.decode(errors="replace")
                if not self.width:
                    m = re.search(r"Video:\s*(h264|hevc)[^\n]*?(\d+)x(\d+)",
                                  self._stderr_text)
                    if m:
                        self.width = int(m.group(2))
                        self.height = int(m.group(3))
                        self._frame_bytes = self.width * self.height * 3
                        if self.on_resize:
                            self.on_resize(self.width, self.height)
        except Exception:
            pass

    def _read_stdout(self) -> None:
        assert self.proc is not None
        while self._running:
            chunk = self.proc.stdout.read(65536)
            if not chunk:
                break
            if not self.width:
                # 尚未拿到分辨率, 先缓存
                self._stdout_buf.extend(chunk)
                continue
            self._stdout_buf.extend(chunk)
            while len(self._stdout_buf) >= self._frame_bytes:
                frame = bytes(self._stdout_buf[:self._frame_bytes])
                del self._stdout_buf[:self._frame_bytes]
                if self.on_frame:
                    try:
                        self.on_frame(frame, self.width, self.height)
                    except Exception as e:  # noqa: BLE001
                        if self.on_error:
                            self.on_error(e)
        self._running = False

    def push(self, nalu: bytes) -> None:
        if not self._running:
            return
        if self._launched:
            if self.proc and self.proc.stdin:
                try:
                    self.proc.stdin.write(nalu)
                except (BrokenPipeError, ValueError):
                    pass
            return
        # auto 模式: 缓冲并检测编码
        if self._pending is None:
            self._pending = bytearray()
        self._pending.extend(nalu)
        detected = detect_stream_codec(bytes(self._pending))
        if detected in (CODEC_H264, CODEC_HEVC):
            self._flush_pending_and_launch(detected)
        elif len(self._pending) > self._pending_cap:
            # 缓冲超限仍未识别(罕见), 退化为 h264 以保证可用。
            self._flush_pending_and_launch(CODEC_H264)

    def _flush_pending_and_launch(self, codec: str) -> None:
        buf = bytes(self._pending) if self._pending else b""
        self._pending = None
        self._launch(codec)
        if buf and self.proc and self.proc.stdin:
            try:
                self.proc.stdin.write(buf)
            except (BrokenPipeError, ValueError):
                pass

    def stop(self) -> None:
        # 注意: 不能在 stop() 里关闭 proc.stdin, 读取线程可能正在向其写入,
        # 会造成跨线程管道死锁。直接 terminate, ffmpeg 收到信号后自行退出。
        self._running = False
        # 立即抓取本地引用并置空 self.proc: 使 stop() 幂等且线程安全,
        # 避免主线程 ms.stop() 与读取线程 finally 并发调用时二次进入
        # 在已置空的 self.proc 上访问属性而崩溃。
        proc = self.proc
        if proc is None:
            return
        self.proc = None
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass  # Windows 上进程可能已结束; 忽略
        try:
            proc.kill()
        except Exception:
            pass
        # 进程结束后显式关闭管道, 避免 GC 回收 BufferedWriter 时
        # 在已失效的 fd 上 flush, 产生 "Exception ignored" 噪音。
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass

class FFmpegAudioDecoder:
    """G711A(alaw) -> s16le PCM, 通过 ffmpeg 子进程。无 GUI 依赖。"""

    def __init__(self,
                 ffmpeg_path: Optional[str] = None,
                 sample_rate: int = 8000,
                 channels: int = 1,
                 on_pcm: Optional[Callable[[bytes], None]] = None,
                 on_error: Optional[Callable[[Exception], None]] = None):
        self.ffmpeg = ffmpeg_path or find_ffmpeg()
        self.sample_rate = sample_rate
        self.channels = channels
        self.on_pcm = on_pcm
        self.on_error = on_error
        self.proc: Optional[subprocess.Popen] = None
        self._running = False

    def start(self) -> None:
        if not self.ffmpeg or not os.path.isfile(self.ffmpeg):
            raise RuntimeError("未找到 ffmpeg")
        cmd = [
            self.ffmpeg, "-loglevel", "error",
            "-f", "alaw", "-ar", str(self.sample_rate),
            "-ac", str(self.channels), "-i", "pipe:0",
            "-f", "s16le", "-ar", str(self.sample_rate),
            "-ac", str(self.channels), "pipe:1",
        ]
        self.proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, **hidden_subprocess_kwargs())
        self._running = True
        threading.Thread(target=self._read_stdout, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self.proc is not None
        while self._running:
            chunk = self.proc.stdout.read(4096)
            if not chunk:
                break
            if self.on_pcm:
                try:
                    self.on_pcm(chunk)
                except Exception as e:  # noqa: BLE001
                    if self.on_error:
                        self.on_error(e)
        self._running = False

    def push(self, alaw: bytes) -> None:
        if self._running and self.proc and self.proc.stdin:
            try:
                self.proc.stdin.write(alaw)
            except (BrokenPipeError, ValueError):
                pass

    def stop(self) -> None:
        # 注意: 不能在 stop() 里关闭 proc.stdin, 读取线程可能正在向其写入,
        # 会造成跨线程管道死锁。直接 terminate, ffmpeg 收到信号后自行退出。
        self._running = False
        # 立即抓取本地引用并置空 self.proc: 使 stop() 幂等且线程安全。
        proc = self.proc
        if proc is None:
            return
        self.proc = None
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass  # Windows 上进程可能已结束; 忽略
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass
