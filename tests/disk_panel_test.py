"""录像分区模块单元测试: 验证按时间搜索、块搜索、旧 bridge 回退逻辑及 DiskPanel UI 交互。"""

from __future__ import annotations

import datetime
import os
import struct
import sys
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cooclient import diskread


def test_record_macro_and_alarm_helpers() -> None:
    # RECBLK=12, RECCHN=3, RECSEG=7
    rid = (12 << 16) | (3 << 9) | 7
    rec = diskread.Record(rid, 3, 1700000000, 1700000300, 10485760, 0, (1 << 0) | (1 << 4))
    assert rec.block_id == 12
    assert rec.seg_id == 7
    assert diskread.rec_chn_id(rid) == 3
    assert rec.duration == 300
    assert "IO报警" in diskread.format_alarm_type(rec.alarm_type)
    assert "超速报警" in diskread.format_alarm_type(rec.alarm_type)
    assert diskread.format_alarm_type(0) == "常规"


def test_time_search_and_fallback() -> None:
    # 1) 新版 bridge search 子命令路径
    rid1 = (5 << 16) | (0 << 9) | 1
    rid2 = (5 << 16) | (1 << 9) | 2
    fake_out = (
        f"REC {rid1} 0 1700001000 1700001600 20971520 0 0\n"
        f"REC {rid2} 1 1700001200 1700001800 10485760 0 16\n"
    )
    with mock.patch.object(diskread, "_run", return_value=(0, fake_out)):
        all_recs = diskread.search_records(0, 1700000000, 1700002000, chn=-1)
        assert len(all_recs) == 2
        alarm_only = diskread.search_records(0, 1700000000, 1700002000, chn=-1, record_mode="alarm")
        assert len(alarm_only) == 1 and alarm_only[0].chn == 1

    # 2) 旧版 bridge.exe 不支持 search 子命令时的自动回退路径
    def legacy_bridge(args, timeout=60.0):
        cmd = args[0]
        if cmd in ("search", "dates", "bad_units"):
            return 1, "ERR unknown command\n"
        if cmd == "units":
            return 0, "UNIT 5 1700000900\n"
        if cmd == "recs":
            return 0, fake_out
        raise AssertionError(f"unexpected cmd {args}")

    with mock.patch.object(diskread, "_run", side_effect=legacy_bridge):
        fb_recs = diskread.search_records(0, 1700001100, 1700001500, chn=0)
        assert len(fb_recs) == 1 and fb_recs[0].record_id == rid1
        dates = diskread.list_dates(0)
        assert dates == [datetime.date(2023, 11, 14)]
        assert diskread.list_bad_units(0) == []


def test_metadata() -> None:
    from cooclient.disk_player import DiskPlayer

    data = bytearray(180)
    struct.pack_into("<cxH", data, 0, b"A", 6234)
    struct.pack_into("<HccHB", data, 16, 9000, b"S", b"E", 55, 12)
    struct.pack_into("<dd", data, 28, 31.25, 121.5)
    gps = diskread.Frame(2000000, 5, 0, struct.pack("<II", 0, len(data)) + data)
    # GPSData_s prefix sampled from the M22 recording on 2026-12-16.
    prefix = bytes.fromhex(
        "4100000016237133c022dd038fe76c1b64324e45120013020000000052d504513776a14024d1cb28e22bc640"
    )
    fix = diskread.parse_metadata(gps._replace(data=gps.data[:8] + prefix + data[len(prefix) :]))
    assert fix and round(fix.latitude, 6) == 22.585134 and round(fix.longitude, 6) == 113.862781
    start = diskread.Frame(3000000, 4, 0, struct.pack("<QBB2xI", 16, 0, 1, 2) + b"ab")
    end = diskread.Frame(5500000, 4, 0, struct.pack("<QBB2xI", 16, 0, 0, 0))
    for frame in (gps, start, end):
        assert diskread.parse_metadata(frame._replace(data=frame.data[:-1])) is None
    assert diskread.parse_metadata(gps._replace(data=gps.data[:8] + b"V" + gps.data[9:])) is None
    assert diskread.parse_metadata(gps._replace(data=b"\x01" + gps.data[1:])) is None
    received = []
    record = diskread.Record(1, 0, 100, 200, 0, 0, 0)
    player = DiskPlayer(0, record, seek_sec=5, on_metadata=lambda *args: received.append(args))
    frames = [diskread.Frame(1000000, 1, 0, b""), gps, start, end, start._replace(pts=2**62)]
    player._open_iterator = lambda: (("frame", frame) for frame in frames)
    player._running = True
    with mock.patch.object(player, "_ensure_decoder"):
        player._run()
    assert received == [
        (player, 106, 0, diskread.GpsFix(-31.25, 121.5, 62.34, 90, 55, 12)),
        (player, 107, 0, diskread.AlarmFrame(16, False, True, b"ab")),
        (player, 109.5, 0, diskread.AlarmFrame(16, False, False, b"")),
    ]


def qt_app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def wait_for(app, predicate):
    import time

    limit = time.monotonic() + 4
    while not predicate() and time.monotonic() < limit:
        app.processEvents()
        time.sleep(0.005)
    assert predicate()


def test_query_and_playback_have_distinct_boundaries():
    from cooclient.ui.recordings import Clip, group_rows

    files = [
        Clip(str(i), s, e, i, 100)
        for i, (s, e) in enumerate([(0, 30), (20, 80), (30, 72), (60, 90), (61, 65)])
    ]
    assert [(g.start, g.end) for g in group_rows(files)] == [(0, 90), (61, 65)]
    assert [(g.start, g.end) for g in group_rows(files, playback=True)] == [(20, 30), (61, 65)]


def test_disk_panel_ui_modes():
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    from cooclient.ui.disk_panel import DiskPanel

    app = qt_app()
    d = datetime.date.today()
    base = int(
        datetime.datetime.combine(d, datetime.time(8), tzinfo=datetime.timezone.utc).timestamp()
    )
    recs = [
        diskread.Record(1, 0, base, base + 600, 100, 0, 0),
        diskread.Record(2, 1, base + 1, base + 500, 200, 2, 16),
    ]
    with (
        mock.patch.object(
            diskread, "list_partitions", return_value=[diskread.Partition(1, 0, 100)]
        ) as parts,
        mock.patch.object(diskread, "list_dates", return_value=[d]),
        mock.patch.object(diskread, "search_records", return_value=recs) as search,
        mock.patch.object(diskread, "list_units", return_value=[diskread.Unit(5, base)]),
        mock.patch.object(diskread, "list_records", return_value=recs) as detail,
    ):
        panel = DiskPanel()
        panel.resize(1100, 620)
        panel.show()
        app.processEvents()
        q = panel.query
        parts.assert_not_called()
        assert q.mode is None and not q.play_btn.isEnabled()
        q.select("calendar")
        wait_for(app, lambda: d in q.cal.days)
        old = q.cancel
        q.filters[1].setCurrentIndex(2)
        assert q.filters[2].isEnabled()
        q.filters[1].setCurrentIndex(0)
        search.assert_not_called()
        q.day(d)
        wait_for(app, lambda: len(q.rows) == 2)
        q.receive(old, "rows", [])
        tree = q.tree
        assert tree.topLevelItemCount() == 1
        item = tree.topLevelItem(0)
        assert item.childCount() == 2 and item.text(8) == "含不完整"
        app.processEvents()
        point = QPoint(tree.columnViewportPosition(6) + 15, 20)
        QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=point)
        assert q.selection() == [q.rows[0]]
        assert tree.all.checkState() == Qt.PartiallyChecked
        with mock.patch.object(panel.player, "open") as start:
            QTest.mouseClick(tree.viewport(), Qt.LeftButton, pos=QPoint(120, 20))
            QTest.mouseDClick(tree.viewport(), Qt.LeftButton, pos=QPoint(120, 20))
            start.assert_called_once_with([q.rows[0]])
        panel.back()
        assert q.selection() == [q.rows[0]]
        tree.toggle_all()
        q.search.setText("CH2")
        assert q.selection() == [q.rows[1]]
        q.search.clear()
        assert q.selection() == [q.rows[1]]
        q.export_btn.click()
        assert panel.export.current is None and not panel.export.start.isEnabled()
        panel.back()
        assert q.selection() == [q.rows[1]]
        q.select("blocks")
        wait_for(app, lambda: not q.scanning)
        assert q.blocks.count() == 2
        detail.assert_not_called()
        q.load_blocks(1)
        wait_for(app, lambda: len(q.rows) == 2)
        detail.assert_called_once_with(0, 5)
        q.select("folder")
        assert not q.rows and not q.tree.checked
        panel.shutdown()
        panel.close()


def test_play_synced_starts_player_and_trajectory():
    from cooclient.ui.disk_panel import DiskPanel
    from cooclient.ui.recordings import Clip

    app = qt_app()
    panel = DiskPanel()
    player = panel.player
    clips = [
        Clip.disk(0, diskread.Record(i, i, s, e, 1000, 0, 0))
        for i, (s, e) in enumerate([(100, 400), (105, 250), (400, 600)])
    ]
    with (
        mock.patch(
            "cooclient.ui.replay_player.DiskPlayer", side_effect=lambda *_a, **_k: mock.Mock()
        ) as create,
        mock.patch.object(player, "previews"),
    ):
        panel.play(clips)
        assert [call.kwargs["seek_sec"] for call in create.call_args_list] == [5, 0]
        assert player.grid_size == 4 and player.group.length == 145
        first = player.players[0]
        gps = diskread.GpsFix(31.2, 121.45, 60, 90, 5, 10)
        alarm = diskread.AlarmFrame(16, False, True, b"")
        player.metadata(object(), 110, 0, alarm)
        assert not player.model.alarms
        player.metadata(first, 110, 0, gps)
        player.metadata(first, 111, 0, alarm)
        assert player.model.alarm_times == (111,)
        assert len(player.model.points) == 1
        player.sensors.collapse()
        player.sensors.update_time(110)
        assert "60" in player.sensors.value.text()
        player.positions = {0: 250, 1: 250}
        player.tick()
        assert player.index == 1 and not player.model.points
        first.stop.assert_called_once()
        last = player.players[0]
        panel.back()
        last.pause.assert_called_once()
        assert player.state == "paused"
        panel.shutdown()
        app.processEvents()


def test_shared_video_fill(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtGui import QImage
    from cooclient.ui import play_view
    from cooclient.ui.replay_player import Tile

    app = qt_app()
    pref = QSettings(str(tmp_path / "video.ini"), QSettings.IniFormat)
    with mock.patch.object(play_view, "QSettings", return_value=pref):
        sizing = play_view.VideoSizing(app)
    with mock.patch.object(play_view, "video_sizing", return_value=sizing):
        cells = [play_view.VideoWidget(), Tile()]
        buttons = [play_view.FillButton(), play_view.FillButton()]
        try:
            for cell in cells:
                cell.resize(300, 220)
                cell.show()
                cell.set_frame(bytes([255, 0, 0]) * 160 * 90, 160, 90)
                assert cell.pixmap().size() == cell.contentsRect().size()
            buttons[0].click()
            assert not buttons[1].isChecked() and not pref.value("video_fill", type=bool)
            for cell in cells:
                assert cell.pixmap().height() < cell.contentsRect().height()
                cell.resize(350, 175)
            buttons[1].click()
            app.processEvents()
            for cell in cells:
                assert cell.pixmap().size() == cell.contentsRect().size()
                assert cell.image.size() == QImage(160, 90, QImage.Format_RGB888).size()
                cell.clear_view()
                assert cell.image.isNull()
        finally:
            for cell in cells:
                cell.close()


def test_single_channel_zoom_and_fullscreen():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from cooclient.ui.disk_panel import DiskPanel
    from cooclient.ui.recordings import Clip

    app = qt_app()
    panel = DiskPanel()
    player = panel.player
    clips = [Clip.disk(0, diskread.Record(i, i, 100, 250, 1000, 0, 0)) for i in range(4)]
    with (
        mock.patch("cooclient.ui.replay_player.DiskPlayer", side_effect=lambda *_a, **_k: mock.Mock()),
        mock.patch.object(player, "previews"),
    ):
        try:
            panel.resize(1280, 800)
            panel.show()
            panel.play(clips)
            app.processEvents()
            original = list(player.players)
            tile = player.tiles[2]
            QTest.mouseClick(tile, Qt.LeftButton)
            assert player.focus == 2
            original[2].set_audio_enabled.assert_called_with(True)
            QTest.mouseDClick(tile, Qt.LeftButton)
            assert player.grid_size == 1 and tile.isVisible() and player.tiles[0].isHidden()
            QTest.mouseDClick(tile, Qt.LeftButton)
            assert player.grid_size == 4
            QTest.keyClick(player.video, Qt.Key_F)
            app.processEvents()
            assert player.video.isFullScreen() and player.grid_size == 1 and tile.isVisible()
            QTest.keyClick(player.video, Qt.Key_Escape)
            app.processEvents()
            assert player.grid_size == 4 and not player.full and not player.video.isWindow()
            assert original == player.players
            player.sensors.ingest(105, diskread.Peripheral(12.34, 1, 300, 35))
            player.sensors.chart.channel = 5
            player.sensors.rebuild()
            player.sensors.update_time(105)
            assert "12.34 V" in player.sensors.value.text()
            assert "12.34 V" in player.sensors.peak.text()
        finally:
            panel.shutdown()
            panel.close()


def test_pcm_gain():
    from cooclient.audio_out import AudioSink

    sink = AudioSink.__new__(AudioSink)
    sink._impl = mock.Mock()
    sink.volume = 0.5
    sink.push(struct.pack("<4h", -32768, -3, 0, 32767))
    sink._impl.push.assert_called_once_with(struct.pack("<4h", -16384, -1, 0, 16383))


def test_peripheral_and_acceleration_frames():
    def decode(kind, payload):
        return diskread.parse_metadata(
            diskread.Frame(0, 5, 0, struct.pack("<II", kind, len(payload)) + payload)
        )

    data = struct.pack("<8I2i2h", 1, 1, 2400, 2, 333, 0, 0, 0, 3010, 3500, 0, 0)
    assert decode(2, data) == diskread.Peripheral(24.0, 2, 333, 35.0)
    assert decode(2, data[:-1]) is None
    assert decode(1, struct.pack("<5h26x", 1, 12, 34, -5, 100)) == diskread.GSensor(12, 34, -5, 100)


def test_queue_protection_and_range():
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from cooclient.ui.recordings import Clip
    from cooclient.ui.replay_export import Export, QMessageBox, parse_range

    app = qt_app()
    queue = Export()
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "video.mp4"
        src.write_bytes(b"original content")
        c = Clip(src.name, 86390, 86410, 1, src.stat().st_size, path=src)
        assert parse_range(c, "23:59:55", "00:00:05") == (86395, 86405)
        queue.replace([c])
        queue.inputs[0].setText("00:45:00")
        queue.validate()
        assert not queue.apply.isEnabled()
        queue.fill_times(86395, 86405)
        queue.apply_range()
        assert (
            queue.tasks[0].size == c.size / 2 and queue.tasks[0].name == "video_235955-000005.mp4"
        )
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            assert not queue.replace([c, c])
        assert len(queue.tasks) == 1
        queue.fill_times(c.start, c.end)
        queue.apply_range()
        queue.directory = root / "out"
        queue.begin()
        wait_for(app, lambda: not queue.current)
        assert queue.complete and (queue.directory / c.name).read_bytes() == src.read_bytes()
        queue.replace([c])
        queue.directory = root / "out"
        queue.begin()
        wait_for(app, lambda: not queue.current)
        assert queue.tasks[0].state == "fail"
        assert (queue.directory / c.name).read_bytes() == src.read_bytes()
        queue.replace([])
        assert not queue.tasks and queue.directory is None


def test_export_staging_inherits_output_directory():
    import tempfile
    import threading
    from pathlib import Path

    from cooclient.ui.recordings import Clip
    from cooclient.ui.replay_export import Task, write_task

    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        clip = Clip.disk(0, diskread.Record(1, 0, 100, 200, 1000, 0, 0))
        task = Task(clip, clip.start, clip.end)
        cancel = threading.Event()

        def mux(part, record, path, *args):
            staged = Path(path)
            assert staged.parent == directory and staged.name != task.name
            staged.write_bytes(b"test")
            return True

        with mock.patch.object(diskread, "export_record_mp4", side_effect=mux):
            write_task(task, directory, "", cancel, mock.Mock())
        assert list(directory.iterdir()) == [directory / task.name]


def test_amap_default_override_and_reset():
    import tempfile
    from PySide6.QtCore import QSettings

    from cooclient.config import AppSettings
    from cooclient.ui.trajectory_map import _read_amap_config

    with tempfile.TemporaryDirectory() as tmp:
        store = QSettings(os.path.join(tmp, "test.ini"), QSettings.IniFormat)
        with mock.patch("cooclient.config.QSettings", return_value=store), mock.patch(
            "cooclient.config.DEFAULT_AMAP_KEY", "bundled"
        ):
            live = AppSettings()
            assert _read_amap_config() == ("bundled", True)
            AppSettings().save_map("personal", False)
            live.save()
            assert _read_amap_config() == ("personal", False)
            AppSettings().save_map("", True)
            assert _read_amap_config() == ("bundled", True)
            assert not store.contains("amap_key")


def test_map_providers_are_isolated():
    import tempfile
    from PySide6.QtCore import QSettings, QUrlQuery
    from cooclient.config import AppSettings
    from cooclient.ui.amap_static import static_url
    from cooclient.ui.trajectory_map import TrajectoryMap
    from cooclient.ui.trajectory_model import TrajectoryModel

    app = qt_app()
    endpoints = {
        "amap": ("restapi.amap.com", "key", "location", "121.470000,31.230000"),
        "baidu": ("api.map.baidu.com", "ak", "center", "121.470000,31.230000"),
        "google": ("maps.googleapis.com", "key", "center", "31.230000,121.470000"),
    }
    with tempfile.TemporaryDirectory() as tmp:
        store = QSettings(os.path.join(tmp, "maps.ini"), QSettings.IniFormat)
        with mock.patch("cooclient.config.QSettings", return_value=store), mock.patch(
            "cooclient.config.DEFAULT_AMAP_KEY", "default-key"
        ):
            settings = AppSettings()
            settings.save_map("", True, baidu="b-key", google="g-key")
            widget = TrajectoryMap(TrajectoryModel())
            for provider, key in (("baidu", "b-key"), ("google", "g-key"), ("amap", "default-key")):
                settings.select_map(provider)
                widget.refresh_config()
                assert widget.provider == widget._client.provider == provider
                assert widget._api_key == key
                url = static_url(provider, 31.23, 121.47, 14, 320, 240, 2, widget._api_key)
                host, field, coord, value = endpoints[provider]
                query = QUrlQuery(url)
                assert url.host() == host and query.queryItemValue(field) == key
                assert query.queryItemValue(coord) == value
                assert AppSettings().map_provider == provider
            widget.shutdown()
            app.processEvents()


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
    print("disk_panel_test ALL PASSED")
