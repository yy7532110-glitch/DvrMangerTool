"""音频播放输出 (G711A -> PCM)。

后端自动选择:
  - 若 PySide6.QtMultimedia 可用, 使用 QAudioSink (与 Qt 事件循环集成, 无额外依赖);
  - 否则回退到 sounddevice (捆绑 PortAudio, 跨平台可靠)。

FFmpegAudioDecoder 已把 G711A(alaw) 解出 s16le PCM, 这里负责播放。
无音频设备 (部分无头环境) 时, 播放会被安全禁用, 不影响视频。
"""

from __future__ import annotations

import threading
from typing import Optional

from . import decoder as DEC
from .ffmpeg_locate import find_ffmpeg


# ---- 后端探测 -----------------------------------------------------------
def _detect_backend() -> str:
    """返回可用的音频后端: 'sd' / 'qt' / '' (均不可用)。

    优先 sounddevice: 我们的音频播放运行在媒体工作线程(非 Qt 主线程),
    QAudioSink 依赖 Qt 事件循环, 在无事件循环的工作线程里会阻塞/抢占,
    进而拖慢视频解码; sounddevice 基于 PortAudio 回调, 线程安全且不依赖
    事件循环, 因此作为首选。仅当 sounddevice 不可用时回退到 QAudioSink。
    """
    try:
        import sounddevice  # noqa: F401
        return "sd"
    except Exception:
        pass
    try:
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink  # type: ignore  # noqa: F401
        return "qt"
    except Exception:
        pass
    return ""


BACKEND = _detect_backend()


# ---- Qt (QAudioSink) 后端 ----------------------------------------------
class _QtSink:
    def __init__(self, sample_rate: int, channels: int):
        from PySide6.QtCore import QByteArray
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink
        fmt = QAudioFormat()
        fmt.setSampleRate(sample_rate)
        fmt.setChannelCount(channels)
        # Qt6 用 SampleFormat; 旧版(Qt5)用 setSampleSize/Codec/ByteOrder/SampleType
        if hasattr(QAudioFormat, "SampleFormat"):
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        else:
            fmt.setSampleSize(16)
            fmt.setCodec("audio/pcm")
            fmt.setByteOrder(QAudioFormat.LittleEndian)
            fmt.setSampleType(QAudioFormat.SignedInt)
        self._QByteArray = QByteArray
        self.output = QAudioSink(fmt)
        self.device = None

    def start(self) -> None:
        self.device = self.output.start()

    def push(self, pcm: bytes) -> None:
        if self.device is not None:
            self.device.write(self._QByteArray(pcm))

    def stop(self) -> None:
        try:
            self.output.stop()
        except Exception:
            pass
        self.device = None


# ---- sounddevice 后端 ---------------------------------------------------
class _SdSink:
    def __init__(self, sample_rate: int, channels: int):
        import sounddevice as sd
        self.sr = sample_rate
        self.ch = channels
        self._sd = sd
        self.stream = None
        self._lock = threading.Lock()
        self._buf = b""

    def start(self) -> None:
        self.stream = self._sd.RawOutputStream(
            samplerate=self.sr, channels=self.ch,
            dtype="int16", callback=self._cb)
        self.stream.start()

    def _cb(self, outdata, frames, time_info, status) -> None:
        n = len(outdata)
        with self._lock:
            data = self._buf[:n]
            self._buf = self._buf[n:]
        if len(data) < n:
            # 填充静音, 避免爆音
            outdata[:] = data + b"\x00" * (n - len(data))
        else:
            outdata[:] = data

    def push(self, pcm: bytes) -> None:
        with self._lock:
            self._buf += pcm

    def stop(self) -> None:
        try:
            if self.stream is not None:
                self.stream.stop()
                self.stream.close()
        except Exception:
            pass
        self.stream = None
        self._buf = b""


class AudioSink:
    """播放 s16le PCM 的抽象输出, 自动选择后端。"""

    def __init__(self, sample_rate: int = 8000, channels: int = 1):
        self.sample_rate = sample_rate
        self.channels = channels
        if BACKEND == "qt":
            self._impl = _QtSink(sample_rate, channels)
        else:
            self._impl = _SdSink(sample_rate, channels)

    @property
    def backend_name(self) -> str:
        return BACKEND or "none"

    def start(self) -> None:
        self._impl.start()

    def push(self, pcm: bytes) -> None:
        self._impl.push(pcm)

    def stop(self) -> None:
        self._impl.stop()


class AudioPipeline:
    """组合 FFmpegAudioDecoder(alaw->s16le) + AudioSink, 对外暴露 push(alaw)。

    start() 若音频设备不可用, 会安全禁用音频 (不影响视频流)。
    """

    def __init__(self, ffmpeg_path: Optional[str] = None,
                 sample_rate: int = 8000, channels: int = 1):
        self.ffmpeg = ffmpeg_path or find_ffmpeg()
        self.sample_rate = sample_rate
        self.channels = channels
        self.decoder = DEC.FFmpegAudioDecoder(
            self.ffmpeg, sample_rate, channels, on_pcm=self._on_pcm)
        self.sink = AudioSink(sample_rate, channels)
        self._enabled = True

    @property
    def backend_name(self) -> str:
        return self.sink.backend_name

    def start(self) -> None:
        try:
            self.sink.start()
        except Exception:
            # 无音频设备 / 后端初始化失败 -> 仅禁用音频
            self._enabled = False
            try:
                self.sink.stop()
            except Exception:
                pass
            return
        try:
            self.decoder.start()
        except Exception:
            self._enabled = False

    def _on_pcm(self, pcm: bytes) -> None:
        if self._enabled:
            self.sink.push(pcm)

    def push(self, alaw: bytes) -> None:
        if self._enabled and alaw:
            self.decoder.push(alaw)

    def stop(self) -> None:
        try:
            self.decoder.stop()
        except Exception:
            pass
        try:
            self.sink.stop()
        except Exception:
            pass
        self._enabled = False
