"""录像分区读取封装 (对齐 MDVRPlayer / DiskRead.dll 能力)。

DiskRead.dll 是 32 位动态库, 64 位主进程无法直接 ctypes 加载, 因此通过
32 位桥接程序 bridge.exe 与它通信。支持:
  - 分区枚举 (parts)
  - 录像日期索引 (dates, 供日历高亮)
  - 按时间搜索 (search -> DR_Search, 支持通道与报警掩码过滤)
  - 块搜索 / 录像单元扫描 (units / bad_units / recs -> DR_GetUnitList / DR_SearchUnit)
  - 按记录流式读取与按秒定位 (stream ... [seek_sec] -> DR_StartRead / DR_SeekTime)
  - 忽略索引直接按物理块读取帧流 (unit_stream -> DR_StartUnitRead / DR_ReadUnitFrame)
  - 导出标准 MP4 文件 (export_record_mp4 / export_unit_mp4)

兼容保护: 若现场 bridge.exe 尚未重新编译(不支持新增子命令), 自动回退到
units + recs 客户端聚合过滤/顺序流式读取, 保证新旧二进制均可正常工作。
"""

from __future__ import annotations

import datetime
import os
import struct
import subprocess
import sys
import tempfile
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Tuple

from .ffmpeg_locate import find_ffmpeg
from .platform_util import hidden_subprocess_kwargs, is_elevated
from .protocol import CODEC_HEVC, CODEC_UNKNOWN, detect_stream_codec, strip_hisi_audio_header

# bridge.exe 在无法打开裸盘时, DiskRead.dll 会把错误码当磁盘数量, 导致栈越界
_RC_ACCESS_VIOLATION = 3221225477        # 0xC0000005 (无符号)
_RC_ACCESS_VIOLATION_SIGNED = -1073741819  # 同一值的 Windows 有符号形式

# 帧类型 (与 DiskRead.dll FrameInfo_t.frame_type 一致)
FRAME_P = 0          # P 帧
FRAME_I = 1          # I 帧
FRAME_B = 2          # B 帧
FRAME_G726 = 3       # 音频帧 (G726 / G711A / G711U, 具体由 ChnParam_t.audio_type 决定)
FRAME_ALARM = 4      # 报警帧
FRAME_BINARY = 5     # 二进制帧 (GPS/GSensor/系统状态)
FRAME_PCM = 6        # PCM 音频帧

MAGIC_INF = b"INF1"
MAGIC_FRM = b"FRM1"
MAGIC_END = b"END1"

# 分辨率枚举 (access_struct.h) -> (宽, 高)
RESOLUTION_MAP: Dict[int, Tuple[int, int]] = {
    0: (704, 576),    # D1
    1: (704, 288),    # HD1
    2: (352, 288),    # CIF
    3: (640, 480),    # VGA
    4: (1280, 720),   # 720P
    5: (1920, 1080),  # 1080P
    6: (960, 576),    # WD1
    7: (960, 1080),   # 1080N
    8: (320, 240),    # QVGA
}

RESOLUTION_NAMES: Dict[int, str] = {
    0: "D1 (704x576)",
    1: "HD1 (704x288)",
    2: "CIF (352x288)",
    3: "VGA (640x480)",
    4: "720P (1280x720)",
    5: "1080P (1920x1080)",
    6: "WD1 (960x576)",
    7: "1080N (960x1080)",
    8: "QVGA (320x240)",
}

# 音频编码类型 (access_struct.h ChnParam_t.audio_type)
AUDIO_TYPE_MAP: Dict[int, str] = {
    0: "G726",
    1: "PCM",
    2: "G711A",
    3: "G711U",
}

# 录像片段完整性类型 (access_struct.h RecordItem_t.record_type)
RECORD_TYPE_MAP: Dict[int, str] = {
    0: "完整片段",
    1: "不完整(模糊)",
    2: "不完整(精确)",
}

# MDVRPlayer 报警类型位定义 (参考 MDVRPlayer Language/chinese 40001~40011)
ALARM_TYPE_BITS: List[Tuple[int, str]] = [
    (1 << 0, "IO报警"),
    (1 << 1, "加速度报警"),
    (1 << 2, "侧翻报警"),
    (1 << 3, "碰撞报警"),
    (1 << 4, "超速报警"),
    (1 << 5, "温度报警"),
    (1 << 6, "视频丢失"),
    (1 << 7, "磁盘报警"),
    (1 << 8, "GPS异常"),
    (1 << 9, "移动侦测"),
    (1 << 10, "遮挡报警"),
]


def rec_block_id(record_id: int) -> int:
    """从 record_id 解出物理块号 (对应 access_struct.h RECBLK 宏)。"""
    return (int(record_id) & 0xFFFF0000) >> 16


def rec_chn_id(record_id: int) -> int:
    """从 record_id 解出编码通道号 (对应 access_struct.h RECCHN 宏)。"""
    return (int(record_id) >> 9) & 0x7F


def rec_seg_id(record_id: int) -> int:
    """从 record_id 解出块内段序号 (对应 access_struct.h RECSEG 宏)。"""
    return int(record_id) & 0x000001FF


def format_alarm_type(alarm_mask: int) -> str:
    """将报警位掩码格式化为可读文本。"""
    if not alarm_mask:
        return "常规"
    names = [label for bit, label in ALARM_TYPE_BITS if alarm_mask & bit]
    if names:
        return "/".join(names)
    return f"报警(0x{alarm_mask:X})"


class Partition(NamedTuple):
    num: int       # PhysicalDrive 编号
    offset: int    # 分区字节偏移
    length: int    # 分区字节长度


class Unit(NamedTuple):
    unit_id: int
    unit_time: int       # 起始时间 (Unix time)
    is_bad: bool = False # 是否为损坏块 (DR_GetBadUnitList)


class Record(NamedTuple):
    record_id: int
    chn: int
    start_time: int
    end_time: int
    record_size: int
    record_type: int
    alarm_type: int

    @property
    def block_id(self) -> int:
        return rec_block_id(self.record_id)

    @property
    def seg_id(self) -> int:
        return rec_seg_id(self.record_id)

    @property
    def duration(self) -> int:
        return max(0, int(self.end_time) - int(self.start_time))

    @property
    def size_bytes_est(self) -> int:
        # access_struct.h: record_size 在 record_type==0 时为字节大小, record_type==2 时为块内偏移
        return self.record_size if self.record_type == 0 else 0


class AlarmEvent(NamedTuple):
    alarm_id: int
    alarm_time: int
    alarm_type: int


class Frame(NamedTuple):
    pts: int
    type: int
    chn: int
    data: bytes


class AlarmFrame(NamedTuple):
    mask: int
    special: bool
    started: bool
    extra: bytes


class GpsFix(NamedTuple):
    latitude: float
    longitude: float
    speed: float
    heading: float
    altitude: int
    satellites: int


class Peripheral(NamedTuple):
    voltage: float  # V
    io: int
    analogue: int
    temperature: float


class GSensor(NamedTuple):
    x: int
    y: int
    z: int
    unit: int


def parse_metadata(frame: Frame) -> Optional[AlarmFrame | GpsFix | Peripheral | GSensor]:
    data = frame.data
    if frame.type == FRAME_ALARM and len(data) >= 16:
        mask, special, started, size = struct.unpack_from('<QBB2xI', data)
        if special <= 1 and started <= 1 and size <= len(data) - 16:
            return AlarmFrame(mask, bool(special), bool(started), data[16:16 + size])
    if frame.type != FRAME_BINARY or len(data) < 8:
        return None
    kind, size = struct.unpack_from('<II', data)
    # BinHead_t and 4-byte packed payloads in native/comm_bin_struct.h.
    if kind == 1 and size == 36 and len(data) >= 44:
        valid, x, y, z, unit = struct.unpack_from('<5h', data, 8)
        return GSensor(x, y, z, unit) if valid == 1 else None
    if kind == 2 and size == 44 and len(data) >= 52:
        voltage, io, analogue, board = struct.unpack_from('<8xIII16xi', data, 8)
        return Peripheral(voltage / 100, io, analogue, board / 100)
    if kind != 0 or not 44 <= size <= len(data) - 8:
        return None
    status, speed, heading, north, east, altitude, satellites, lat, lon = struct.unpack_from(
        '<cxH12xHccHB5xdd', data, 8)
    if status != b'A':
        return None
    # M22 stores NMEA degrees/minutes in the doubles. Match the separate
    # degree/minute bytes so fixes near the equator are also identified.
    lat_deg, lat_min, lon_deg, lon_min = struct.unpack_from('4B', data, 12)
    if (north in (b'N', b'S') and east in (b'E', b'W')
            and 0 <= abs(lat) - (100 * lat_deg + lat_min) < 1
            and 0 <= abs(lon) - (100 * lon_deg + lon_min) < 1):
        if lat_min >= 60 or lon_min >= 60:
            return None
        lat = lat_deg + (abs(lat) - 100 * lat_deg) / 60
        lon = lon_deg + (abs(lon) - 100 * lon_deg) / 60
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    if north == b'S':
        lat = -abs(lat)
    if east == b'W':
        lon = -abs(lon)
    return GpsFix(lat, lon, speed / 100, heading / 100, altitude, satellites)


class BridgeError(RuntimeError):
    """桥接程序返回错误。"""


class RawDiskPermissionError(BridgeError):
    """读取物理磁盘需要管理员权限 (非提权时 DiskRead.dll 会栈越界崩溃)。

    单独一个异常类型, 以便 UI 区分"权限不足可提示提权"与"其他真实错误"。
    """


# ---------------------------------------------------------------------------
# bridge.exe 定位与调用
# ---------------------------------------------------------------------------
def find_bridge() -> Optional[str]:
    env = os.environ.get("DISK_BRIDGE_PATH")
    if env and os.path.isfile(env):
        return env
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        for p in ("bridge", "bridge.exe", os.path.join("native", "bridge.exe")):
            c = os.path.join(base, p)
            if os.path.isfile(c):
                return c
            if os.path.isdir(c) and os.path.isfile(os.path.join(c, "bridge.exe")):
                return os.path.join(c, "bridge.exe")
    here = os.path.dirname(os.path.abspath(__file__))
    cand = os.path.join(os.path.dirname(here), "native", "bridge.exe")
    if os.path.isfile(cand):
        return cand
    return None


def _run(args: List[str], timeout: float = 60.0) -> Tuple[int, str]:
    """运行 bridge.exe 子命令, 返回 (returncode, stdout)。

    失败时统一抛出 BridgeError: 优先取 bridge 打印的 ERR 行, 其次按退出码翻译,
    以便上层区分「命令不支持」(可回退) 与「崩溃 / 权限不足」(需提示用户)。
    """
    exe = find_bridge()
    if not exe:
        raise BridgeError("未找到 bridge.exe (录像分区读取组件)")
    try:
        proc = subprocess.run(
            [exe] + args,
            cwd=os.path.dirname(exe),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            **hidden_subprocess_kwargs())
        text = proc.stdout.decode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise BridgeError("bridge.exe 执行超时")
    except OSError as e:
        raise BridgeError(f"无法启动 bridge.exe: {e}")

    if proc.returncode != 0:
        for line in text.splitlines():
            line = line.strip()
            if line.startswith("ERR"):
                raise BridgeError(line)
        if proc.returncode in (_RC_ACCESS_VIOLATION, _RC_ACCESS_VIOLATION_SIGNED):
            if not is_elevated():
                raise RawDiskPermissionError(
                    "读取 SD 卡/硬盘的录像分区需要管理员权限。"
                    "当前以普通用户权限运行, 无法直接读取物理磁盘。")
            raise BridgeError(
                "读取物理磁盘时崩溃 (0xC0000005): 请关闭占用该磁盘的其它程序"
                "(资源管理器窗口、同步盘、杀毒扫描等) 后重试")
        raise BridgeError(f"bridge.exe 异常退出, 返回码 {proc.returncode}")
    return proc.returncode, text


def _parse_lines(text: str) -> List[List[str]]:
    out: List[List[str]] = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("ERR"):
            raise BridgeError(line)
        if line:
            out.append(line.split())
    return out


def _is_unknown_cmd_error(err: Exception) -> bool:
    msg = str(err).lower()
    return "unknown command" in msg or "err usage" in msg


def _decode_raw_date(val: int) -> Optional[datetime.date]:
    """兼容 DiskRead.dll 不同固件返回的日期编码格式。

    常见格式:
      1) YYYYMMDD 十进制整数, 如 20261209
      2) Unix 时间戳 (秒), 如 1733702400
      3) 位域 (year<<16 | month<<8 | day)
    """
    if val <= 0:
        return None
    # 1) YYYYMMDD
    if 19900101 <= val <= 20991231:
        y, rem = divmod(val, 10000)
        m, d = divmod(rem, 100)
        try:
            return datetime.date(y, m, d)
        except ValueError:
            pass
    # 3) 位域: 高 16 位为年 (1990..2099), 次 8 位月, 低 8 位日
    y_hi = (val >> 16) & 0xFFFF
    m_hi = (val >> 8) & 0xFF
    d_hi = val & 0xFF
    if 1990 <= y_hi <= 2099 and 1 <= m_hi <= 12 and 1 <= d_hi <= 31:
        try:
            return datetime.date(y_hi, m_hi, d_hi)
        except ValueError:
            pass
    # 2) Unix 时间戳 (设备墙钟直接作 UTC time_t)
    if val >= 631152000:  # 1990-01-01
        try:
            dt = datetime.datetime.fromtimestamp(val, tz=datetime.timezone.utc)
            return dt.date()
        except (ValueError, OSError, OverflowError):
            pass
    return None


# ---------------------------------------------------------------------------
# 查询接口: 分区 / 日期 / 块(单元) / 按时间搜索
# ---------------------------------------------------------------------------
def list_partitions() -> List[Partition]:
    _, text = _run(["parts"])
    parts: List[Partition] = []
    for f in _parse_lines(text):
        if f[0] == "PART" and len(f) >= 4:
            parts.append(Partition(int(f[1]), int(f[2]), int(f[3])))
    return parts


def list_units(part_idx: int, include_bad: bool = False) -> List[Unit]:
    """列出分区中的所有存储块/录像单元; include_bad=True 时合并损坏块。"""
    _, text = _run(["units", str(part_idx)])
    units: List[Unit] = []
    seen = set()
    for f in _parse_lines(text):
        if f[0] == "UNIT" and len(f) >= 3:
            uid = int(f[1])
            units.append(Unit(uid, int(f[2]), False))
            seen.add(uid)
    if include_bad:
        for bu in list_bad_units(part_idx):
            if bu.unit_id in seen:
                units = [
                    Unit(u.unit_id, u.unit_time, True)
                    if u.unit_id == bu.unit_id else u
                    for u in units
                ]
            else:
                units.append(bu)
                seen.add(bu.unit_id)
    return units


def list_bad_units(part_idx: int) -> List[Unit]:
    """列出分区中的损坏存储块 (DR_GetBadUnitList)。旧版 bridge 回退为空列表。"""
    bad: List[Unit] = []
    try:
        _, text = _run(["bad_units", str(part_idx)])
        for f in _parse_lines(text):
            if f[0] in ("BADUNIT", "UNIT") and len(f) >= 3:
                bad.append(Unit(int(f[1]), int(f[2]), True))
    except BridgeError as e:
        if _is_unknown_cmd_error(e):
            return []
        raise
    return bad


def list_dates(part_idx: int) -> List[datetime.date]:
    """获取分区中存在录像的日期列表 (供按时间搜索日历高亮)。"""
    dates = set()
    try:
        _, text = _run(["dates", str(part_idx)])
        for f in _parse_lines(text):
            if f[0] == "DATE" and len(f) >= 2:
                d = _decode_raw_date(int(f[1]))
                if d:
                    dates.add(d)
    except BridgeError as e:
        if not _is_unknown_cmd_error(e):
            raise
    # 若 DR_GetDateInfo 未返回或旧 bridge 不支持, 从单元时间戳兜底提取日期
    if not dates:
        try:
            for u in list_units(part_idx):
                d = _decode_raw_date(u.unit_time)
                if d:
                    dates.add(d)
        except Exception:
            pass
    return sorted(dates)


def list_unit_detail(part_idx: int,
                     unit_id: int) -> Tuple[List[Record], List[AlarmEvent]]:
    """查询单个物理块内的所有录像记录与报警事件 (DR_SearchUnit)。"""
    _, text = _run(["recs", str(part_idx), str(unit_id)])
    recs: List[Record] = []
    evts: List[AlarmEvent] = []
    for f in _parse_lines(text):
        if f[0] == "REC" and len(f) >= 8:
            recs.append(Record(
                int(f[1]), int(f[2]), int(f[3]), int(f[4]),
                int(f[5]), int(f[6]), int(f[7])))
        elif f[0] == "EVT" and len(f) >= 4:
            evts.append(AlarmEvent(int(f[1]), int(f[2]), int(f[3])))
    return recs, evts


def list_records(part_idx: int, unit_id: int) -> List[Record]:
    """查询单个录像单元内的录像记录列表 (保持向后兼容)。"""
    recs, _ = list_unit_detail(part_idx, unit_id)
    return recs


def search_records(part_idx: int,
                   start_time: int,
                   end_time: int,
                   chn: int = -1,
                   alarm_type: int = 0,
                   record_mode: str = "all") -> List[Record]:
    """按时间范围、通道和报警类型检索录像片段 (对应 MDVRPlayer『按时间搜索』)。

    Args:
        part_idx: 分区索引
        start_time: 起始时间戳 (设备墙钟 time_t 秒)
        end_time: 结束时间戳 (设备墙钟 time_t 秒)
        chn: 通道号 (0-based, 如 0 表示 CH01); -1 表示全部通道 (0xffffffff)
        alarm_type: 报警位掩码 (0 表示不限报警位)
        record_mode: 'all' 全部 | 'normal' 仅常规录像 | 'alarm' 仅报警录像
    """
    recs: List[Record] = []
    used_fallback = False
    try:
        _, text = _run([
            "search",
            str(part_idx),
            str(max(0, int(start_time))),
            str(max(0, int(end_time))),
            str(int(chn)),
            str(int(alarm_type)),
        ], timeout=90.0)
        for f in _parse_lines(text):
            if f[0] == "REC" and len(f) >= 8:
                recs.append(Record(
                    int(f[1]), int(f[2]), int(f[3]), int(f[4]),
                    int(f[5]), int(f[6]), int(f[7])))
    except BridgeError as e:
        if not _is_unknown_cmd_error(e):
            raise
        used_fallback = True

    if used_fallback:
        # 旧版 bridge.exe 未包含 search 子命令时, 遍历录像块做客户端时间索引过滤
        units = list_units(part_idx)
        seen_keys = set()
        for u in units:
            # 块起始时间显著晚于查询结束时间的可跳过 (留 2 小时余量防时钟跳变)
            if end_time > 0 and u.unit_time > end_time + 7200:
                continue
            try:
                urecs = list_records(part_idx, u.unit_id)
            except BridgeError:
                continue
            for r in urecs:
                key = (r.record_id, r.chn, r.start_time, r.end_time)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                recs.append(r)

    # 统一在客户端做精确二次筛选与排序 (防止部分固件 DR_Search 忽略掩码或边界)
    filtered: List[Record] = []
    for r in recs:
        if start_time > 0 and r.end_time < start_time:
            continue
        if end_time > 0 and r.start_time > end_time:
            continue
        if chn >= 0 and r.chn != chn:
            continue
        if record_mode == "normal" and r.alarm_type != 0:
            continue
        if record_mode == "alarm" and r.alarm_type == 0:
            continue
        if alarm_type != 0 and (r.alarm_type & alarm_type) == 0:
            continue
        filtered.append(r)

    filtered.sort(key=lambda x: (x.start_time, x.chn, x.record_id))
    return filtered


# ---------------------------------------------------------------------------
# 帧流读取 (按记录 / 按物理块)
# ---------------------------------------------------------------------------
def _iter_bridge_binary_stream(args: List[str]) -> Iterator[Tuple[str, object]]:
    """内部通用二进制帧流读取器 (解析 INF1 / FRM1 / END1 及 ERR 文本报错)。"""
    exe = find_bridge()
    if not exe:
        raise BridgeError("未找到 bridge.exe (录像分区读取组件)")

    proc = subprocess.Popen(
        [exe] + args,
        cwd=os.path.dirname(exe),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        **hidden_subprocess_kwargs())
    try:
        assert proc.stdout is not None
        magic = proc.stdout.read(4)
        if not magic:
            # 没有任何输出: 检查是否因无权限访问裸盘而崩溃 (0xC0000005)
            rc = proc.poll()
            if rc is None:
                try:
                    rc = proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    rc = None
            if rc in (_RC_ACCESS_VIOLATION, _RC_ACCESS_VIOLATION_SIGNED):
                if not is_elevated():
                    raise RawDiskPermissionError(
                        "读取 SD 卡/硬盘的录像分区需要管理员权限。"
                        "当前以普通用户权限运行, 无法直接读取物理磁盘。")
                raise BridgeError(
                    f"读取物理磁盘时崩溃 (0xC0000005): 请关闭占用该磁盘的其它程序后重试")
            return
        if magic.startswith(b"ERR"):
            rest = proc.stdout.readline().decode("utf-8", errors="replace").strip()
            msg = (magic.decode("utf-8", errors="replace") + rest).strip()
            raise BridgeError(msg)
        if magic == MAGIC_INF:
            hdr = proc.stdout.read(8)
            if len(hdr) == 8:
                info = {
                    "video_type": hdr[0],
                    "resolution": hdr[1],
                    "frame_rate": hdr[2],
                    "audio_type": hdr[3],
                    "bit_rate": struct.unpack("<I", hdr[4:8])[0],
                }
                yield ("info", info)
        while True:
            magic = proc.stdout.read(4)
            if not magic or magic == MAGIC_END:
                break
            if magic == MAGIC_FRM:
                hdr = proc.stdout.read(20)
                if len(hdr) < 20:
                    break
                pts, ty, ch, ln = struct.unpack("<qIII", hdr)
                if ln > 16 * 1024 * 1024:
                    break
                data = proc.stdout.read(ln)
                if len(data) < ln:
                    break
                yield ("frame", Frame(pts, ty, ch, data))
            else:
                break
    finally:
        try:
            proc.terminate()
        except Exception:
            pass
        try:
            proc.wait(timeout=3)
        except Exception:
            pass


def iter_stream(part_idx: int,
                rec: Record,
                seek_sec: int = 0) -> Iterator[Tuple[str, object]]:
    """按记录流式读取一段录像, 可选 seek_sec (相对片段起点的秒偏移)。"""
    args = [
        "stream",
        str(part_idx),
        str(rec.record_id),
        str(rec.chn),
        str(rec.start_time),
        str(rec.end_time),
        str(rec.record_size),
        str(rec.record_type),
    ]
    if seek_sec > 0:
        args.append(str(int(seek_sec)))
    yield from _iter_bridge_binary_stream(args)


def iter_unit_stream(part_idx: int,
                     unit_id: int,
                     chn_filter: int = -1) -> Iterator[Tuple[str, object]]:
    """块搜索直读模式: 绕过文件级索引直接扫描物理块帧流 (DR_StartUnitRead)。

    若现场 bridge.exe 为旧编译版本, 自动回退为按块内记录顺序拼接流。
    """
    args = ["unit_stream", str(part_idx), str(unit_id)]
    if chn_filter >= 0:
        args.append(str(int(chn_filter)))
    try:
        for item in _iter_bridge_binary_stream(args):
            yield item
        return
    except BridgeError as e:
        if not _is_unknown_cmd_error(e):
            raise

    # 回退: 依次读取该块下各段记录
    recs = list_records(part_idx, unit_id)
    if chn_filter >= 0:
        recs = [r for r in recs if r.chn == chn_filter]
    recs.sort(key=lambda r: (r.start_time, r.record_id))
    emitted_info = False
    for r in recs:
        for kind, obj in iter_stream(part_idx, r):
            if kind == "info":
                if not emitted_info:
                    emitted_info = True
                    yield (kind, obj)
            else:
                yield (kind, obj)


def video_type_to_codec(video_type: int) -> str:
    """video_type: 0=DVR-H264,1=DVR-H265,2=IPC-H264,3=IPC-H265 -> 'h264'/'hevc'。"""
    return "hevc" if (video_type % 2) == 1 else "h264"


def disk_audio(frame: Frame, audio_type: Optional[int]) -> Tuple[str, bytes]:
    """Return the FFmpeg sample format and unframed bytes for disk playback/export."""
    data = frame.data
    if frame.type == FRAME_PCM:
        return "s16le", data
    if frame.type != FRAME_G726:
        return "", b""
    # T8408 reports PCM (1) for type-3 packets with 320 G.711 samples per 40 ms.
    # Require a matching HiSilicon length before overriding the SDK's PCM flag.
    if (audio_type in (0, 1) and len(data) == 324
            and data.startswith(b"\x00\x01\xa0\x00")):
        return "alaw", data[4:]
    if audio_type == 1:
        return "s16le", data
    if audio_type in (None, 2, 3):
        return ("mulaw" if audio_type == 3 else "alaw"), strip_hisi_audio_header(data)
    return "", b""


# ---------------------------------------------------------------------------
# MP4 转换导出 (对应 MDVRPlayer『MP4转换工具』)
# ---------------------------------------------------------------------------
def _mux_stream_to_mp4(
    stream_iter: Iterator[Tuple[str, object]],
    dest_mp4: str,
    ffmpeg_path: Optional[str] = None,
    on_progress: Optional[Callable[[int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> bool:
    """消费帧流迭代器并通过 FFmpeg 封装为标准 MP4 文件。"""
    ffmpeg = ffmpeg_path or find_ffmpeg()
    if not ffmpeg or not os.path.isfile(ffmpeg):
        raise BridgeError("未找到 ffmpeg, 无法转换导出 MP4")

    v_fd, v_path = tempfile.mkstemp(suffix=".bin")
    a_fd, a_path = tempfile.mkstemp(suffix=".aud")
    v_file = os.fdopen(v_fd, "wb")
    a_file = os.fdopen(a_fd, "wb")

    v_codec = CODEC_UNKNOWN
    fps = 25
    audio_type: Optional[int] = None
    a_fmt = None
    v_frames = 0
    network = False
    first_video = last_video = None
    bytes_written = 0

    completed = False
    try:
        for kind, obj in stream_iter:
            if cancel_check and cancel_check():
                return False
            if kind == "info":
                info = obj  # type: ignore[assignment]
                network = info.get("network", False)
                vt = info.get("video_type", 0)
                if info.get("frame_rate"):
                    fps = max(1, min(int(info["frame_rate"]), 60))
                audio_type = info.get("audio_type")
                if vt in (1, 3):
                    v_codec = CODEC_HEVC
            elif kind == "frame":
                f: Frame = obj  # type: ignore[assignment]
                if f.type in (FRAME_P, FRAME_I, FRAME_B):
                    if v_codec == CODEC_UNKNOWN:
                        detected = detect_stream_codec(f.data)
                        if detected != CODEC_UNKNOWN:
                            v_codec = detected
                    v_file.write(f.data)
                    if network:
                        if first_video is None:
                            first_video = f.pts
                        last_video = f.pts
                    v_frames += 1
                    bytes_written += len(f.data)
                    if on_progress and (v_frames % 25 == 0):
                        on_progress(bytes_written)
                elif f.type in (FRAME_PCM, FRAME_G726):
                    fmt, payload = disk_audio(f, audio_type)
                    if payload and (not a_fmt or fmt == a_fmt):
                        a_fmt = fmt
                        a_file.write(payload)
        completed = True
    finally:
        try:
            v_file.close()
        except Exception:
            pass
        try:
            a_file.close()
        except Exception:
            pass
        if not completed:
            for path in (v_path, a_path):
                try:
                    os.remove(path)
                except OSError:
                    pass

    try:
        if v_frames == 0 or os.path.getsize(v_path) == 0:
            return False
        if network and v_frames > 1 and last_video > first_video:
            measured = (v_frames - 1) * 1_000_000 / (last_video - first_video)
            if 1 <= measured <= 60:
                fps = round(measured, 5)
        v_fmt = "hevc" if v_codec == CODEC_HEVC else "h264"
        cmd = [ffmpeg, "-y", "-r", str(fps), "-f", v_fmt, "-i", v_path]

        if a_fmt:
            cmd += ["-f", a_fmt, "-ar", "8000", "-ac", "1", "-i", a_path]

        cmd += ["-c:v", "copy"]
        if v_fmt == "hevc":
            cmd += ["-tag:v", "hvc1"]
        if a_fmt:
            # Raw video has no packet timestamps. -shortest may discard the AAC track.
            cmd += ["-c:a", "aac", "-b:a", "32k"]
        else:
            cmd += ["-an"]
        os.makedirs(os.path.dirname(os.path.abspath(dest_mp4)), exist_ok=True)
        cmd += [dest_mp4]
        with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              **hidden_subprocess_kwargs()) as proc:
            while proc.poll() is None:
                if cancel_check and cancel_check():
                    proc.kill()
                    return False
                try:
                    proc.wait(timeout=.1)
                except subprocess.TimeoutExpired:
                    continue
            if proc.returncode:
                return False
    finally:
        for p in (v_path, a_path):
            try:
                os.remove(p)
            except OSError:
                pass

    return os.path.isfile(dest_mp4) and os.path.getsize(dest_mp4) > 0


def export_record_mp4(
    part_idx: int,
    rec: Record,
    dest_mp4: str,
    ffmpeg_path: Optional[str] = None,
    on_progress: Optional[Callable[[int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> bool:
    """将单条分区录像记录导出为本地 MP4。"""
    return _mux_stream_to_mp4(
        iter_stream(part_idx, rec),
        dest_mp4,
        ffmpeg_path=ffmpeg_path,
        on_progress=on_progress,
        cancel_check=cancel_check,
    )


def export_unit_mp4(
    part_idx: int,
    unit_id: int,
    dest_mp4: str,
    chn_filter: int = -1,
    ffmpeg_path: Optional[str] = None,
    on_progress: Optional[Callable[[int], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> bool:
    """将整个物理存储块 (或块内指定通道) 直接导出为本地 MP4。"""
    return _mux_stream_to_mp4(
        iter_unit_stream(part_idx, unit_id, chn_filter=chn_filter),
        dest_mp4,
        ffmpeg_path=ffmpeg_path,
        on_progress=on_progress,
        cancel_check=cancel_check,
    )
