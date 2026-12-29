"""服务器通信协议 V1.0 —— 控制指令与媒体帧解析。

参考文档《服务器通信协议V1.0(客户对接版)》及安卓参考实现
(com.coo.recoder.network.ClientCommand / av.tjsxFrameInfo)。

控制类指令：XML 文本，<message><head>...</head><body>...</body></message>
媒体类数据：帧头结构体 FrameInfo_t + 帧数据
    typedef struct {
        char      frame_head[8];  // 字符串 "########" (8 * 0x23)
        long long frame_pts;      // 帧时间戳(微秒)
        unsigned  int frame_type; // 0-P 1-I 2-B 3-音频 4-报警 5-二进制 6-PCM
        unsigned  int frame_chn;  // 通道
        unsigned  int frame_len;  // 帧数据长度
    } FrameInfo_t;                 // 共 28 字节
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

# ---------------------------------------------------------------------------
# 消息 ID
# ---------------------------------------------------------------------------
CMD_REGISTER = 1000          # 注册认证
CMD_REALPLAY = 1001          # 实时音视频
CMD_CAPTURE = 1002           # 实时抓拍
CMD_FILE_QUERY = 1003        # 文件查询
CMD_FILE_DOWNLOAD = 1004     # 文件下载(标准/设备打包)
CMD_STREAM_DOWNLOAD = 1006   # 码流下载(按帧方式, 虚拟文件)
CMD_REQUEST_KEY = 1007       # 请求关键帧
CMD_UPLOAD = 1013            # 文件上传
CMD_PRODUCT_STATUS = 1015    # 获取产品信息/状态
CMD_DEVICE_STATUS = 1009     # 设备状态(录像/磁盘等)
CMD_DEVICE_CONTROL = 1019    # 设备控制
CMD_HEARTBEAT = 9000         # 常连接心跳

# 应答 ID
RSP_REGISTER = 8000
RSP_FILE_QUERY = 8003
RSP_FILE_DOWNLOAD = 8004
RSP_STREAM_DOWNLOAD = 8006
RSP_UPLOAD = 8013
RSP_PRODUCT_STATUS = 8015
RSP_DEVICE_CONTROL = 8019

# 帧类型
FRAME_P = 0
FRAME_I = 1
FRAME_B = 2
FRAME_AUDIO = 3
FRAME_ALARM = 4
FRAME_BINARY = 5
FRAME_PCM = 6

VERSION = "1.1.1.1"

# 设备默认命令端口 (参考安卓 DevConfig.PORT = 5677)
DEFAULT_PORT = 5677

# ---------------------------------------------------------------------------
# 帧头解析
# ---------------------------------------------------------------------------
FRAME_MAGIC = b"########"          # 8 * 0x23
FRAME_HEADER_SIZE = 28             # 8(magic)+8(pts)+4(type)+4(chn)+4(len)

# 海思音频私有头: 00 01 64 00, 出现在 G711A 帧数据最前面, 需剥离
HISI_AUDIO_HEADER = b"\x00\x01\x64\x00"


def strip_hisi_audio_header(data: bytes) -> bytes:
    """海思 G.711 帧可连续封装，长度字段以 16 位字为单位。"""
    def header_at(pos):
        return (pos + 4 <= len(data) and data.startswith(b"\x00\x01", pos)
                and data[pos + 3] == 0)

    if not header_at(0):
        return data
    pos = 0
    parts = []
    while True:
        start = pos + 4
        end = start + 2 * data[pos + 2]
        if end > start and (end == len(data) or header_at(end)):
            parts.append(data[start:end])
            if end == len(data):
                break
            pos = end
        elif data.startswith(HISI_AUDIO_HEADER, pos) and header_at(start + 160):
            # 部分设备使用固定 00 01 64 00 头，但实际每段只有 160 字节。
            parts.append(data[start:start + 160])
            pos = start + 160
        else:
            # 单帧长度与头不符时保留剩余音频，不在样本中搜索特征字节。
            parts.append(data[start:])
            break
    return b"".join(parts)


# 视频编码类型
CODEC_H264 = "h264"
CODEC_HEVC = "hevc"
CODEC_UNKNOWN = "unknown"


def detect_stream_codec(data: bytes) -> str:
    """扫描 Annex-B 裸流, 自动判断是 H264 还是 HEVC(H265)。

    依据 NALU 头字节 (起始码之后的第一个字节):
      H264: nal_unit_type = byte & 0x1F;  SPS=7, PPS=8, IDR=5
      HEVC: nal_unit_type = (byte >> 1) & 0x3F; VPS=32, SPS=33, PPS=34, IDR=19/20

    先扫描 SPS/VPS (最可靠), 再回退扫描 IDR。找不到返回 'unknown'。
    注意: 真实设备 layer_id 多为 0, 两种编码的 SPS 头字节不会互相混淆
    (H264 SPS 0x67/0x77 -> (b>>1)&0x3F = 51/59, 不等于 33; HEVC SPS 0x42
     -> b&0x1F = 2, 不等于 7), 因此判定是健壮的。
    """
    n = len(data)
    if n < 5:
        return CODEC_UNKNOWN

    def _scan(for_sps: bool) -> str:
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
            if for_sps:
                if b & 0x1F == 7:          # H264 SPS
                    return CODEC_H264
                if (b >> 1) & 0x3F in (32, 33, 34):  # HEVC VPS/SPS/PPS
                    return CODEC_HEVC
            else:
                if b & 0x1F == 5:               # H264 IDR
                    return CODEC_H264
                if (b >> 1) & 0x3F in (19, 20):  # HEVC IDR
                    return CODEC_HEVC
            i = off + 1
        return CODEC_UNKNOWN

    res = _scan(for_sps=True)
    if res != CODEC_UNKNOWN:
        return res
    return _scan(for_sps=False)


@dataclass
class Frame:
    """一帧解析后的媒体数据。"""
    frame_type: int
    chn: int
    pts: int
    payload: bytes
    is_key: bool = False           # 视频 I 帧


class FrameParser:
    """增量式帧流解析器。

    持续喂入从 socket 读到的任意长度字节, 自动拼接/截断, 输出完整的
    Frame 对象。视频帧(0/1/2)的 payload 为 H264 Annex-B (含 00 00 00 01
    起始码); 音频帧(3)会剥离海思 4 字节私有头, payload 为 G711A(A-law) 数据。
    """

    def __init__(self, *, strip_audio_header=True) -> None:
        self._buf = bytearray()
        # 音频剥离 4 字节头的启发式: Android 用 (len % 10 == 4) 判断
        self._strip_audio_header = strip_audio_header

    @property
    def pending(self):
        return len(self._buf)

    def reset(self) -> None:
        self._buf = bytearray()

    @staticmethod
    def _has_h264_start(payload: bytes) -> bool:
        return (payload[:4] == b"\x00\x00\x00\x01"
                or payload[:3] == b"\x00\x00\x01")

    def feed(self, data: bytes) -> List[Frame]:
        if not data:
            return []
        self._buf.extend(data)
        out: List[Frame] = []
        while True:
            if len(self._buf) < FRAME_HEADER_SIZE:
                break
            idx = self._buf.find(FRAME_MAGIC)
            if idx < 0:
                # 没有找到同步头: 丢弃一个字节(避免越界死循环)
                del self._buf[0]
                continue
            if idx > 0:
                # 头前面是脏数据, 丢掉
                del self._buf[:idx]
            if len(self._buf) < FRAME_HEADER_SIZE:
                break
            # 解析头部字段 (little-endian, 对齐安卓 getTjsxDefineHeadEx:
            #   for(j=7..0){ v<<=8; v|=data[index+j]; } => data[index+0] 为最低字节)
            pts = struct.unpack("<Q", self._buf[8:16])[0]
            ftype = struct.unpack("<I", self._buf[16:20])[0]
            chn = struct.unpack("<I", self._buf[20:24])[0]
            flen = struct.unpack("<I", self._buf[24:28])[0]
            # 合法性校验(与安卓一致): 字段范围 + 长度上限
            if (flen == 0 or flen > 8 * 1024 * 1024
                    or chn >= 20 or ftype >= 10):
                # 非法帧头, 丢弃同步头继续找
                del self._buf[:8]
                continue
            if len(self._buf) < FRAME_HEADER_SIZE + flen:
                break  # 数据还没收全, 等更多
            start = FRAME_HEADER_SIZE
            payload = bytes(self._buf[start:start + flen])
            # 视频帧必须有 H264 起始码(仿安卓: 防止码流中偶现 '########'
            # 造成的误同步); 音频帧无法用起始码校验, 仅做长度校验。
            if ftype in (FRAME_P, FRAME_I, FRAME_B) and \
                    not self._has_h264_start(payload):
                del self._buf[:8]
                continue
            del self._buf[:start + flen]
            if ftype == FRAME_AUDIO and self._strip_audio_header:
                payload = strip_hisi_audio_header(payload)
                if not payload:
                    continue
            is_key = (ftype == FRAME_I)
            out.append(Frame(frame_type=ftype, chn=chn, pts=pts,
                             payload=payload, is_key=is_key))
        return out


# ---------------------------------------------------------------------------
# XML 指令构造
# ---------------------------------------------------------------------------
def _msg(cmd_id: int, body: str) -> str:
    return (f'<message><head><version>{VERSION}</version>'
            f'<id>{cmd_id}</id></head><body>{body}</body></message>')


def build_register() -> str:
    return _msg(CMD_REGISTER, "")


def build_real_play(chn: int, stream: int, action: int) -> str:
    """实时音视频。action: 1 启动 / 0 停止; stream: 0 主码流 / 1 子码流。"""
    return _msg(CMD_REALPLAY,
                f"<chn>{chn}</chn><type>0</type>"
                f"<stream>{stream}</stream><action>{action}</action>")


def build_capture(chn: int, store: int = 1, upload: int = 0,
                  count: int = 1, interval: int = 0) -> str:
    """实时抓拍。store:0 不存储/1 存储; upload:0 不上传/1 上传。"""
    return _msg(CMD_CAPTURE,
                f"<chn>{chn}</chn><size>0</size>"
                f"<store>{store}</store><upload>{upload}</upload>"
                f"<uptype>{upload}</uptype><count>{count}</count>"
                f"<interval>{interval}</interval>")


def build_file_query(chn: int, file_type: int, alarm: int,
                     start: int, end: int) -> str:
    """历史文件查询 (1003)。

    字段含义见 protocol_spec.txt:
      chn            通道号 0~n (0 通常表示所有通道)
      type           查询类型: 0-按时间视频, 1-按时间图片 ...
      alarm          0-所有类型, 1-报警类型
      starttime/endtime  time_t 秒 (建议按 UTC 解释)
      link           连接类型: 0-当前链路 (查询用当前链路即可, 无需 addr/port)

    注意: 协议 1003 请求体**没有「码流类型」维度**, 主/子码流由回放/下载
    具体文件时决定, 因此不在查询条件中发送。
    """
    return _msg(CMD_FILE_QUERY,
                f"<chn>{chn}</chn><type>{file_type}</type>"
                f"<alarm>{alarm}</alarm>"
                f"<starttime>{int(start)}</starttime>"
                f"<endtime>{int(end)}</endtime>"
                f"<link>0</link>")


def build_file_download(file_path: str, store: int = 1,
                        file_type: int = 0) -> str:
    """文件下载(标准/设备打包文件)。返回二进制帧流。"""
    return _msg(CMD_FILE_DOWNLOAD,
                f"<type>{file_type}</type><store>{store}</store>"
                f"<file>{file_path}</file>")


def build_stream_download(file_path: str, store: int = 1) -> str:
    """码流下载(虚拟文件, 按帧方式)。返回二进制帧流。"""
    return _msg(CMD_STREAM_DOWNLOAD,
                f"<type>2</type><store>{store}</store>"
                f"<file>{file_path}</file>")


def build_request_key(chn: int) -> str:
    return _msg(CMD_REQUEST_KEY, f"<chn>{chn}</chn>")


def build_product_status(type_: int = 0) -> str:
    """获取产品信息/状态。type:0 产品信息 / 1 系统状态。"""
    return _msg(CMD_PRODUCT_STATUS, f"<type>{type_}</type>")


def build_device_status() -> str:
    return _msg(CMD_DEVICE_STATUS, "")


def build_device_control(ctrl_type: int, datetime: str = "",
                         diskname: str = "") -> str:
    """设备控制。ctrl_type: 0 校时 1 格式化 2 Gsensor校准 3 恢复出厂
    4 重启 5 导出参数 6 导入参数。"""
    body = f"<type>{ctrl_type}</type>"
    if datetime:
        body += f"<datetime>{datetime}</datetime>"
    if diskname:
        body += f"<diskname>{diskname}</diskname>"
    return _msg(CMD_DEVICE_CONTROL, body)


def build_heartbeat() -> str:
    return _msg(CMD_HEARTBEAT, "")


# ---------------------------------------------------------------------------
# XML 应答解析 (轻量, 不依赖外部库)
# ---------------------------------------------------------------------------
def _strip_namespaces(xml: str) -> str:
    # 防御性: 去除可能存在的命名空间
    import re
    return re.sub(r'\sxmlns="[^"]+"', "", xml)


def _iter_tag(xml: str, tag: str):
    """yield 每个 <tag>...</tag> 之间的文本 (不含子标签)。"""
    import re
    for m in re.finditer(rf"<{tag}>(.*?)</{tag}>", xml, re.DOTALL):
        yield m.group(1).strip()


def _tag_text(xml: str, tag: str) -> Optional[str]:
    m = __import__("re").search(rf"<{tag}>(.*?)</{tag}>", xml, __import__("re").DOTALL)
    return m.group(1).strip() if m else None


def _tag_int(xml: str, tag: str, default: int = 0) -> int:
    t = _tag_text(xml, tag)
    try:
        return int(t) if t is not None else default
    except (ValueError, TypeError):
        return default


def parse_register(xml: str) -> Tuple[int, Optional[str]]:
    xml = _strip_namespaces(xml)
    result = _tag_int(xml, "result", 0)
    devid = _tag_text(xml, "devid")
    return result, devid


def parse_capture_path(xml: str) -> Optional[str]:
    xml = _strip_namespaces(xml)
    # 抓拍结果可能以 <filepath> 或 <file> 返回
    p = _tag_text(xml, "filepath") or _tag_text(xml, "file")
    return p


def parse_file_list(xml: str) -> List[Dict]:
    """解析 8003 文件查询应答, 返回文件信息列表。"""
    import re
    xml = _strip_namespaces(xml)
    files: List[Dict] = []
    # 找出所有 <file>...</file> 块
    for block in re.finditer(r"<file>(.*?)</file>", xml, re.DOTALL):
        inner = block.group(1)
        files.append({
            "name": _tag_text(inner, "name") or "",
            "size": _tag_int(inner, "size"),
            "time": _tag_int(inner, "time"),
            "date": _tag_int(inner, "date"),
            "chn": _tag_int(inner, "chn"),
            "alarmtype": _tag_int(inner, "alarmtype"),
            "filetype": _tag_int(inner, "filetype"),
        })
    return files


def parse_product_status(xml: str) -> Dict:
    """解析 8015 产品信息/状态应答。"""
    import re
    xml = _strip_namespaces(xml)
    info: Dict = {"type": _tag_int(xml, "type")}
    block = None
    m = re.search(r"<sysstatus>(.*?)</sysstatus>", xml, re.DOTALL)
    if m:
        block = m.group(1)
        info["section"] = "sysstatus"
    else:
        m = re.search(r"<productinfo>(.*?)</productinfo>", xml, re.DOTALL)
        if m:
            block = m.group(1)
            info["section"] = "productinfo"
    if block:
        for tag in ("hwversion", "swversion", "mcuversion", "devid",
                    "voltage", "temperature", "acc", "lock", "iostatus",
                    "gsensor", "gps", "center1", "center2", "G4", "WIFI",
                    "record", "DevType", "VChnCount", "AChnCount",
                    "InCount", "OutCount", "SerialCount", "DiskCount",
                    "AuthRst", "DiskArry", "Mac"):
            t = _tag_text(block, tag)
            info[tag] = int(t) if (t is not None and tag not in
                                   ("hwversion", "swversion", "mcuversion",
                                    "devid", "iostatus", "gsensor", "gps",
                                    "center1", "center2", "G4", "WIFI",
                                    "AuthRst", "DiskArry", "Mac", "DevType")
                                   and t.lstrip("-").isdigit()) else t
    return info


def parse_device_status(xml: str) -> Dict:
    xml = _strip_namespaces(xml)
    return {
        "record": _tag_int(xml, "record"),
        "diskstatus": _tag_int(xml, "diskstatus"),
    }


def parse_control_result(xml: str) -> int:
    return _tag_int(_strip_namespaces(xml), "result", -1)


def parse_download_progress(xml: str) -> Optional[int]:
    """下载进度 8004/8006: <result>0~100</result>。"""
    return _tag_int(_strip_namespaces(xml), "result", -1)


def looks_like_frame_stream(head: bytes) -> bool:
    """判断下载响应是自定义帧流还是标准 mp4 文件。"""
    return head[:8] == FRAME_MAGIC


def looks_like_mp4(head: bytes) -> bool:
    """标准 mp4 文件以 ftyp box 开头。"""
    return head[:4] == b"ftyp" or (len(head) >= 12 and head[4:8] == b"ftyp")
