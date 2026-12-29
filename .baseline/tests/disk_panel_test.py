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
        alarm_only = diskread.search_records(
            0, 1700000000, 1700002000, chn=-1, record_mode="alarm")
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
    struct.pack_into('<cxH', data, 0, b'A', 6234)
    struct.pack_into('<HccHB', data, 16, 9000, b'S', b'E', 55, 12)
    struct.pack_into('<dd', data, 28, 31.25, 121.5)
    gps = diskread.Frame(2000000, 5, 0, struct.pack('<II', 0, len(data)) + data)
    start = diskread.Frame(3000000, 4, 0, struct.pack('<QBB2xI', 16, 0, 1, 2) + b'ab')
    end = diskread.Frame(5500000, 4, 0, struct.pack('<QBB2xI', 16, 0, 0, 0))
    for frame in (gps, start, end):
        assert diskread.parse_metadata(frame._replace(data=frame.data[:-1])) is None
    assert diskread.parse_metadata(gps._replace(data=gps.data[:8] + b'V' + gps.data[9:])) is None
    assert diskread.parse_metadata(gps._replace(data=b'\x01' + gps.data[1:])) is None
    received = []
    record = diskread.Record(1, 0, 100, 200, 0, 0, 0)
    player = DiskPlayer(0, record, seek_sec=5, on_metadata=lambda *args: received.append(args))
    frames = [diskread.Frame(1000000, 1, 0, b''), gps, start, end, start._replace(pts=2**62)]
    player._open_iterator = lambda: (('frame', frame) for frame in frames)
    player._running = True
    with mock.patch.object(player, '_ensure_decoder'):
        player._run()
    assert received == [(player, 106, 0, diskread.GpsFix(-31.25, 121.5, 62.34, 90, 55, 12)),
                        (player, 107, 0, diskread.AlarmFrame(16, False, True, b'ab')),
                        (player, 109.5, 0, diskread.AlarmFrame(16, False, False, b''))]


def test_disk_panel_ui_modes() -> None:
    from PySide6.QtWidgets import QApplication
    from cooclient.ui.disk_panel import DiskPanel

    app = QApplication.instance() or QApplication([])
    panel = DiskPanel()

    # 模拟注入分区、存储块(含坏块)及检索记录
    panel._apply_parts([diskread.Partition(1, 0, 64 * 1024 ** 3)])
    d = datetime.date(2026, 12, 9)
    base_ts = int(datetime.datetime(2026, 12, 9, 8, 0, 0, tzinfo=datetime.timezone.utc).timestamp())
    units = [diskread.Unit(10, base_ts, False), diskread.Unit(11, base_ts + 3600, False)]
    bad = [diskread.Unit(12, base_ts + 7200, True)]
    panel._apply_meta([d], units, bad)
    assert panel.unit_table.rowCount() == 3

    # 块号过滤与隐藏损坏块开关
    panel.chk_show_bad.setChecked(False)
    assert panel.unit_table.rowCount() == 2
    panel.edit_block_filter.setText("11")
    assert panel.unit_table.rowCount() == 1

    # 填充时间搜索结果与报警事件
    rid = (10 << 16) | (0 << 9) | 1
    recs = [
        diskread.Record(rid, 0, base_ts, base_ts + 600, 50 * 1048576, 0, 0),
        diskread.Record(rid + 1, 0, base_ts + 600, base_ts + 900, 25 * 1048576, 2, 1),
    ]
    evts = [diskread.AlarmEvent(1, base_ts + 650, 1)]
    panel._apply_search_results("按时间搜索测试", recs, evts)
    assert panel.rec_table.rowCount() == 2
    assert panel.evt_table.rowCount() == 1

    page = panel.event_pages.currentWidget()
    page.reset(recs[0])
    cell = panel.grid.active_cell
    cell.player = mock.Mock()
    alarm = diskread.AlarmFrame(16, False, True, b'')
    panel._metadata.emit(object(), base_ts, 0, alarm)
    assert page.table.rowCount() == 0
    for offset in (0, 1):
        fix = diskread.GpsFix(31.2 + offset / 100, 121.45, 60, 90, 5, 10)
        panel._metadata.emit(cell.player, base_ts + 8 + offset, 0, fix)
    panel._metadata.emit(cell.player, base_ts + 10, 0, alarm)
    assert not page.badge.isHidden() and page.track.marks == {1}
    assert base_ts + 10 in panel.timeline.alarm_times
    assert not page.track.grab().isNull()
    panel._metadata.emit(cell.player, base_ts + 12.5, 0, alarm._replace(started=False))
    assert page.badge.isHidden() and page.table.item(0, 4).text() == '2.50 s'
    page.filter.setCurrentIndex(1)
    assert page.table.isRowHidden(0)
    page.filter.setCurrentIndex(0)
    with mock.patch.object(panel, '_play_synced', return_value=1) as play:
        page.table.cellDoubleClicked.emit(0, 0)
        play.assert_called_once_with(base_ts + 5)
    page.ingest(base_ts + 13, 0, diskread.AlarmFrame(1 << 63, True, False, b''))
    assert '8000000000000000' in page.table.item(1, 2).text()
    panel.stop()
    assert not page.track.points and not panel.timeline.alarm_times

    panel._select_all_records()
    assert len(panel._checked_records()) == 2
    panel._invert_record_selection()
    assert len(panel._checked_records()) == 0
    panel.shutdown()
    _ = app


if __name__ == "__main__":
    test_metadata()
    test_record_macro_and_alarm_helpers()
    test_time_search_and_fallback()
    test_disk_panel_ui_modes()
    print("disk_panel_test ALL PASSED")
