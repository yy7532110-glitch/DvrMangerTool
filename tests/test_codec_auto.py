"""编码自动检测测试: detect_stream_codec 单测 + H264/HEVC 端到端自动检测。

用法 (DvrMangerTool 目录, 已配置 PYTHONPATH):
    python tests/test_codec_auto.py
"""
from __future__ import annotations

import os
import sys
import time

from cooclient import media as M, protocol as P
from cooclient.protocol import (CODEC_H264, CODEC_HEVC, CODEC_UNKNOWN,
                                detect_stream_codec)
from cooclient.simulator import DeviceSimulator
from cooclient.ffmpeg_locate import find_ffmpeg


# ---------------------------------------------------------------------------
# 1) detect_stream_codec 单测
# ---------------------------------------------------------------------------
def test_detect_unit() -> bool:
    ok = True

    def check(name, data, expect):
        nonlocal ok
        got = detect_stream_codec(data)
        status = "OK" if got == expect else "FAIL"
        if got != expect:
            ok = False
        print(f"  [detect] {name}: got={got} expect={expect}  {status}")

    # H264 SPS (NAL type 7 -> 0x67)
    check("h264 sps", b"\x00\x00\x00\x01\x67\x64\x00\x1f\xac", CODEC_H264)
    # H264 IDR (NAL type 5 -> 0x65) 回退判定
    check("h264 idr", b"\x00\x00\x01\x65\x01\x02\x03\x04", CODEC_H264)
    # HEVC VPS (NAL type 32 -> 0x40): (0x40>>1)&0x3F = 32
    check("hevc vps", b"\x00\x00\x00\x01\x40\x01\x0c\x01\xff", CODEC_HEVC)
    # HEVC SPS (NAL type 33 -> 0x42): (0x42>>1)&0x3F = 33
    check("hevc sps", b"\x00\x00\x00\x01\x42\x01\x01\x01\x60", CODEC_HEVC)
    # HEVC IDR (NAL type 19 -> 0x26): (0x26>>1)&0x3F = 19
    check("hevc idr", b"\x00\x00\x01\x26\x01\x02\x03", CODEC_HEVC)
    # 无起始码 / 太短 -> unknown
    check("unknown short", b"\x01\x02\x03", CODEC_UNKNOWN)
    return ok


# ---------------------------------------------------------------------------
# 2) 端到端: MediaStream(codec='auto') 对接 H264 / HEVC 模拟器
# ---------------------------------------------------------------------------
def run_codec_e2e(codec: str, port: int) -> dict:
    FF = find_ffmpeg()
    vcount = {"n": 0}
    wh = {"w": 0, "h": 0}
    state_seen = {"playing": False}

    def on_video(rgb, w, h):
        vcount["n"] += 1
        wh["w"], wh["h"] = w, h

    def on_state(s):
        if s == "playing":
            state_seen["playing"] = True

    sim = DeviceSimulator(port=port, video_codec=codec)
    sim.start()
    time.sleep(1.0)

    ms = M.MediaStream("127.0.0.1", port, P.build_real_play(0, 0, 1),
                       ffmpeg_path=FF, on_video_frame=on_video,
                       on_state=on_state, video_codec="auto")
    ms.start()
    time.sleep(3.0)
    ms.stop()
    time.sleep(0.3)
    sim.stop()

    return {
        "video_codec": codec,
        "decoded_frames": vcount["n"],
        "wh": (wh["w"], wh["h"]),
        "detected_codec": ms.video.detected_codec,
        "playing": state_seen["playing"],
    }


def main() -> int:
    print("=== [1] detect_stream_codec 单测 ===")
    if not test_detect_unit():
        print("FAIL: detect_stream_codec 单测未通过")
        return 1
    print("PASS: detect_stream_codec 单测通过\n")

    print("=== [2] H264 / HEVC 端到端自动检测 ===")
    try:
        r_h264 = run_codec_e2e("h264", 15701)
        print(f"  h264 -> {r_h264}")
        r_hevc = run_codec_e2e("hevc", 15702)
        print(f"  hevc -> {r_hevc}")
    except Exception:
        import traceback
        traceback.print_exc()
        return 2

    ok = True
    if r_h264["decoded_frames"] == 0 or r_h264["detected_codec"] != CODEC_H264:
        print("FAIL: H264 自动检测/解码未通过")
        ok = False
    if r_hevc["decoded_frames"] == 0 or r_hevc["detected_codec"] != CODEC_HEVC:
        print("FAIL: HEVC 自动检测/解码未通过")
        ok = False

    if ok:
        print("\nPASS: H264/H265 自动编码检测端到端通过")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
