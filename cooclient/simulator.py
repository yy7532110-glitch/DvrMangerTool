"""设备模拟器 (用于无硬件环境下的端到端自测)。

监听指定 TCP 端口, 响应协议中的各 XML 控制指令, 并用 ffmpeg 生成
测试 H264 + G711A 码流, 按 28 字节帧格式推送, 以模拟真实设备。
运行: python -m cooclient.simulator --port 5677
"""

from __future__ import annotations

import argparse
import struct
import subprocess
import threading
import time
from typing import List, Tuple

from .ffmpeg_locate import find_ffmpeg
from .protocol import FRAME_AUDIO, FRAME_I, FRAME_P
from .platform_util import hidden_subprocess_kwargs

HISI_AUDIO_HEADER = b"\x00\x01\x64\x00"


# ---------------------------------------------------------------------------
# 帧封装
# ---------------------------------------------------------------------------
def make_frame(ftype: int, chn: int, pts: int, payload: bytes) -> bytes:
    # 字节序对齐真实设备/安卓 tjsxFrameInfo: 小端序 (little-endian)。
    head = bytearray()
    head += b"########"
    head += struct.pack("<Q", pts)
    head += struct.pack("<I", ftype)
    head += struct.pack("<I", chn)
    head += struct.pack("<I", len(payload))
    return bytes(head) + payload


class NALUSplitter:
    """把 ffmpeg 输出的 Annex-B 字节流按起始码切成完整 NALU。"""

    def __init__(self) -> None:
        self.buf = bytearray()

    def feed(self, data: bytes) -> List[bytes]:
        self.buf += data
        out: List[bytes] = []
        data = bytes(self.buf)
        positions: List[Tuple[int, int]] = []
        i = 0
        while True:
            i4 = data.find(b"\x00\x00\x00\x01", i)
            i3 = data.find(b"\x00\x00\x01", i)
            if i4 != -1 and (i3 == -1 or i4 <= i3):
                s, sl = i4, 4
            elif i3 != -1:
                s, sl = i3, 3
            else:
                break
            positions.append((s, sl))
            i = s + sl
        if len(positions) >= 2:
            for k in range(len(positions) - 1):
                out.append(data[positions[k][0]:positions[k + 1][0]])
            self.buf = self.buf[positions[-1][0]:]
        return out


# ---------------------------------------------------------------------------
# 模拟器
# ---------------------------------------------------------------------------
class DeviceSimulator:
    def __init__(self, port: int = 5677, ffmpeg_path: str = None,
                 video_codec: str = "h264"):
        self.port = port
        self.ffmpeg = ffmpeg_path or find_ffmpeg()
        self.video_codec = video_codec  # 'h264' / 'hevc'
        self._sock = None
        self._running = False

    def start(self) -> None:
        import socket
        self._running = True
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("0.0.0.0", self.port))
        self._sock.listen(8)
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def stop(self) -> None:
        self._running = False
        if self._sock:
            try:
                self._sock.close()
            except Exception:
                pass

    def _accept_loop(self) -> None:
        import socket
        while self._running:
            try:
                conn, addr = self._sock.accept()
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn, addr),
                             daemon=True).start()

    # ---- 单连接处理 -------------------------------------------------------
    def _handle(self, conn, addr) -> None:
        try:
            conn.settimeout(5.0)
            xml = self._read_command(conn)
            if not xml:
                return
            cmd_id = self._extract_id(xml)
            if cmd_id in (1001, 1004, 1006):
                self._stream(conn, cmd_id)
            else:
                self._respond_control(conn, cmd_id)
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass

    @staticmethod
    def _read_command(conn) -> str:
        buf = bytearray()
        while b"</message>" not in buf:
            chunk = conn.recv(4096)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > 1 << 20:
                break
        return buf.decode("utf-8", errors="replace")

    @staticmethod
    def _extract_id(xml: str):
        import re
        m = re.search(r"<id>(\d+)</id>", xml)
        return int(m.group(1)) if m else -1

    # ---- 控制指令应答 -----------------------------------------------------
    def _respond_control(self, conn, cmd_id: int) -> None:
        resp = ""
        if cmd_id == 1000:
            resp = ('<message><head><version>1.1.1.1</version><id>8000</id>'
                    '</head><body><result>1</result>'
                    '<devid>013900000003</devid></body></message>')
        elif cmd_id == 1003:
            resp = self._fake_file_list()
        elif cmd_id == 1009:
            resp = ('<message><head><version>1.1.1.1</version><id>8009</id>'
                    '</head><body><record>1</record>'
                    '<diskstatus>1</diskstatus></body></message>')
        elif cmd_id == 1015:
            resp = self._fake_product_status()
        elif cmd_id == 1019:
            resp = ('<message><head><version>1.1.1.1</version><id>8019</id>'
                    '</head><body><result>0</result></body></message>')
        elif cmd_id == 1002:
            resp = ('<message><head><version>1.1.1.1</version><id>9002</id>'
                    '</head><body><filepath>/mnt/sd/rec/20240101/120000.jpg'
                    '</filepath></body></message>')
        else:
            resp = ('<message><head><version>1.1.1.1</version><id>%d</id>'
                    '</head><body><result>0</result></body></message>'
                    % (cmd_id + 7000))
        try:
            conn.sendall(resp.encode("utf-8"))
        except OSError:
            pass

    @staticmethod
    def _fake_file_list() -> str:
        files = []
        base = 1700000000
        for i in range(5):
            name = f"/mnt/sd/rec/20240101/{120000 + i*60:06d}.mp4"
            files.append(
                f"<file><name>{name}</name><size>16829797</size>"
                f"<time>60</time><date>{base + i*60}</date>"
                f"<chn>1</chn><alarmtype>0</alarmtype>"
                f"<filetype>1</filetype></file>")
        return ('<message><head><version>1.1.1.1</version><id>8003</id>'
                '</head><body><chn>1</chn><type>0</type><totalpkt>1</totalpkt>'
                '<curpkt>1</curpkt><count>5</count>' + "".join(files) +
                '</body></message>')

    @staticmethod
    def _fake_product_status() -> str:
        return ('<message><head><version>1.1.1.1</version><id>8015</id>'
                '</head><body><type>0</type>'
                '<sysstatus><hwversion>1.0</hwversion>'
                '<swversion>V2.3.1</swversion><mcuversion>1.2</mcuversion>'
                '<devid>013900000003</devid><voltage>1200</voltage>'
                '<temperature>36</temperature><acc>1</acc><lock>0</lock>'
                '<iostatus>0</iostatus><gsensor>0</gsensor>'
                '<gps>1</gps><center1>1</center1><center2>0</center2>'
                '<G4>1</G4><WIFI>1</WIFI><record>1</record></sysstatus>'
                '<productinfo><DevType>10</DevType><VChnCount>4</VChnCount>'
                '<AChnCount>1</AChnCount><InCount>4</InCount>'
                '<OutCount>2</OutCount><SerialCount>2</SerialCount>'
                '<DiskCount>1</DiskCount><DiskArry>SD</DiskArry>'
                '<AuthRst>0</AuthRst><Mac>00:11:22:33:44:55</Mac>'
                '</productinfo></body></message>')

    # ---- 媒体流推送 -------------------------------------------------------
    def _stream(self, conn, cmd_id: int) -> None:
        if not self.ffmpeg:
            return
        stop = threading.Event()
        lock = threading.Lock()
        # 下载类指令(1004/1006): 真实设备发完文件会主动关闭, 模拟器这里
        # 限制为一个较短时长后关闭, 便于下载/封装测试自然结束。
        is_download = cmd_id in (1004, 1006)
        start_t = time.time()

        if self.video_codec == "hevc":
            venc = ["-c:v", "libx265", "-preset", "ultrafast", "-g", "25",
                    "-x265-params", "log-level=error", "-f", "hevc", "-"]
        else:
            venc = ["-c:v", "libx264", "-preset", "ultrafast", "-g", "25",
                    "-f", "h264", "-"]
        vproc = subprocess.Popen(
            [self.ffmpeg, "-loglevel", "error",
             "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=25"] + venc,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            **hidden_subprocess_kwargs())
        aproc = subprocess.Popen(
            [self.ffmpeg, "-loglevel", "error",
             "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=8000",
             "-ac", "1", "-af", "aresample=8000",
             "-c:a", "pcm_alaw", "-f", "alaw", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            **hidden_subprocess_kwargs())

        splitter = NALUSplitter()
        vpts = 0
        apts = 0
        try:
            while not stop.is_set():
                if is_download and time.time() - start_t > 4:
                    break
                chunk = vproc.stdout.read(65536)
                if not chunk:
                    break
                for nalu in splitter.feed(chunk):
                    # NALU 头在起始码之后
                    hdr = nalu[4] if nalu[:4] == b"\x00\x00\x00\x01" else nalu[3]
                    nt = hdr & 0x1F
                    ftype = FRAME_I if nt in (1, 5, 6, 7, 8, 9) else FRAME_P
                    frame = make_frame(ftype, 1, vpts, nalu)
                    with lock:
                        try:
                            conn.sendall(frame)
                        except OSError:
                            stop.set()
                            break
                    vpts += 40000
                    # 每个视频帧附带约 320 字节音频(20ms*2), 与 8kHz alaw 同步
                    try:
                        audio = aproc.stdout.read(320)
                    except Exception:
                        audio = b""
                    if audio:
                        for off in range(0, len(audio), 160):
                            seg = audio[off:off + 160]
                            if not seg:
                                break
                            af = make_frame(FRAME_AUDIO, 1, apts,
                                            HISI_AUDIO_HEADER + seg)
                            with lock:
                                try:
                                    conn.sendall(af)
                                except OSError:
                                    stop.set()
                                    break
                            apts += 20000
        finally:
            stop.set()
            try:
                vproc.terminate()
            except Exception:
                pass
            try:
                aproc.terminate()
            except Exception:
                pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5677)
    ap.add_argument("--hevc", action="store_true",
                    help="生成 HEVC(H265) 测试流, 用于验证自动编码检测")
    args = ap.parse_args()
    sim = DeviceSimulator(port=args.port, video_codec="hevc" if args.hevc else "h264")
    sim.start()
    print(f"设备模拟器已启动, 监听端口 {args.port} "
          f"(codec={sim.video_codec}, Ctrl+C 退出)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        sim.stop()


if __name__ == "__main__":
    main()
