"""G.711 A-law 逐帧解码为 s16le PCM，优先使用 sounddevice 输出。"""

from __future__ import annotations

import threading
from typing import Optional

def _alaw_sample(code: int) -> int:
    code ^= 0x55
    segment = (code >> 4) & 7
    magnitude = ((code & 15) << 4) + 8
    if segment:
        magnitude = (magnitude + 256) << (segment - 1)
    return magnitude if code & 0x80 else -magnitude


# 每个 A-law 字节独立解码，避免子进程管道攒满一整块才输出。
_ALAW_LO = bytes(_alaw_sample(i) & 255 for i in range(256))
_ALAW_HI = bytes((_alaw_sample(i) >> 8) & 255 for i in range(256))


def decode_alaw(data: bytes) -> bytes:
    pcm = bytearray(2 * len(data))
    pcm[::2] = data.translate(_ALAW_LO)
    pcm[1::2] = data.translate(_ALAW_HI)
    return bytes(pcm)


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
        self._priming = True
        self._prefill = sample_rate * channels * 2 * 60 // 1000

    def start(self) -> None:
        self.stream = self._sd.RawOutputStream(
            samplerate=self.sr, channels=self.ch,
            dtype="int16", callback=self._cb)
        self.stream.start()

    def _cb(self, outdata, frames, time_info, status) -> None:
        n = len(outdata)
        with self._lock:
            # 预留 60 ms 以吸收视频帧间隔和到包抖动，欠载后重新缓冲。
            if self._priming and len(self._buf) < max(n, self._prefill):
                outdata[:] = bytes(n)
                return
            self._priming = len(self._buf) < n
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
        self.volume = 1.0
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
        if self.volume < 1.0:
            from array import array
            # Native signed shorts are little-endian on Windows.
            gain = self.volume
            pcm = array("h", (int(v * gain) for v in memoryview(pcm).cast("h"))).tobytes()
        self._impl.push(pcm)

    def stop(self) -> None:
        self._impl.stop()


class AudioPipeline:
    """逐帧解码 G.711A 并送入 AudioSink, 对外暴露 push(alaw)。

    start() 若音频设备不可用, 会安全禁用音频 (不影响视频流)。
    """

    def __init__(self, ffmpeg_path: Optional[str] = None,
                 sample_rate: int = 8000, channels: int = 1):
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

    def push(self, alaw: bytes) -> None:
        if self._enabled and alaw:
            self.sink.push(decode_alaw(alaw))

    def stop(self) -> None:
        try:
            self.sink.stop()
        except Exception:
            pass
        self._enabled = False
