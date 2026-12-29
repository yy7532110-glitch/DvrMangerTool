"""设备模型与信息获取。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from . import protocol as P
from .transport import TCPClient


@dataclass
class Device:
    ip: str
    port: int = P.DEFAULT_PORT if hasattr(P, "DEFAULT_PORT") else 5677
    mac: Optional[str] = None
    devid: Optional[str] = None
    info: Dict = field(default_factory=dict)      # 8015 产品/状态
    status: Dict = field(default_factory=dict)    # 1009 录像/磁盘状态
    online: bool = True

    @property
    def label(self) -> str:
        name = self.devid or self.mac or self.ip
        return f"{name} ({self.ip})"

    def client(self, **kw) -> TCPClient:
        return TCPClient(self.ip, self.port, **kw)


def fetch_product_status(dev: Device) -> Dict:
    """获取产品信息/状态 (1015)。"""
    cli = dev.client()
    xml = cli.send_command(P.build_product_status(0))
    if xml:
        dev.info = P.parse_product_status(xml)
    return dev.info


def fetch_device_status(dev: Device) -> Dict:
    """获取设备状态 (1009): 录像中/磁盘状态等。"""
    cli = dev.client()
    xml = cli.send_command(P.build_device_status())
    if xml:
        dev.status = P.parse_device_status(xml)
    return dev.status


def fetch_register(dev: Device):
    """注册 (1000) 并返回 (result, devid)。"""
    cli = dev.client()
    xml = cli.send_command(P.build_register())
    if xml:
        res, devid = P.parse_register(xml)
        if devid:
            dev.devid = devid
        return res, devid
    return 0, None


def query_files(dev: Device, chn: int = 0, file_type: int = 0,
                alarm: int = 0, start: int = 0, end: int = 0,
                read_timeout: float = 15.0) -> List[Dict]:
    """查询历史录像/图片文件列表 (1003 -> 8003)。

    chn: 通道号; 0 在某些设备表示「所有通道」, 但部分设备(如本机实测)
         需要遍历通道才能拿到全部。批量遍历见 query_files_all。
    """
    cli = dev.client(read_timeout=read_timeout)
    xml = cli.send_command(
        P.build_file_query(chn, file_type, alarm, start, end))
    if xml:
        return P.parse_file_list(xml)
    return []


def query_files_all(dev: Device, file_type: int = 0, alarm: int = 0,
                    start: int = 0, end: int = 0,
                    max_chn: int = 16,
                    read_timeout: float = 8.0, cancel=None) -> List[Dict]:
    """查询「所有通道」的录像文件并合并去重。

    不同厂商对「所有通道」的约定不同: 有的用 chn=0, 有的用 chn=通道总数
    (实测 192.168.11.220: chn=0~8 均返回 0, 仅 chn=9(=VChnCount) 返回全部)。
    做法: 先试 chn=0, 若为空再遍历 chn=1..max_chn 合并, 确保两类设备都能搜到。
    """
    # 先试 chn=0 (兼容「0=所有通道」的设备, 一次搞定)
    try:
        fs0 = query_files(dev, chn=0, file_type=file_type, alarm=alarm,
                         start=start, end=end, read_timeout=read_timeout)
    except Exception:
        fs0 = []
    if fs0:
        return fs0
    # 否则遍历各通道合并
    merged: List[Dict] = []
    seen = set()
    failures = []
    for c in range(1, max_chn + 1):
        if cancel and cancel():
            break
        try:
            fs = query_files(dev, chn=c, file_type=file_type, alarm=alarm,
                             start=start, end=end, read_timeout=read_timeout)
        except Exception as exc:
            failures.append((c, exc))
            fs = []
        for f in fs:
            key = (f.get("name"), f.get("chn"), f.get("date"))
            if key[0] and key not in seen:
                seen.add(key)
                merged.append(f)
    if cancel and failures and not cancel():
        missing = ", ".join(str(c) for c, _ in failures)
        raise IOError(f"通道 {missing} 查询失败，请重试 · {failures[0][1]}")
    return merged
