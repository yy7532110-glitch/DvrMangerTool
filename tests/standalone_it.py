"""独立进程模拟器端到端集成测试 (对应真实用户使用方式)。

用法 (在 DvrMangerTool 目录下, 且已配置 PYTHONPATH):
    python -m cooclient.simulator --port 15677 &   # 或单独终端启动
    python tests/standalone_it.py
"""
from __future__ import annotations

import os
import sys
import time
import tempfile

from cooclient import discovery as D, media as M, device as DEV, protocol as P
from cooclient.audio_out import AudioPipeline
from cooclient.ffmpeg_locate import find_ffmpeg

SIM_HOST = "127.0.0.1"
SIM_PORT = int(os.environ.get("SIM_PORT", "15677"))


def main() -> int:
    try:
        return _main()
    except Exception:
        import traceback
        traceback.print_exc()
        return 2


def _main() -> int:
    FF = find_ffmpeg()
    print(f"[it] ffmpeg = {FF}")
    if not FF:
        print("[it] WARN: ffmpeg 不可用, 仅验证控制指令/查询路径")

    # 1) 设备发现 (手动添加)
    res = D.add_manual(SIM_HOST, SIM_PORT)
    print(f"[it] add_manual -> {res}")
    dev = DEV.Device(ip=res["ip"], port=SIM_PORT,
                     mac=res.get("mac"), devid=res.get("devid"))

    # 2) 注册 / 产品状态 / 设备状态
    print(f"[it] register   -> {DEV.fetch_register(dev)}")
    print(f"[it] prodstatus -> {DEV.fetch_product_status(dev)}")
    print(f"[it] devstatus  -> {DEV.fetch_device_status(dev)}")

    # 3) 实时预览 (视频解码 + 音频管线)
    vcount = {"n": 0}
    w_seen = {"w": 0, "h": 0}

    def on_video(rgb, w, h):
        vcount["n"] += 1
        w_seen["w"], w_seen["h"] = w, h

    audio = AudioPipeline(ffmpeg_path=FF)
    print(f"[it] audio backend = {audio.backend_name} (enabled={audio._enabled})")

    ms = M.MediaStream(SIM_HOST, SIM_PORT, P.build_real_play(0, 0, 1),
                       ffmpeg_path=FF, on_video_frame=on_video,
                       audio_pipeline=audio)
    print("[it] MediaStream constructed, calling start()...", flush=True)
    ms.start()
    print("[it] ms.start() returned, sleeping 3s...", flush=True)
    time.sleep(3)
    print("[it] sleep done, calling ms.stop()...", flush=True)
    ms.stop()
    print("[it] ms.stop() returned", flush=True)
    print(f"[it] live video frames decoded = {vcount['n']} "
          f"({w_seen['w']}x{w_seen['h']}), mode={ms.mode}, "
          f"audio enabled={audio._enabled}")
    if vcount["n"] == 0:
        print("[it] FAIL: 实时预览未解码出任何视频帧")
        return 1

    # 4) 录像查询 + 下载封装 mp4
    files = DEV.query_files(dev, chn=0, file_type=0, alarm=0,
                            start=20240101000000, end=20241231235959,
                            codetype=0)
    print(f"[it] queried files = {len(files)}")
    if files:
        out = os.path.join(tempfile.gettempdir(), "standalone_it_out.mp4")
        ok = M.download_recording(SIM_HOST, SIM_PORT,
                                  P.build_stream_download(files[0]["name"]),
                                  out, ffmpeg_path=FF)
        size = os.path.getsize(out) if (ok and os.path.exists(out)) else 0
        print(f"[it] download -> {out} ({size} bytes)")
        if not ok or size == 0:
            print("[it] FAIL: 录像下载/封装失败")
            return 1

    print("[it] INTEGRATION TEST PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
