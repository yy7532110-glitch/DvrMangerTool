"""离屏回归。直接运行 python tests/test_responsiveness.py。"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEventLoop, QTimer
from cooclient.device import Device
from cooclient.media import MediaStream
from cooclient.ui.main_window import MainWindow
from cooclient.ui.play_view import FrameBridge


class ResponsivenessTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_latest_frame_and_late_callbacks(self):
        target = Mock()
        bridge = FrameBridge(target)
        first = bridge.resume()
        stale = Mock()
        notify = bridge.queued(stale)
        notify("playing")
        first(b"old", 1, 1)
        bridge.invalidate()
        current = bridge.resume()
        thread_ids = []
        report = bridge.queued(lambda: thread_ids.append(threading.get_ident()))

        def deliver():
            for i in range(100):
                current(bytes([i]) * 3, 1, 1)
            first(b"old", 1, 1)
            notify("stopped")
            report()

        worker = threading.Thread(target=deliver)
        worker.start()
        worker.join()
        target.set_frame.assert_not_called()
        self.app.processEvents()
        target.set_frame.assert_called_once_with(bytes([99]) * 3, 1, 1)
        stale.assert_not_called()
        self.assertEqual(thread_ids, [threading.get_ident()])
        current(b"new", 1, 1)
        bridge.invalidate()
        self.app.processEvents()
        self.assertEqual(target.set_frame.call_count, 1)

    def test_cancel_while_connecting(self):
        started, release = threading.Event(), threading.Event()
        sock = MagicMock()
        sock.__enter__.return_value = sock

        def delayed_open(xml):
            started.set()
            release.wait(2)
            return sock

        error = Mock()
        with patch("cooclient.media.TCPClient.open_stream", side_effect=delayed_open):
            stream = MediaStream("127.0.0.1", 1, "", on_error=error)
            stream.start()
            try:
                self.assertTrue(started.wait(1))
                self.assertTrue(stream._thread.is_alive())
                stream.stop()
                stream.stop()
            finally:
                release.set()
                stream._thread.join(2)
            self.assertFalse(stream._thread.is_alive())
            sock.recv.assert_not_called()
            sock.__exit__.assert_called_once()
            error.assert_not_called()

    def test_last_frame_delivered_after_burst(self):
        target = Mock()
        bridge = FrameBridge(target)
        push = bridge.resume()
        push(b"one", 1, 1)
        self.app.processEvents()
        loop = QEventLoop()
        target.set_frame.side_effect = lambda *_: loop.quit()
        push(b"two", 1, 1)
        push(b"end", 1, 1)
        QTimer.singleShot(500, loop.quit)
        loop.exec()
        target.set_frame.assert_called_with(b"end", 1, 1)

    def test_recording_file_notification(self):
        window = MainWindow()
        self.addCleanup(window.close)
        cell = window.video_grid.selected_cell
        received = Mock()
        with patch("cooclient.media.MediaStream") as factory:
            cell.start_recording(Device("127.0.0.1"), "a.mp4", None, received)
            factory.call_args.kwargs["on_file"]("local.mp4")
            factory.call_args.kwargs["on_state"]("stopped")
            self.app.processEvents()
        received.assert_called_once_with("local.mp4")
        self.assertFalse(cell.is_playing)

    def test_live_switch_retry_and_mute(self):
        window = MainWindow()
        self.addCleanup(window.close)
        window.current = Device("127.0.0.1")
        cell = window.video_grid.selected_cell
        with patch("cooclient.media.MediaStream") as factory:
            window._on_cell_play_stop(cell)
            old = factory.call_args.kwargs
            cell.btn_audio.click()
            factory.return_value.set_audio_enabled.assert_called_with(True)
            self.assertEqual(factory.call_count, 1)
            cell.start_preview(window.current, 3, 1)
            old["on_error"](TimeoutError("old"))
            old["on_state"]("stopped")
            self.app.processEvents()
            self.assertTrue(cell.is_playing)
            factory.call_args.kwargs["on_error"](TimeoutError("new"))
            self.app.processEvents()
            self.assertFalse(cell.is_playing)
            self.assertIn("new", cell.video.text())
            window._on_cell_play_stop(cell)
            self.assertTrue(cell.is_playing)
            self.assertEqual((cell.channel, cell.stream_type), (3, 1))

    def test_online_audio_and_switch(self):
        window = MainWindow()
        self.addCleanup(window.close)
        from cooclient.ui.playback_panel import online_clips
        panel = window.playback_panel
        player = panel.player
        clips = online_clips(Device("127.0.0.1"), [
            dict(name=f"{ch}.avi", date=100, time=60, chn=ch) for ch in (0,1)])
        with patch.object(panel.cache, "acquire", side_effect=lambda source: Mock(
                source=source, available=0, done=True, mp4=False, error=None)), patch(
                "cooclient.ui.replay_player.DiskPlayer", side_effect=lambda *a, **kw: Mock()) as factory:
            panel.play(clips)
            first, second = player.players
            player.muted = False
            player.volume.setValue(75)
            player.audio()
            first.set_audio_enabled.assert_called_with(True)
            player.choose(player.thumbs.item(1))
            first.set_audio_enabled.assert_called_with(False)
            second.set_audio_enabled.assert_called_with(True)
            error = factory.call_args.kwargs["on_error"]
            panel.play(clips)
            error(TimeoutError("old"))
            self.app.processEvents()
            self.assertFalse(player.failed)
            second.stop.assert_called_once()
            factory.call_args.kwargs["on_error"](TimeoutError("new"))
            self.app.processEvents()
            self.assertIn(1, player.failed)
            self.assertIn("失败", player.tiles[1].text())

    def test_capture_uses_original_device_and_preserves_existing_file(self):
        window = MainWindow()
        self.addCleanup(window.close)
        window.current = Mock()
        device = Mock()
        client = device.client.return_value
        client.send_command.return_value = "<message><filepath>/sd/test.jpg</filepath></message>"
        sock = MagicMock()
        client.open_stream.return_value = sock
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory) / "test.jpg"
            dest.write_bytes(b"previous")
            sock.__enter__.return_value.recv.side_effect = [b"partial", TimeoutError()]
            window._capture(device, 1, directory)
            self.assertEqual(dest.read_bytes(), b"previous")
            sock.__enter__.return_value.recv.side_effect = [b"new", b""]
            window._capture(device, 1, directory)
            self.assertEqual(dest.read_bytes(), b"new")
            self.assertEqual(list(Path(directory).iterdir()), [dest])
        window.current.client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
