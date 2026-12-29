"""Run with python -m unittest discover -s tests -p test_replay_fixes.py."""
import os
import subprocess
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from cooclient import protocol, diskread
from cooclient.audio_out import decode_alaw
from cooclient.disk_player import DiskPlayer
from cooclient.ffmpeg_locate import find_ffmpeg
from cooclient.simulator import make_frame
from cooclient.ui.playback_panel import OnlineQuery, online_clips, device_stamp
from cooclient.device import Device
import datetime as dt
from cooclient.ui.recordings import Clip, group_rows


class ReplayTests(unittest.TestCase):
    def check_audio(self, packet, expected):
        self.assertEqual(diskread.strip_hisi_audio_header(packet), expected)
        parser = protocol.FrameParser()
        raw = make_frame(protocol.FRAME_AUDIO, 1, 100, packet)
        self.assertEqual(parser.feed(raw[:31]), [])
        self.assertEqual([f.payload for f in parser.feed(raw[31:])], [expected])

    def test_hisi(self):
        a = b"\xd5" * 160
        b = b"\x55" * 200
        fixed = protocol.HISI_AUDIO_HEADER
        self.check_audio(fixed + a, a)
        self.check_audio((fixed + a) * 3, a * 3)
        self.check_audio((b"\x00\x01\x50\x00" + a + fixed + b) * 2, (a + b) * 2)
        self.check_audio(b"\x00\x01\x40\x00" + a[:128], a[:128])
        self.check_audio(a + fixed, a + fixed)
        self.check_audio(fixed + b[:40] + fixed + b[44:], b[:40] + fixed + b[44:])

    def test_alaw(self):
        data = bytes(range(256))
        ref = subprocess.check_output([find_ffmpeg(), "-loglevel", "error",
            "-f", "alaw", "-ar", "8000", "-i", "pipe:0", "-f", "s16le", "pipe:1"],
            input=data)
        self.assertEqual(decode_alaw(data), ref)

    @patch("cooclient.audio_out.AudioSink")
    def test_disk_audio_output(self, sink):
        player = DiskPlayer(0, unit_id=1, audio_on=True)
        player._audio_type = 2
        packet = (protocol.HISI_AUDIO_HEADER + b"\xd5" * 200) * 3
        player._push_audio(diskread.Frame(0, diskread.FRAME_G726, 0, packet))
        # A-law silence is +8. No header samples should interrupt it.
        sink.return_value.push.assert_called_once_with(b"\x08\x00" * 600)
        player._stop_audio()

    @patch("cooclient.ui.main_window.fetch_product_status")
    @patch("cooclient.ui.main_window.discovery.discover")
    def test_online_discovery_and_stale_results(self, discover, status):
        from cooclient.ui.main_window import MainWindow
        from PySide6.QtTest import QTest
        app = QApplication.instance() or QApplication([])
        window = MainWindow()
        self.addCleanup(window.close)
        window._switch_nav(1)
        search = window.playback_panel.query
        window._add_device("192.0.2.1", "first", window._port())

        def scan(port, on_found):
            on_found("192.0.2.2", "second")
            on_found("192.0.2.2", "second")
            return ["192.0.2.2"]

        discover.side_effect = scan
        search.btn_scan.click()
        for _ in range(100):
            QTest.qWait(10)
            if search.btn_scan.isEnabled():
                break
        self.assertTrue(search.btn_scan.isEnabled())
        self.assertEqual(search.combo_dev.count(), 2)
        self.assertEqual(search.device.devid, "first")
        with patch("cooclient.ui.playback_panel.threading.Thread"):
            search.btn_search.click()
            old = search.cancel
            search.btn_search.click()
        files = [dict(name="A.mp4", chn=0, date=120, time=60),
                 dict(name="B.mp4", chn=1, date=120, time=60)]
        clips = online_clips(search.device, files)
        search.receive(search.cancel, "online", clips)
        search.receive(old, "online", [])
        self.assertEqual(search.tree.rows, clips)
        for keyword in ("ch2", "b.MP4"):
            search.search.setText(keyword)
            self.assertEqual(search.tree.rows, clips[1:])
        search.search.setText("00:02:00")
        self.assertEqual(search.tree.rows, clips)
        old = search.cancel
        search.combo_dev.setCurrentIndex(1)
        search.receive(old, "online", clips)
        self.assertFalse(search.tree.rows)
        self.assertEqual(device_stamp(dt.datetime(2026,12,26)), 1798243200)

    @patch("cooclient.ui.playback_panel.query_files_all")
    def test_online_search_dates_then_day(self, query):
        app = QApplication.instance() or QApplication([])
        panel = OnlineQuery(None)
        self.addCleanup(panel.close)
        panel.set_devices([Device("127.0.0.1")])
        day = dt.date(2026, 12, 25)
        start = device_stamp(day)
        query.return_value = [
            dict(name=f"{n}.avi", date=start + n * 86400, time=300, chn=0)
            for n in range(2)]
        panel.begin.setDateTime(dt.datetime(2026, 12, 25))
        panel.end.setDateTime(dt.datetime(2026, 12, 26, 23, 59, 59))
        with patch("cooclient.ui.playback_panel.threading.Thread") as thread:
            panel.btn_search.click()
            args = thread.call_args.kwargs
            args["target"](*args["args"])
            app.processEvents()
            self.assertFalse(panel.tree.rows)
            self.assertTrue(panel.tree.isHidden())
            self.assertEqual(panel.chips.count(), 2)
            self.assertFalse(panel.export_btn.isEnabled())
            panel.chips.itemAt(0).widget().click()
            self.assertEqual([c.start for c in panel.tree.rows], [start])
            panel.day(day + dt.timedelta(days=1))
            self.assertEqual([c.start for c in panel.tree.rows], [start + 86400])
            self.assertEqual(thread.call_count, 1)
            panel.btn_search.click()
            self.assertFalse(panel.by_day)
            self.assertFalse(panel.tree.rows)
            panel.receive(args["args"][0], "calendar_days", {day: []})
            self.assertFalse(panel.cal.days)

    def test_online_order_and_selection(self):
        app = QApplication.instance() or QApplication([])
        panel = OnlineQuery(None)
        table = panel.tree
        files = [dict(name=str(i), date=t, chn=ch, time=299, size=1048576) for i, (t, ch) in
                 enumerate([(1061, 1), (1060, 2), (1000, 10), (1005, 2), (1122, 0)])]
        dev = Device("127.0.0.1")
        clips = online_clips(dev, files)
        table.fill(clips)
        self.assertEqual([table.topLevelItem(i).key for i in range(3)], [1000,1061,1122])
        self.assertEqual(table.topLevelItem(0).childCount(), 3)
        self.assertEqual(table.topLevelItem(0).text(9), "3.0")
        played, exported = [], []
        panel.play.connect(played.extend)
        panel.export.connect(exported.extend)
        table.play.emit(table.topLevelItem(0).child(1).clips)
        self.assertEqual(played[-1].name, "1")
        table.fill(online_clips(dev,[dict(name=f"{t}-{ch}", date=1000+t*299, chn=ch,
                                   time=299, size=33423360)
                              for t in range(51) for ch in range(8)]))
        self.assertEqual(table.topLevelItemCount(), 51)
        row = table.topLevelItem(0)
        self.assertEqual(row.childCount(), 8)
        self.assertEqual(row.text(5), "00:04:59")
        self.assertEqual(row.text(9), "255.0")
        table.checked.update(row.clips)
        table.sync()
        panel.play_btn.click()
        self.assertEqual([c.channel for c in played[-8:]], list(range(1,9)))
        panel.export_btn.click()
        self.assertEqual(exported, played[-8:])
        table.fill(online_clips(dev,[dict(name=f"{t}-{ch}",date=t,chn=ch,time=10)
                                     for t in (0,10,20) for ch in range(4)]))
        self.assertEqual(table.topLevelItemCount(),3)
        self.assertFalse(table.checked)
        panel.close()

    @patch("cooclient.audio_out.AudioSink")
    def test_mislabeled_disk_audio(self, sink):
        player = DiskPlayer(0, unit_id=1, audio_on=True)
        player._audio_type = 1
        data = bytes.fromhex("00 01 A0 00") + bytes([0xd5])*320
        frame = diskread.Frame(40000, 3, 0, data)
        self.assertEqual(diskread.disk_audio(frame, 1), ("alaw", data[4:]))
        player._push_audio(frame)
        sink.return_value.push.assert_called_once_with(bytes([8,0])*320)
        player._stop_audio()
        pcm = frame._replace(type=diskread.FRAME_PCM)
        self.assertEqual(diskread.disk_audio(pcm, 1), ("s16le", data))
        unframed = frame._replace(data=bytes(640))
        self.assertEqual(diskread.disk_audio(unframed, 1), ("s16le", bytes(640)))

    def test_disk_mp4_audio_duration(self):
        import json
        import tempfile
        from cooclient.ffmpeg_locate import find_ffprobe
        video = subprocess.check_output([
            find_ffmpeg(), "-loglevel", "error", "-f", "lavfi", "-i",
            "testsrc=size=128x96:rate=25", "-t", "1", "-c:v", "libx264",
            "-preset", "ultrafast", "-f", "h264", "-"])
        def stream():
            yield "info", {"audio_type": 1, "frame_rate": 25}
            yield "frame", diskread.Frame(0, 1, 0, video)
            packet = bytes.fromhex("0001A000") + bytes([213])*320
            for i in range(25):
                yield "frame", diskread.Frame(i * 40000, 3, 0, packet)
        with tempfile.TemporaryDirectory(dir=os.path.dirname(__file__)) as tmp:
            dest = os.path.join(tmp, "test.mp4")
            self.assertTrue(diskread._mux_stream_to_mp4(stream(), dest))
            result = subprocess.check_output([
                find_ffprobe(), "-v", "error", "-show_entries",
                "stream=codec_name,duration", "-of", "json", dest])
            durations = {s["codec_name"]: float(s["duration"])
                         for s in json.loads(result)["streams"]}
            self.assertAlmostEqual(durations["aac"], 1, delta=0.04)
            self.assertAlmostEqual(durations["h264"], 1, delta=0.04)

