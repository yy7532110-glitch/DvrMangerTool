"""本机性能对照。输出为毫秒，模拟器首帧包含编码端启动开销。"""
import os
import sys
from pathlib import Path
from threading import Event
from time import perf_counter, sleep
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
root = Path(__file__).resolve().parents[1]
source = root / ".baseline" if "--baseline" in sys.argv else root
if not (source / "cooclient/media.py").exists():
    raise SystemExit(f"缺少对照源码 {source}")
sys.path.insert(0, str(source))
# 允许从不含二进制依赖的备份目录运行对照。
os.environ.setdefault("FFMPEG_PATH", str(root / "third_party/ffmpeg/bin/ffmpeg.exe"))

from PySide6.QtWidgets import QApplication
from cooclient import protocol as P
from cooclient.media import MediaStream
from cooclient.simulator import DeviceSimulator
from cooclient.ui.play_view import FrameBridge, VideoWidget


def burst(app):
    video = VideoWidget()
    video.resize(480, 270)
    bridge = FrameBridge(video)
    calls = []
    render = video.set_frame

    def record(data, w, h):
        calls.append(data[0])
        render(data, w, h)

    video.set_frame = record
    frames = [bytes([i]) * (1280 * 720 * 3) for i in range(48)]
    render(frames[0], 1280, 720)
    start = perf_counter()
    for frame in frames:
        bridge.push(frame, 1280, 720)
    app.processEvents()
    elapsed = (perf_counter() - start) * 1000
    assert calls[-1] == 47
    print(f"48 帧突发，绘制 {len(calls)} 帧，耗时 {elapsed:.2f} ms")


def slow_connect():
    def slow(*args):
        sleep(.3)
        raise TimeoutError()

    with patch("cooclient.media.TCPClient.open_stream", slow):
        stream = MediaStream("127.0.0.1", 1, "")
        start = perf_counter()
        try:
            stream.start()
        except TimeoutError:
            pass  # 改动前的同步连接
        print(f"模拟慢连接，start 返回 {(perf_counter() - start) * 1000:.2f} ms")
        stream.stop()


def first_frame(codec, port):
    done = Event()
    sim = DeviceSimulator(port=port, video_codec=codec)
    sim.start()
    stream = MediaStream("127.0.0.1", port, P.build_real_play(1, 0, 1),
                         on_video_frame=lambda *_: done.set(), on_error=print)
    try:
        start = perf_counter()
        stream.start()
        if not done.wait(8):
            raise TimeoutError(f"{codec} 首帧超时")
        print(f"{codec} 首帧解码 {(perf_counter() - start) * 1000:.2f} ms")
    finally:
        stream.stop()
        sim.stop()
        sleep(.4)


if __name__ == "__main__":
    app = QApplication([])
    burst(app)
    slow_connect()
    first_frame("h264", 15969)
    first_frame("hevc", 15970)
