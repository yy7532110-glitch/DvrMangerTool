"""Regression tests for streaming, interrupted downloads and shared cache ownership."""
import socket
import unittest
from unittest.mock import patch

from cooclient import diskread
from cooclient.network_replay import NetworkSource, ReplayCache
from cooclient.simulator import make_frame


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.cache = ReplayCache()
        self.addCleanup(self.cache.close)
        self.source = NetworkSource("127.0.0.1", 5677, "test.avi", 100, 1, 0, 1)
        self.video = b"\0\0\0\1\x67" + bytes(32)
        self.data = (make_frame(1, 0, 1000000, self.video)
                     + make_frame(3, 0, 1000000, bytes.fromhex("0001a000") + b"\xd5"*320)
                     + make_frame(0, 0, 1040000, self.video))

    def pair(self):
        client, server = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        return client, server

    @patch("cooclient.network_replay.TCPClient.open_stream")
    def test_progressive_play_and_reuse(self, connect):
        client, server = self.pair()
        connect.return_value = client
        with self.cache.read(self.source) as entry:
            server.sendall(self.data[:7])
            server.sendall(self.data[7:])
            frames = entry.frames(lambda: False)
            self.assertEqual(next(frames)[1]["frame_rate"], 25)
            self.assertFalse(entry.done)
            next(frames)
            audio = next(frames)[1]
            self.assertEqual(diskread.disk_audio(audio, 2), ("alaw", b"\xd5"*320))
            server.close()
            list(frames)
            self.cache.clear()
            self.assertTrue(entry.path.exists())
        with self.cache.read(self.source) as second:
            self.assertIs(second, entry)
            self.assertEqual(len(list(second.frames(lambda: False))), 4)
        self.assertEqual(connect.call_count, 1)
        self.assertEqual(self.cache.clear(), 0)
        self.assertFalse(entry.path.exists())

    @patch("cooclient.network_replay.TCPClient.open_stream")
    def test_truncated_retry(self, connect):
        a, b = self.pair()
        c, d = self.pair()
        connect.side_effect = [a, c]
        b.sendall(self.data[:-3])
        b.close()
        with self.cache.read(self.source) as entry:
            with self.assertRaisesRegex(IOError, "不完整"):
                list(entry.frames(lambda: False))
        d.sendall(self.data)
        d.close()
        with self.cache.read(self.source) as retry:
            self.assertEqual(len(list(retry.frames(lambda: False))), 4)
            self.assertIsNot(entry, retry)

    @patch("cooclient.network_replay.TCPClient.open_stream")
    def test_size_limit(self, connect):
        client, server = self.pair()
        connect.return_value = client
        self.cache.limit = 60
        server.sendall(self.data)
        server.close()
        with self.cache.read(self.source) as entry:
            with self.assertRaisesRegex(IOError, "缓存已满"):
                entry.wait(lambda: False, lambda *_: None)
            self.assertLessEqual(entry.size, 60)

    @patch("cooclient.network_replay.TCPClient.open_stream")
    def test_cancel_blocked_download(self, connect):
        client, server = self.pair()
        connect.return_value = client
        with self.cache.read(self.source) as entry:
            server.sendall(self.data)
            with entry.changed:
                self.assertTrue(entry.changed.wait_for(lambda: entry.available > 0, 3))
        entry.worker.join(3)
        self.assertFalse(entry.worker.is_alive())
        self.assertFalse(self.cache.entries)
