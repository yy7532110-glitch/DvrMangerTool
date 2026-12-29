"""无界面自测: 用设备模拟器验证 协议解析 / 帧解析 / ffmpeg 解码 / 下载。

直接运行: python tests/headless_test.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cooclient import protocol as P
from cooclient.transport import TCPClient
from cooclient.simulator import DeviceSimulator, make_frame
from cooclient.decoder import FFmpegVideoDecoder
from cooclient.media import download_recording

TEST_PORT = 15888
HOST = "127.0.0.1"

# 测试产物的临时目录放在项目内 (而非系统 %TEMP%)。
# 原因: 部分机器的安全策略/杀软按「可执行文件路径」限制外写,
# 项目内自带的 third_party/ffmpeg 可能不被信任写 %TEMP%, 会让 [4] 误报失败。
_TMP_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
os.makedirs(_TMP_ROOT, exist_ok=True)


def test_control_commands():
    print("[1] 控制指令应答解析 ...")
    cli = TCPClient(HOST, TEST_PORT, connect_timeout=3, read_timeout=5)
    # 注册
    xml = cli.send_command(P.build_register())
    res, devid = P.parse_register(xml)
    assert res == 1 and devid == "013900000003", xml
    # 产品状态
    xml = cli.send_command(P.build_product_status(0))
    info = P.parse_product_status(xml)
    assert info.get("devid") == "013900000003", info
    assert info.get("record") == 1, info
    # 设备状态
    xml = cli.send_command(P.build_device_status())
    st = P.parse_device_status(xml)
    assert st["record"] == 1, st
    # 文件查询 (chn, file_type, alarm, start, end)
    xml = cli.send_command(P.build_file_query(1, 0, 0, 0, 0))
    files = P.parse_file_list(xml)
    assert len(files) == 5, files
    assert files[0]["name"].endswith(".mp4")
    # 设备控制
    xml = cli.send_command(P.build_device_control(4))  # 重启
    assert P.parse_control_result(xml) == 0, xml
    print("    OK")


def test_frame_stream_and_decode():
    print("[2] 实时帧流 + ffmpeg 解码 ...")
    cli = TCPClient(HOST, TEST_PORT, connect_timeout=3, read_timeout=5)
    sock = cli.open_stream(P.build_real_play(1, 0, 1))
    sock.settimeout(None)

    parser = P.FrameParser()
    dec = FFmpegVideoDecoder()
    got = {"frames": 0, "w": 0, "h": 0, "video_frames": [], "audio": 0}

    def on_resize(w, h):
        got["w"], got["h"] = w, h

    def on_frame(data, w, h):
        got["frames"] += 1
        if got["frames"] <= 2:
            got["video_frames"].append((len(data), w, h))

    dec.on_resize = on_resize
    dec.on_frame = on_frame
    dec.start()

    deadline = time.time() + 6
    try:
        while time.time() < deadline and got["frames"] < 10:
            chunk = sock.recv(65536)
            if not chunk:
                break
            for f in parser.feed(chunk):
                if f.frame_type in (P.FRAME_P, P.FRAME_I, P.FRAME_B):
                    dec.push(f.payload)
                elif f.frame_type == P.FRAME_AUDIO:
                    got["audio"] += 1
    finally:
        sock.close()
        dec.stop()

    assert got["w"] == 1280 and got["h"] == 720, got
    assert got["frames"] >= 5, got
    assert got["audio"] >= 1, got
    # 校验帧字节数 = w*h*3
    for ln, w, h in got["video_frames"]:
        assert ln == w * h * 3, (ln, w, h)
    print(f"    解码出 {got['frames']} 帧视频, {got['audio']} 帧音频, "
          f"分辨率 {got['w']}x{got['h']}  OK")


def test_audio_header_strip():
    print("[3] 音频海思头剥离 ...")
    parser = P.FrameParser()
    alaw = b"\xaa" * 160
    raw = make_frame(P.FRAME_AUDIO, 1, 123, P.HISI_AUDIO_HEADER + alaw)
    frames = parser.feed(raw)
    assert len(frames) == 1
    assert frames[0].payload == alaw, frames[0].payload
    print("    OK")


def test_download():
    print("[4] 录像下载封装 mp4 ...")
    tmp = tempfile.mkdtemp(dir=_TMP_ROOT)
    dest = os.path.join(tmp, "out.mp4")
    ok = download_recording(
        HOST, TEST_PORT, P.build_stream_download("/mnt/sd/rec/x.mp4"),
        dest, on_progress=None)
    assert ok and os.path.getsize(dest) > 0, (ok, dest)
    print(f"    已生成 {dest} ({os.path.getsize(dest)} 字节)  OK")


def main():
    sim = DeviceSimulator(port=TEST_PORT)
    sim.start()
    time.sleep(0.5)
    try:
        test_control_commands()
        test_audio_header_strip()
        test_frame_stream_and_decode()
        test_download()
    finally:
        sim.stop()
    print("\n全部自测通过 ✅")


if __name__ == "__main__":
    main()
