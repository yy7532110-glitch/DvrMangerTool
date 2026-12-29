"""Session-scoped replay cache. One writer per remote recording, independent readers."""
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import socket
import tempfile
import threading
import uuid
import time

from . import diskread, protocol as P
from .transport import TCPClient


@dataclass(frozen=True)
class NetworkSource:
    host: str
    port: int
    path: str
    start: int
    channel: int
    size: int
    duration: int
    device_id: str = ""


class ReplayCache:
    def __init__(self, limit=4 * 1024**3, directory=None):
        self.limit = limit
        self.folder = tempfile.TemporaryDirectory(prefix="dvr-replay-", dir=directory,
                                                  ignore_cleanup_errors=True)
        self.entries = OrderedDict()
        self.lock = threading.RLock()
        self.closed = False

    def acquire(self, source):
        with self.lock:
            if self.closed:
                raise RuntimeError("缓存已关闭")
            entry = self.entries.get(source)
            if entry and entry.done and entry.error and not entry.users:
                self.remove(entry)
                entry = None
            if not entry:
                entry = Entry(self, source)
                self.entries[source] = entry
                entry.users = 1
                entry.worker.start()
            else:
                self.entries.move_to_end(source)
                entry.users += 1
            return entry

    @contextmanager
    def read(self, source):
        entry = self.acquire(source)
        try:
            yield entry
        finally:
            entry.release()
            with self.lock:
                if not entry.users and not entry.done:
                    entry.stop()

    def remove(self, entry):
        try:
            entry.path.unlink(missing_ok=True)
        except PermissionError:
            # Windows can briefly keep a decoder handle alive after stop().
            if not self.closed:
                threading.Timer(.5, self.unlink_later, args=(entry.path,)).start()
        self.entries.pop(entry.source, None)

    @staticmethod
    def unlink_later(path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass  # Session cleanup will retry.

    def reserve(self, entry, size):
        with self.lock:
            total = sum(e.size for e in self.entries.values())
            if total + size > self.limit:
                for old in list(self.entries.values()):
                    if old is not entry and not old.users and old.done:
                        self.remove(old)
                        total -= old.size
                        if total + size <= self.limit:
                            break
                if total + size > self.limit:
                    raise OSError("回放缓存已满，请减少同时播放的录像或清理缓存")
            entry.size += size

    def clear(self):
        with self.lock:
            for entry in list(self.entries.values()):
                if not entry.users:
                    if entry.done:
                        self.remove(entry)
                    else:
                        entry.stop()
            return sum(e.size for e in self.entries.values())

    def close(self):
        with self.lock:
            self.closed = True
            entries = list(self.entries.values())
        for entry in entries:
            entry.stop()
        def cleanup():
            for entry in entries:
                entry.worker.join()
            self.folder.cleanup()
        threading.Thread(target=cleanup, daemon=True).start()


class Entry:
    def __init__(self, cache, source):
        self.cache, self.source = cache, source
        self.path = Path(cache.folder.name) / (uuid.uuid4().hex + ".mp4")
        self.size = self.available = self.users = 0
        self.done = self.cancelled = False
        self.error = self.sock = self.mp4 = None
        self.changed = threading.Condition()
        self.worker = threading.Thread(target=self.download, daemon=True)

    def release(self):
        with self.cache.lock:
            self.users -= 1

    def stop(self):
        self.cancelled = True
        if self.sock:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def download(self):
        s = self.source
        try:
            client = TCPClient(s.host, s.port, connect_timeout=5, read_timeout=20)
            with client.open_stream(P.build_stream_download(s.path)) as sock, self.path.open("wb", buffering=0) as out:
                self.sock = sock
                head = bytearray()
                # Windows shutdown() alone may leave a blocking recv pending.
                sock.settimeout(.5)
                last_data = time.monotonic()
                while not self.cancelled:
                    try:
                        chunk = sock.recv(65536)
                    except socket.timeout:
                        if time.monotonic() - last_data > 20:
                            raise TimeoutError("设备超过 20 秒未返回录像数据")
                        continue
                    last_data = time.monotonic()
                    if not chunk:
                        break
                    self.cache.reserve(self, len(chunk))
                    if out.write(chunk) != len(chunk):
                        raise OSError("缓存写入失败")
                    with self.changed:
                        self.available += len(chunk)
                        if self.mp4 is None:
                            head.extend(chunk[:12])
                            if len(head) >= 12:
                                self.mp4 = P.looks_like_mp4(head)
                        self.changed.notify_all()
                if self.cancelled or self.mp4 is None:
                    raise IOError("设备没有返回有效录像或传输已取消")
                if self.mp4 and s.size and self.available < s.size:
                    raise IOError("MP4 文件接收不完整")
        except Exception as exc:
            self.error = str(exc) or "网络读取失败"
        finally:
            with self.changed:
                self.done = True
                self.changed.notify_all()
            if self.cancelled and not self.cache.closed:
                with self.cache.lock:
                    if not self.users and self.cache.entries.get(s) is self:
                        self.cache.remove(self)

    def wait(self, cancel, report):
        while not self.done and not cancel():
            with self.changed:
                self.changed.wait(.15)
            report(self.available, self.source.size)
        if self.error and not cancel():
            raise IOError(self.error)

    def packets(self, cancel):
        with self.changed:
            while self.mp4 is None and not self.done and not cancel():
                self.changed.wait(.1)
        if cancel():
            return
        if self.error and not self.available:
            raise IOError(self.error)
        if self.mp4:
            raise IOError(self.error or "MP4 需要文件播放器")
        parser = P.FrameParser(strip_audio_header=False)
        with self.path.open("rb") as fp:
            while not cancel():
                with self.changed:
                    count = self.available - fp.tell()
                    if not count:
                        if self.done:
                            if self.error:
                                raise IOError(self.error)
                            if parser.pending:
                                self.error = "录像帧接收不完整"
                                raise IOError(self.error)
                            return
                        self.changed.wait(.1)
                        continue
                yield from parser.feed(fp.read(min(65536, count)))

    def frames(self, cancel, seek=0):
        # Keep only the GOP preceding the target. Decode it without real-time delays.
        origin = previous = None
        pending = []
        started = False
        fps = 25
        video_count = 0
        for packet in self.packets(cancel):
            if cancel():
                return
            video = packet.frame_type in (P.FRAME_I, P.FRAME_B, P.FRAME_P)
            if video:
                if origin is None:
                    origin = packet.pts
                    codec = P.detect_stream_codec(packet.payload)
                elif previous is not None and 16000 <= packet.pts - previous <= 200000:
                    fps = round(1000000 / (packet.pts - previous))
                previous = packet.pts
                video_count += 1
            if origin is None:
                continue
            rel = max(0, packet.pts - origin)
            if not rel and video_count > 1:
                rel = int((video_count - 1) * 1000000 / fps)
            frame = diskread.Frame(rel + 1, packet.frame_type, packet.chn, packet.payload)
            if not started:
                if packet.frame_type == P.FRAME_I and rel <= seek * 1000000:
                    pending.clear()
                pending.append(frame)
                if len(pending) > 4096:
                    raise IOError("录像缺少可定位的关键帧")
                if not video or video_count < 2 or rel < seek * 1000000:
                    continue
                yield "info", dict(video_type=int(codec == P.CODEC_HEVC), frame_rate=fps,
                                   audio_type=2, network=True)
                started = True
                for item in pending:
                    yield "frame", item
                pending.clear()
            else:
                yield "frame", frame
        if not cancel():
            if not started:
                if video_count < 2:
                    self.error = "设备未返回可播放的视频帧"
                raise IOError(self.error or "定位超出录像范围")
            if self.source.duration > 3 and (previous - origin) / 1e6 < self.source.duration - 2 and video_count / fps < self.source.duration - 2:
                self.error = "录像传输提前结束，请重新读取"
                raise IOError(self.error)
