"""局域网设备发现。

协议本身没有 UDP 广播发现指令, 安卓端是通过连接设备自带的 WiFi 热点 +
读取 ARP 缓存来定位设备。在 PC 处于同一局域网时, 采用:
  1) 读取本机 ARP 缓存, 找出在线主机;
  2) 对所在 /24 网段做 TCP 端口扫描 (默认 5677);
  3) 命中端口的, 发一条注册指令(1000)确认是否为本设备。
另外始终支持手动输入 IP。
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import threading
from typing import Callable, Dict, List, Optional

from . import protocol as P
from .platform_util import hidden_subprocess_kwargs

DEFAULT_PORT = P.DEFAULT_PORT


def get_local_ip() -> str:
    """通过 UDP "连接" 获取本机局域网 IP (不真正发包)。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def get_subnet_hosts(local_ip: str, prefix: int = 24) -> List[str]:
    """返回 /24 网段内所有主机地址 (排除自身与网络/广播地址)。"""
    parts = local_ip.split(".")
    if len(parts) != 4:
        return []
    base = ".".join(parts[:3])
    hosts = []
    for i in range(1, 255):
        ip = f"{base}.{i}"
        if ip == local_ip:
            continue
        hosts.append(ip)
    return hosts


def read_arp_table() -> Dict[str, str]:
    """读取系统 ARP 缓存, 返回 {ip: mac}。

    以字节方式读取并安全解码, 避免某些环境下 arp 输出含非 UTF-8 字节导致
    内部解码线程崩溃 / 返回 None 的问题。
    """
    result: Dict[str, str] = {}
    raw: Optional[bytes] = None
    try:
        raw = subprocess.check_output(["arp", "-a"],
                                      stderr=subprocess.DEVNULL,
                                      timeout=10,
                                      **hidden_subprocess_kwargs())
    except Exception:
        return result
    if not raw:
        return result
    out = raw.decode("utf-8", errors="replace")
    # Windows 示例: 192.168.1.1     aa-bb-cc-dd-ee-ff     动态
    for line in out.splitlines():
        m = re.search(r"(\d+\.\d+\.\d+\.\d+)\s+"
                      r"([0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}"
                      r"[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2}[-:][0-9a-fA-F]{2})",
                      line)
        if m:
            ip, mac = m.group(1), m.group(2)
            if mac.replace("-", "") != "000000000000":
                result[ip] = mac.upper().replace("-", ":")
    return result


def _tcp_open(ip: str, port: int, timeout: float) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect((ip, port))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def _confirm_device(ip: str, port: int, timeout: float) -> Optional[str]:
    """TCP 连通后, 发注册指令确认是否为本设备; 返回 devid 或 None。"""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((ip, port))
        sock.settimeout(timeout)
        sock.sendall(P.build_register().encode("utf-8"))
        try:
            data = sock.recv(4096)
        except socket.timeout:
            data = b""
        sock.close()
        if data:
            text = data.decode("utf-8", errors="replace")
            if "<id>8000</id>" in text or "<result>" in text:
                res, devid = P.parse_register(text)
                return devid or "unknown"
    except OSError:
        return None
    return None


def discover(port: int = DEFAULT_PORT,
             on_found: Optional[Callable[[str, Optional[str]], None]] = None,
             timeout: float = 0.25,
             scan_arp_only: bool = False) -> List[Dict[str, str]]:
    """扫描局域网, 返回设备列表 [{'ip','mac','devid'}]。

    on_found 每发现一个设备即回调 (用于 UI 实时刷新)。
    scan_arp_only=True 时只扫描 ARP 缓存中的主机 (更快)。
    """
    found: List[Dict[str, str]] = []
    seen = set()
    lock = threading.Lock()

    arp = read_arp_table()
    local_ip = get_local_ip()

    candidates: List[str] = []
    if scan_arp_only:
        candidates = [ip for ip in arp if ip != local_ip]
    else:
        candidates = get_subnet_hosts(local_ip)
        # ARP 中但不在 /24 的也补上
        for ip in arp:
            if ip not in candidates and ip != local_ip:
                candidates.append(ip)

    def worker(ip: str):
        if not _tcp_open(ip, port, timeout):
            return
        devid = _confirm_device(ip, port, timeout)
        with lock:
            if ip in seen:
                return
            seen.add(ip)
            rec = {"ip": ip, "mac": arp.get(ip), "devid": devid}
            found.append(rec)
        if on_found:
            on_found(ip, devid)

    threads = []
    # 限制并发, 避免打爆系统
    sem = threading.Semaphore(120)

    def run(ip):
        sem.acquire()
        try:
            worker(ip)
        finally:
            sem.release()

    for ip in candidates:
        t = threading.Thread(target=run, args=(ip,), daemon=True)
        t.start()
        threads.append(t)
    for t in threads:
        t.join(timeout=max(timeout * 255, 5))

    return found


def add_manual(ip: str, port: int = DEFAULT_PORT,
               timeout: float = 1.0) -> Optional[Dict[str, str]]:
    """手动添加并确认一个设备。"""
    if not _tcp_open(ip, port, timeout):
        return None
    devid = _confirm_device(ip, port, timeout)
    arp = read_arp_table()
    return {"ip": ip, "mac": arp.get(ip), "devid": devid}
