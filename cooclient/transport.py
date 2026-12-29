"""TCP 传输层。

- 控制指令: 短连接 (打开 -> 发送 XML -> 读取 XML 应答 -> 关闭)。
- 媒体流: 长连接 (打开 -> 发送指令 -> 持续读字节)。
"""

from __future__ import annotations

import socket
import time
from typing import Optional

from . import protocol as P


class TCPClient:
    def __init__(self, host: str, port: int,
                 connect_timeout: float = 3.0,
                 read_timeout: float = 8.0) -> None:
        self.host = host
        self.port = port
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout

    # ---- 控制指令 (短连接) -------------------------------------------------
    def send_command(self, xml: str) -> Optional[str]:
        """发送一条 XML 控制指令并读取 XML 应答文本。"""
        sock = self._connect()
        try:
            sock.sendall(xml.encode("utf-8"))
            return self._recv_xml(sock)
        finally:
            sock.close()

    def send_command_bytes(self, xml: str) -> bytes:
        """发送指令并返回原始应答字节 (用于无法解析为 XML 的应答)。"""
        sock = self._connect()
        try:
            sock.sendall(xml.encode("utf-8"))
            return self._recv_all(sock)
        finally:
            sock.close()

    # ---- 媒体流 (长连接) ---------------------------------------------------
    def open_stream(self, xml: str) -> socket.socket:
        """发送指令并保持连接, 返回 socket 供调用方持续读取帧流。"""
        sock = self._connect()
        try:
            sock.sendall(xml.encode("utf-8"))
            return sock
        except OSError:
            sock.close()
            raise

    # ---- 底层 -------------------------------------------------------------
    def _connect(self) -> socket.socket:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(self.connect_timeout)
        try:
            sock.connect((self.host, self.port))
        except OSError:
            sock.close()
            raise
        sock.settimeout(self.read_timeout)
        return sock

    @staticmethod
    def _recv_xml(sock: socket.socket,
                  terminator: bytes = b"</message>",
                  max_bytes: int = 8 * 1024 * 1024) -> Optional[str]:
        buf = bytearray()
        while terminator not in buf:
            chunk = sock.recv(65536)
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > max_bytes:
                break
        if not buf:
            return None
        # 截到 </message> 结束
        end = buf.find(terminator)
        if end < 0:
            text = bytes(buf)
        else:
            text = bytes(buf[:end + len(terminator)])
        return text.decode("utf-8", errors="replace")

    @staticmethod
    def _recv_all(sock: socket.socket, chunk_size: int = 65536,
                  max_bytes: int = 64 * 1024 * 1024) -> bytes:
        buf = bytearray()
        while True:
            try:
                chunk = sock.recv(chunk_size)
            except socket.timeout:
                break
            if not chunk:
                break
            buf.extend(chunk)
            if len(buf) > max_bytes:
                break
        return bytes(buf)
