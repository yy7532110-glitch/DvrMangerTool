"""媒体流编排: 建立长连接, 读取 28 字节帧流, 分发视频/音频给解码器。

- 实时预览: 发送 1001, 持续读取帧流 -> 解码渲染 + 播放音频。
- 录像回放: 发送 1004/1006, 设备通常也回帧流 -> 同上;
  若返回标准 mp4, 则保存为文件并通过 on_file 回调交给上层播放。
"""

from __future__ import annotations

import os
import queue
import socket
import struct
import subprocess
import tempfile
import threading
from typing import Callable, Optional

from .protocol import (CODEC_H264, CODEC_HEVC, CODEC_UNKNOWN, FRAME_AUDIO,
                       FRAME_B, FRAME_I, FRAME_P, FrameParser,
                       detect_stream_codec, looks_like_mp4)
from .transport import TCPClient
from .decoder import FFmpegVideoDecoder
from .ffmpeg_locate import find_ffmpeg
from .platform_util import hidden_subprocess_kwargs


class MediaStream:
    def __init__(self,
                 host: str,
                 port: int,
                 cmd_xml: str,
                 ffmpeg_path: Optional[str] = None,
                 on_video_frame: Optional[Callable[[bytes, int, int], None]] = None,
                 on_resize: Optional[Callable[[int, int], None]] = None,
                 on_state: Optional[Callable[[str], None]] = None,
                 on_error: Optional[Callable[[Exception], None]] = None,
                 on_file: Optional[Callable[[str], None]] = None,
                 audio_pipeline=None,
                 tmp_dir: Optional[str] = None,
                 video_codec: str = "auto"):
        self.host = host
        self.port = port
        self.cmd_xml = cmd_xml
        self.ffmpeg = ffmpeg_path or find_ffmpeg()
        self.on_video_frame = on_video_frame
        self.on_resize = on_resize
        self.on_state = on_state
        self.on_error = on_error
        self.on_file = on_file
        self.audio_pipeline = audio_pipeline
        self.tmp_dir = tmp_dir
        self.video_codec = video_codec  # 'h264' / 'hevc' / 'auto'
        self.video = FFmpegVideoDecoder(self.ffmpeg, on_video_frame,
                                        on_resize, self._safe_error,
                                        codec=self.video_codec)
        self._sock = None
        self._thread = None
        self._cancelled = threading.Event()
        self._audio_enabled = threading.Event()
        if audio_pipeline is not None:
            self._audio_enabled.set()
        self.mode = "unknown"
        # 音频与视频解耦: 读取线程只入队, 由独立音频线程消费。
        # 有界队列, 满时丢弃最旧音频, 保证音频后端(如 QAudioSink)阻塞
        # 时绝不拖累视频解码。
        self._aq: "Optional[queue.Queue]" = None
        self._audio_thread: Optional[threading.Thread] = None

    # ---- 生命周期 ---------------------------------------------------------
    def start(self) -> None:
        """每个实例对应一路播放。连接和首包等待在后台完成，失败通过 on_error 返回。"""
        if self._thread is not None:
            raise RuntimeError("请为新一轮播放创建 MediaStream")
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        # 唤醒阻塞的 recv。连接尚未返回时, _reader 接管并关闭迟到的 socket。
        if self._cancelled.is_set():
            return
        self._cancelled.set()
        self.video.request_stop()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def set_audio_enabled(self, enabled: bool) -> None:
        """只切换音频消费, 保持视频连接和解码器不变。"""
        if enabled:
            self._audio_enabled.set()
        else:
            self._audio_enabled.clear()

    def _reader(self) -> None:
        try:
            if self._cancelled.is_set():
                return
            cli = TCPClient(self.host, self.port, connect_timeout=5.0, read_timeout=10.0)
            with cli.open_stream(self.cmd_xml) as sock:
                self._sock = sock
                if self._cancelled.is_set():
                    return
                first = sock.recv(65536)
                if self._cancelled.is_set():
                    return
                if not first:
                    raise ConnectionError("设备未返回媒体数据")
                sock.settimeout(None)
                if looks_like_mp4(first):
                    self._run_file_mode(first)
                else:
                    self._run_frame_mode(first)
        except Exception as e:
            self._safe_error(e)
        finally:
            self._sock = None
            self._cancelled.set()
            self.video.stop()
            self._safe_state("stopped")

    def _run_frame_mode(self, first: bytes) -> None:
        self.mode = "frame"
        self.video.start()
        self._safe_state("playing")
        parser = FrameParser()
        data = first
        while data and not self._cancelled.is_set():
            for f in parser.feed(data):
                if self._cancelled.is_set():
                    return
                self._dispatch(f)
            data = self._sock.recv(65536)

    def _audio_worker(self) -> None:
        """首次收到需要播放的音频才初始化后端，始终在同一线程创建和关闭。"""
        pipeline = self.audio_pipeline
        try:
            if pipeline is None:
                from .audio_out import AudioPipeline
                pipeline = AudioPipeline(ffmpeg_path=self.ffmpeg)
            pipeline.start()
            while not self._cancelled.is_set():
                try:
                    item = self._aq.get(timeout=0.1)
                except queue.Empty:
                    continue
                if self._audio_enabled.is_set() and not self._cancelled.is_set():
                    pipeline.push(item)
        except Exception:
            # 音频不可用不应打断视频。
            self._audio_enabled.clear()
        finally:
            if pipeline is not None:
                pipeline.stop()

    def _run_file_mode(self, first: bytes) -> None:
        self.mode = "file"
        fd, path = tempfile.mkstemp(suffix=".mp4", dir=self.tmp_dir)
        self._tmp_path = path
        complete = False
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(first)
                while not self._cancelled.is_set():
                    chunk = self._sock.recv(65536)
                    if not chunk:
                        break
                    f.write(chunk)
            complete = not self._cancelled.is_set()
            if complete and self.on_file:
                self.on_file(path)
        finally:
            if not complete:
                os.remove(path)

    def _dispatch(self, f) -> None:
        if f.frame_type in (FRAME_P, FRAME_I, FRAME_B):
            self.video.push(f.payload)
        elif f.frame_type == FRAME_AUDIO and self._audio_enabled.is_set():
            if self._aq is None:
                self._aq = queue.Queue(maxsize=64)
                self._audio_thread = threading.Thread(target=self._audio_worker, daemon=True)
                self._audio_thread.start()
            # 非阻塞入队; 队列满则丢弃最旧一帧, 保证视频不被音频拖慢。
            try:
                self._aq.put_nowait(f.payload)
            except queue.Full:
                try:
                    self._aq.get_nowait()
                    self._aq.put_nowait(f.payload)
                except queue.Empty:
                    pass

    def _safe_error(self, e: Exception) -> None:
        if self.on_error and not self._cancelled.is_set():
            self.on_error(e)

    def _safe_state(self, s: str) -> None:
        if self.on_state:
            self.on_state(s)


# ---------------------------------------------------------------------------
# 录像下载: 把一整段录像保存为本地 mp4
# ---------------------------------------------------------------------------
def download_recording(host: str, port: int, cmd_xml: str,
                       dest_mp4: str,
                       ffmpeg_path: Optional[str] = None,
                       on_progress: Optional[Callable[[int], None]] = None,
                       tmp_dir: Optional[str] = None) -> bool:
    """下载一段录像并封装为 mp4。

    - 帧流模式: 分离 H264/音频到临时文件, 再用 ffmpeg 封装 mp4。
    - 标准 mp4 模式: 直接写盘。
    返回是否成功。
    """
    ffmpeg = ffmpeg_path or find_ffmpeg()
    cli = TCPClient(host, port, connect_timeout=5.0, read_timeout=30.0)
    sock = cli.open_stream(cmd_xml)
    sock.settimeout(None)
    parser = FrameParser()
    v_fd, v_path = tempfile.mkstemp(suffix=".h264", dir=tmp_dir)
    a_fd, a_path = tempfile.mkstemp(suffix=".alaw", dir=tmp_dir)
    import os as _os
    v_file = _os.fdopen(v_fd, "wb")
    a_file = _os.fdopen(a_fd, "wb")
    is_mp4 = False
    total = 0
    v_codec = CODEC_UNKNOWN  # 自动检测 H264/H265
    try:
        first = sock.recv(65536)
        if not first:
            return False
        if looks_like_mp4(first):
            is_mp4 = True
            v_file.close()
            a_file.close()
            _os.remove(v_path)
            _os.remove(a_path)
            with open(dest_mp4, "wb") as out:
                out.write(first)
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    total += len(chunk)
                    if on_progress:
                        on_progress(total)
            return True
        # 帧流模式
        for f in parser.feed(first):
            if f.frame_type in (FRAME_P, FRAME_I, FRAME_B):
                if v_codec == CODEC_UNKNOWN:
                    v_codec = detect_stream_codec(f.payload)
                v_file.write(f.payload)
            elif f.frame_type == FRAME_AUDIO:
                a_file.write(f.payload)
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                break
            for f in parser.feed(chunk):
                if f.frame_type in (FRAME_P, FRAME_I, FRAME_B):
                    if v_codec == CODEC_UNKNOWN:
                        v_codec = detect_stream_codec(f.payload)
                    v_file.write(f.payload)
                elif f.frame_type == FRAME_AUDIO:
                    a_file.write(f.payload)
            total += len(chunk)
            if on_progress:
                on_progress(total)
    except Exception as e:  # noqa: BLE001
        if on_progress:
            on_progress(-1)
        return False
    finally:
        try:
            v_file.close()
        except Exception:
            pass
        try:
            a_file.close()
        except Exception:
            pass
        try:
            sock.close()
        except Exception:
            pass

    # 封装 mp4 (alaw 不能直接 copy 进 mp4, 转码为 aac; 无音频则仅封装视频)
    # 视频输入格式按自动检测结果选择 (h264 / hevc)。
    try:
        v_in_fmt = "hevc" if v_codec == CODEC_HEVC else "h264"
        cmd = [ffmpeg, "-y", "-f", v_in_fmt, "-i", v_path]
        audio_ok = _os.path.getsize(a_path) > 0
        if audio_ok:
            cmd += ["-f", "alaw", "-ar", "8000", "-ac", "1", "-i", a_path]
        cmd += ["-c:v", "copy"]
        if audio_ok:
            cmd += ["-c:a", "aac", "-shortest"]
        else:
            cmd += ["-an"]
        cmd += [dest_mp4]
        subprocess.run(cmd, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=False,
                       **hidden_subprocess_kwargs())
    except Exception:
        pass
    finally:
        for p in (v_path, a_path):
            try:
                _os.remove(p)
            except Exception:
                pass
    return _os.path.isfile(dest_mp4) and _os.path.getsize(dest_mp4) > 0
