"""真实设备探针: 连接设备 IP, 注册 + 实时预览, 抓帧流并解析。

用法 (在项目根目录执行):
    python tools/probe_device.py [ip] [port] [channel] [stream] [seconds]

例如:
    python tools/probe_device.py 192.168.11.220 5677 0 0 6

仅做解析与编码探测, 不解码、不写盘(除首帧裸流), 用于确认真机字节序与 H264/HEVC。
"""

from __future__ import annotations

import os
import socket
import sys
import time

# 让脚本可直接运行 (cooclient 包在上一级项目根目录)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cooclient import protocol as P
from cooclient.protocol import FrameParser, FRAME_AUDIO, FRAME_I, FRAME_P, FRAME_B

VERSION = "1.1.1.1"


def send_xml(sock: socket.socket, cmd_id: int, body: str) -> None:
    msg = (f'<message><head><version>{VERSION}</version>'
           f'<id>{cmd_id}</id></head><body>{body}</body></message>')
    sock.sendall(msg.encode("utf-8"))


def recv_xml_best_effort(sock: socket.socket, timeout: float = 2.0) -> str:
    sock.settimeout(timeout)
    buf = bytearray()
    try:
        while b"</message>" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > 64 * 1024:
                break
    except socket.timeout:
        pass
    return bytes(buf).decode("utf-8", errors="replace")


def detect_codec_from_payload(payload: bytes) -> str:
    """扫描 Annex-B 起始码后的 NALU 头字节, 判定 h264 / hevc / unknown。

    H264: NALU type = byte & 0x1F; SPS=7, PPS=8, IDR=5
    HEVC: NALU type = (byte >> 1) & 0x3F; VPS=32, SPS=33, PPS=34, IDR=19/20
    """
    data = payload
    n = len(data)
    i = 0
    # 先扫 SPS/VPS (最可靠)
    while i < n - 4:
        # 找起始码
        if data[i:i + 4] == b"\x00\x00\x00\x01":
            off = i + 4
        elif data[i:i + 3] == b"\x00\x00\x01":
            off = i + 3
        else:
            i += 1
            continue
        if off >= n:
            break
        b = data[off]
        # H264 SPS
        if b & 0x1F == 7:
            return "h264"
        # HEVC SPS
        if (b >> 1) & 0x3F == 33:
            return "hevc"
        i = off + 1
    # 回退: 扫 IDR
    i = 0
    while i < n - 4:
        if data[i:i + 4] == b"\x00\x00\x00\x01":
            off = i + 4
        elif data[i:i + 3] == b"\x00\x00\x01":
            off = i + 3
        else:
            i += 1
            continue
        if off >= n:
            break
        b = data[off]
        if b & 0x1F == 5:
            return "h264"
        if (b >> 1) & 0x3F in (19, 20):
            return "hevc"
        i = off + 1
    return "unknown"


def hexdump(data: bytes, n: int = 96) -> str:
    out = []
    for i in range(0, min(len(data), n), 16):
        chunk = data[i:i + 16]
        hexs = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        out.append(f"{i:04x}  {hexs:<47}  {asc}")
    return "\n".join(out)


def main() -> int:
    ip = sys.argv[1] if len(sys.argv) > 1 else "192.168.11.220"
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 5677
    chn = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    stream = int(sys.argv[4]) if len(sys.argv) > 4 else 0
    secs = float(sys.argv[5]) if len(sys.argv) > 5 else 6.0

    print(f"[*] 连接 {ip}:{port} ...")
    try:
        sock = socket.create_connection((ip, port), timeout=5.0)
    except Exception as e:
        print(f"[!] 连接失败: {e}")
        return 2

    # 注意: 参照安卓 realPlayDevice(), 实时预览不再先发注册(1000),
    # 直接开连接发 1001 并读同一条 socket 的帧流。注册是另一条短连接。
    # 2) 实时预览 (同链路返回帧流; 安卓固定 chn=1, type=0, 无 link/addr/port)
    body = (f"<chn>{chn}</chn><type>0</type><stream>{stream}</stream>"
            f"<action>1</action>")
    send_xml(sock, 1001, body)
    print(f"[*] 已发送实时预览(chn={chn}, stream={stream}); 抓流 {secs}s ...")

    sock.settimeout(1.0)
    parser = FrameParser()
    video = audio = other = 0
    first_raw = b""
    codec = "unknown"
    key_dumped = False
    key_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "first_keyframe.bin")
    t0 = time.time()
    try:
        while time.time() - t0 < secs:
            try:
                data = sock.recv(65536)
            except socket.timeout:
                continue
            if not data:
                print("[*] 连接关闭")
                break
            if not first_raw:
                first_raw = data[:300]
            for f in parser.feed(data):
                if f.frame_type in (FRAME_I, FRAME_P, FRAME_B):
                    video += 1
                    if f.is_key and codec == "unknown":
                        codec = detect_codec_from_payload(f.payload)
                        if not key_dumped:
                            with open(key_path, "wb") as kf:
                                kf.write(f.payload)
                            key_dumped = True
                            print(f"[*] 首个 I 帧: codec={codec} "
                                  f"payload_len={len(f.payload)}")
                            print("[*] I 帧起始字节 (hex):")
                            print(hexdump(f.payload))
                elif f.frame_type == FRAME_AUDIO:
                    audio += 1
                else:
                    other += 1
    except KeyboardInterrupt:
        pass
    finally:
        sock.close()

    print("\n==== 解析统计 ====")
    print(f"视频帧(I/P/B): {video}")
    print(f"音频帧:        {audio}")
    print(f"其它帧:        {other}")
    print(f"检测到编码:    {codec}")
    if first_raw:
        print("\n[+] 收到的前 300 字节原始数据 (hex):")
        print(hexdump(first_raw, 300))
    print(f"\n[+] 首个 I 帧裸流已保存: {key_path if key_dumped else '(无)'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
