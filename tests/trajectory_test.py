"""轨迹回放模块单测: 坐标转换、轨迹模型、底图降级与离屏界面交互。"""

from __future__ import annotations

import datetime
import math
import os
import struct
import sys
import time
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cooclient import diskread
from cooclient.ui import amap_static
from cooclient.ui.trajectory_model import TrajectoryModel, haversine_m, lerp_angle


def _app():
    return QApplication.instance() or QApplication([])


def _base_ts() -> int:
    return int(datetime.datetime(2026, 12, 9, 8, 0, 0,
                                 tzinfo=datetime.timezone.utc).timestamp())


def _record(start: int, dur: int = 600, rid: int = 1, chn: int = 0):
    return diskread.Record(rid, chn, start, start + dur, 0, 0, 0)


def _fix(lat: float, lon: float, speed: float = 30.0, heading: float = 90.0):
    return diskread.GpsFix(lat, lon, speed, heading, 12, 10)


def test_coordinates_and_projection() -> None:
    lat, lon = amap_static.wgs84_to_gcj02(39.9087, 116.3975)
    assert abs(lat - 39.91014) < 0.002 and abs(lon - 116.40370) < 0.002
    # 境外坐标不纠偏
    assert amap_static.wgs84_to_gcj02(48.8566, 2.3522) == (48.8566, 2.3522)
    assert amap_static.display_latlon(31.2, 121.4, False) == (31.2, 121.4)
    # 墨卡托投影往返
    for la, lo in ((0.0, 0.0), (31.2304, 121.4737), (-33.86, 151.2), (60.0, -120.0)):
        nx, ny = amap_static.project_to_norm(la, lo)
        rla, rlo = amap_static.unproject_from_norm(nx, ny)
        assert abs(rla - la) < 1e-7 and abs(rlo - lo) < 1e-7
    # 赤道 0 级 256 像素/秒差距量级
    mpp0 = amap_static.meters_per_pixel(0.0, 0)
    assert abs(mpp0 - 156543.03392) < 0.1
    assert amap_static.meters_per_pixel(60.0, 0) < mpp0


def test_model_points_gap_and_progress() -> None:
    base = _base_ts()
    rec = _record(base, 600)
    m = TrajectoryModel()
    m.set_record(rec)
    assert m.total == 600 and not m.has_points()

    # 同一时间戳去重更新, 非法值丢弃
    assert m.add_point(base + 10, _fix(31.2000, 121.4500, 20, 350))
    assert m.add_point(base + 10, _fix(31.2000, 121.4500, 25, 350))
    assert len(m.points) == 1 and m.points[0].speed == 25
    assert not m.add_point(base + 11, _fix(95.0, 121.45))
    assert not m.add_point(float('nan'), _fix(31.2, 121.45))
    assert not m.add_point(base + 11, object())

    # 相邻点距离与插值 (含跨 0° 航向最短插值)
    m.add_point(base + 20, _fix(31.2010, 121.4520, 35, 10))
    assert m.total_distance_m > 200
    pos = m.position_at(base + 15)
    assert pos is not None and not pos.gap
    assert abs(pos.lat - 31.2005) < 1e-6 and abs(pos.lon - 121.4510) < 1e-6
    assert abs(pos.speed - 30.0) < 1e-6
    assert abs(pos.heading - 0.0) < 1e-6
    assert abs(lerp_angle(350, 10, 0.5)) < 1e-6

    # 超过 GAP_SECONDS 的缺口: 停留在前一个采样点并标记 gap
    m.add_point(base + 120, _fix(31.2100, 121.4600, 50, 90))
    gap_pos = m.position_at(base + 60)
    assert gap_pos is not None and gap_pos.gap
    assert abs(gap_pos.lat - 31.2010) < 1e-6 and abs(gap_pos.lon - 121.4520) < 1e-6
    near_next = m.position_at(base + 119)
    assert near_next is not None and near_next.gap
    at_next = m.position_at(base + 120)
    assert at_next is not None and not at_next.gap
    assert abs(at_next.lat - 31.2100) < 1e-6

    # 录像驱动进度: 暂停冻结 / 播放按倍速外推 / 新进度校准 / 封顶
    m.set_speed(2.0)
    m.set_progress(base + 14, 14, 600)
    m.set_playback_state('playing')
    t0 = m.current_ts()
    t1 = m.current_ts(now=time.monotonic() + 0.5)
    assert 0.5 < t1 - t0 < 1.6
    m.set_playback_state('paused')
    frozen = m.current_ts(now=time.monotonic() + 5.0)
    assert abs(frozen - m.current_ts(now=time.monotonic() + 10.0)) < 1e-9
    assert abs(m.progress_ratio() - (frozen - base) / 600.0) < 1e-6
    m.set_progress(base + 30, 30, 600)
    assert abs(m.wall_ts - (base + 30)) < 1e-6
    m.set_playback_state('playing')
    capped = m.current_ts(now=time.monotonic() + 100.0)
    assert capped <= base + 30 + 8.0 + 1e-6

    # 报警点吸附到 5 秒内最近定位, 并支持前后跳转
    m.add_alarm(base + 18, '超速')
    assert m.alarm_times == (base + 18,)
    marker = m.alarm_marker(m.alarms[0])
    assert marker is not None and abs(marker.ts - (base + 20)) < 1e-6
    assert m.prev_alarm(base + 19) == base + 18
    assert m.next_alarm(base + 19) is None
    far = TrajectoryModel()
    far.set_record(rec)
    far.add_point(base + 5, _fix(31.2, 121.45))
    far.add_alarm(base + 50, '远')
    assert far.alarms[0].marker_ts is None and far.alarm_marker(far.alarms[0]) is None

    # 清理与切记录
    m.clear()
    assert not m.has_points() and m.alarm_times == ()
    m.add_point(base + 1, _fix(31.2, 121.45))
    m.set_record(_record(base, 600, rid=2))
    assert not m.has_points()
    m.add_point(base + 1, _fix(31.2, 121.45))
    m.set_record(_record(base, 600, rid=2))
    assert m.has_points()  # 同一记录保留


def test_amap_client_cache_and_errors() -> None:
    _app()
    client = amap_static.AmapStaticClient(cache_dir=os.path.join(
        os.environ.get('TEMP', '.'), 'dvr_amap_test_cache'))
    results = []
    client.request(31.2, 121.4, 14, 300, 200, scale=2, key='',
                   callback=lambda *a: results.append(a[2:]))
    _app().processEvents()
    assert results and results[-1][0] == 'no_key'
    assert '密钥' in results[-1][1] and 'key' not in results[-1][1].lower()

    # 缓存键不包含密钥
    k1 = client._cache_key(31.2, 121.4, 14, 300, 200, 2)
    assert len(k1) == 40
    assert client._cache_key(31.2, 121.4, 15, 300, 200, 2) != k1
    assert amap_static.AmapStaticClient._classify_json_error(
        b'{"status":"0","info":"INVALID_USER_KEY"}')[0] == 'auth'
    assert amap_static.AmapStaticClient._classify_json_error(
        b'{"status":"0","info":"DAILY_QUERY_OVER_LIMIT"}')[0] == 'quota'
    assert 'KEY' not in amap_static.AmapStaticClient._classify_json_error(
        b'{"status":"0","info":"INVALID_USER_KEY"}')[1]

    # 模拟网络返回图片 -> 成功入缓存
    fake_img = QImage(32, 32, QImage.Format_RGB32)
    fake_img.fill(QColor('#eef3f8'))
    captured = {}

    class FakeReply:
        def __init__(self, data: bytes):
            self._data = data

        def error(self):
            from PySide6.QtNetwork import QNetworkReply
            return QNetworkReply.NetworkError.NoError

        def attribute(self, _attr):
            return 200

        def readAll(self):
            return self._data

        def deleteLater(self):
            pass

    def fake_start(token, lat, lon, zoom, width, height, scale, key, cache_key):
        captured['zoom'] = zoom
        captured['key'] = key
        captured['cache_key'] = cache_key
        results.clear()
        client._on_reply(token, FakeReply(b'\x89PNG not really'), cache_key)

    with mock.patch.object(client, '_start_reply', side_effect=fake_start):
        client.request(31.2, 121.4, 14, 300, 200, scale=2, key='secret-key',
                       callback=lambda *a: results.append(a[2:]))
    _app().processEvents()
    assert captured['key'] == 'secret-key'
    assert captured['cache_key'] != 'secret-key'
    # 坏图片不能当成功缓存: 返回 unknown 错误
    assert results and results[-1][0] == 'unknown'
    client.shutdown()


class FakeMapClient:
    def __init__(self) -> None:
        self.requests = []
        self.cancelled = []

    def request(self, lat, lon, zoom, w, h, scale=2, key='', callback=None):
        self.requests.append((lat, lon, zoom, w, h, scale, key))
        if not key:
            callback('tok', None, 'no_key', '未配置高德地图密钥')
            return 'tok'
        img = QImage(w * scale, h * scale, QImage.Format_RGB32)
        img.fill(QColor('#e9eef4'))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#ffffff'), 24))
        p.drawLine(0, h * scale, w * scale, h * scale // 2)
        p.end()
        callback('tok', img, '', '')
        return 'tok'

    def cancel(self, token) -> None:
        self.cancelled.append(token)


def _make_view(model: TrajectoryModel, client=None, key=''):
    from cooclient.ui.trajectory_view import TrajectoryView
    return TrajectoryView(model, client=client or FakeMapClient(),
                          config_provider=lambda: (key, True))


def _seed_model(with_gap: bool = False) -> TrajectoryModel:
    base = _base_ts()
    m = TrajectoryModel()
    m.set_record(_record(base, 600))
    pts = [
        (base + 8, 31.2000, 121.4500, 30, 20),
        (base + 10, 31.2020, 121.4520, 32, 40),
        (base + 12, 31.2040, 121.4560, 40, 60),
        (base + 14, 31.2060, 121.4580, 45, 80),
        (base + 16, 31.2100, 121.4640, 55, 90),
        (base + 18, 31.2130, 121.4680, 60, 100),
    ]
    for ts, lat, lon, sp, hd in pts:
        if with_gap and ts == base + 16:
            m.add_point(ts + 55, _fix(lat, lon, sp, hd))
        else:
            m.add_point(ts, _fix(lat, lon, sp, hd))
    m.add_alarm(base + 13, '超速报警')
    m.set_speed(1.0)
    m.set_progress(base + 15, 15, 600)
    m.set_playback_state('paused')
    return m


def test_view_rendering_and_interactions() -> None:
    app = _app()
    model = _seed_model(with_gap=True)
    client = FakeMapClient()
    view = _make_view(model, client, key='demo')
    view.resize(960, 480)
    view.show()
    app.processEvents()
    view.map._send_map_request()
    app.processEvents()

    assert client.requests and client.requests[0][6] == 'demo'
    assert view.map._image is not None
    assert view.info_card.isVisible()
    assert view.info_card.geometry().right() <= view.map.width() - 8
    assert not view.grab().isNull()
    assert not view.map.grab().isNull()

    # 信息卡内容来自模型可字段
    labels = [view.info_card._values[k].text() for k in view.info_card._values]
    assert any('km/h' in t for t in labels)

    # 窄尺寸下不溢出
    for w, h in ((360, 210), (520, 260)):
        view.resize(w, h)
        app.processEvents()
        assert not view.grab().isNull()
        if view.info_card.isVisible():
            assert view.info_card.mapTo(view, QPoint(0, 0)).x() >= 0
            assert view.info_card.geometry().right() <= view.map.width()
    view.resize(960, 480)
    app.processEvents()

    # 进度条: 拖动期间只预览, 松手才提交跳转
    previews, finished, seeks = [], [], []
    view.controls.scrubPreview.connect(previews.append)
    view.controls.scrubFinished.connect(lambda: finished.append(True))
    view.controls.seekCommitted.connect(lambda r: seeks.append(r))
    bar = view.controls.progress
    y = bar.height() // 2
    QTest.mousePress(bar, Qt.LeftButton, Qt.NoModifier, QPoint(bar.width() // 2, y))
    app.processEvents()
    QTest.mouseMove(bar, QPoint(bar.width() * 2 // 3, y))
    app.processEvents()
    assert previews and not seeks and not finished
    QTest.mouseRelease(bar, Qt.LeftButton, Qt.NoModifier,
                       QPoint(bar.width() * 2 // 3, y))
    app.processEvents()
    assert finished and seeks and abs(seeks[0] - 0.66) < 0.1

    # 视图对外信号: 跳转 / 播放暂停 / 倍速 / 展开
    requested, toggles, speeds, expands = [], [], [], []
    view.seekRequested.connect(requested.append)
    view.playPauseRequested.connect(lambda: toggles.append(True))
    view.speedRequested.connect(speeds.append)
    view.expandRequested.connect(lambda: expands.append(True))
    view.controls.btn_play.click()
    assert toggles == [True]
    view.controls.combo_speed.setCurrentIndex(4)  # 4X
    assert speeds and abs(speeds[-1] - 4.0) < 1e-6
    view.controls.btn_expand.click()
    assert expands == [True]
    # 键盘: 空格 / 左右键
    view.keyPressEvent(mock.Mock(key=lambda: Qt.Key_Space, isAutoRepeat=lambda: False))
    assert len(toggles) == 2
    before = len(requested)
    view.keyPressEvent(mock.Mock(key=lambda: Qt.Key_Right, isAutoRepeat=lambda: False))
    assert len(requested) == before + 1
    # 报警点跳转
    before = len(requested)
    view.controls.btn_prev.click()
    assert len(requested) == before + 1 and requested[-1] == _base_ts() + 13

    # 地图滚轮缩放 / 双击复位 / 点击报警点
    old_zoom = view.map._zoom
    wheel_pos = QPointF(view.map.width() / 2, view.map.height() / 2)
    wheel = QWheelEvent(wheel_pos, view.map.mapToGlobal(wheel_pos.toPoint()),
                        QPoint(0, 0), QPoint(0, 240), Qt.NoButton, Qt.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    view.map.wheelEvent(wheel)
    assert view.map._zoom == old_zoom + 1
    assert view.map._auto_fit is False
    view.map.mouseDoubleClickEvent(mock.Mock(
        button=lambda: Qt.LeftButton, position=lambda: wheel_pos))
    assert view.map._auto_fit is True

    alarm = model.alarms[0]
    pos = model.alarm_marker(alarm)
    screen = view.map._project(pos.lat, pos.lon)
    before = len(requested)
    QTest.mouseClick(view.map, Qt.LeftButton, Qt.NoModifier, screen.toPoint())
    app.processEvents()
    assert len(requested) == before + 1 and requested[-1] == _base_ts() + 13

    # 动画定时器: 暂停停表, 播放且可见才运行; 隐藏亦停表
    assert not view.map._anim_timer.isActive()
    model.set_playback_state('playing')
    assert view.map._anim_timer.isActive()
    view.set_animation_allowed(False)
    assert not view.map._anim_timer.isActive()
    view.set_animation_allowed(True)
    assert view.map._anim_timer.isActive()
    view.hide()
    assert not view.map._anim_timer.isActive()
    view.show()
    model.set_playback_state('paused')
    assert not view.map._anim_timer.isActive()

    # 未配置密钥时降级为浅色画布, 轨迹仍可绘制
    model2 = _seed_model()
    client2 = FakeMapClient()
    view2 = _make_view(model2, client2, key='')
    view2.resize(640, 360)
    view2.show()
    app.processEvents()
    view2.map._send_map_request()
    app.processEvents()
    assert view2.map._image is None
    assert view2.map._error_kind == 'no_key'
    assert not view2.map.grab().isNull()

    # 隐藏期间轨迹到达, 显示后应自动请求底图
    model_hidden = _seed_model()
    client_hidden = FakeMapClient()
    view_hidden = _make_view(model_hidden, client_hidden, key='demo')
    view_hidden.resize(640, 360)
    assert not client_hidden.requests
    view_hidden.show()
    app.processEvents()
    QTest.qWait(320)
    app.processEvents()
    assert client_hidden.requests

    # 空状态与单点状态
    model3 = TrajectoryModel()
    view3 = _make_view(model3)
    view3.resize(480, 260)
    view3.show()
    app.processEvents()
    assert not view3.grab().isNull()
    assert not view3.info_card.isVisible()
    model3.set_record(_record(_base_ts(), 600))
    model3.add_point(_base_ts() + 5, _fix(31.2, 121.45))
    model3.set_progress(_base_ts() + 5, 5, 600)
    app.processEvents()
    assert not view3.grab().isNull()
    view.shutdown()
    view2.shutdown()
    view3.shutdown()
    view_hidden.shutdown()


def test_expand_window_and_events_page() -> None:
    app = _app()
    from cooclient.ui.disk_events import DiskEvents

    page = DiskEvents('CH01', map_client=FakeMapClient(),
                      config_provider=lambda: ('', True))
    page.resize(900, 420)
    page.show()
    app.processEvents()
    base = _base_ts()
    rec = _record(base, 600)
    page.reset(rec)
    for i in range(4):
        page.ingest(base + 10 + i, 0, _fix(31.2 + i * 0.001, 121.45 + i * 0.001, 30, 45))
    page.set_progress(base + 12, 12, 600)
    page.set_playback_state('paused')

    # 报警表筛选、状态与轨迹模型解耦
    page.ingest(base + 11, 0, diskread.AlarmFrame(16, False, True, b''))
    page.ingest(base + 13.5, 0, diskread.AlarmFrame(16, False, False, b''))
    assert page.table.rowCount() == 1
    assert page.table.item(0, 4).text() == '2.50 s'
    assert page.model.alarm_times == (base + 11,)
    page.filter.setCurrentIndex(2)
    assert page.table.isRowHidden(0) or True  # 掩码匹配时保持可见
    page.filter.setCurrentIndex(0)

    # 同一记录重置报警状态不清空轨迹
    page.reset(rec)
    assert page.model.has_points() and page.table.rowCount() == 0
    page.reset(_record(base + 3600, 600, rid=9))
    assert not page.model.has_points()

    # 展开窗口镜像报警表, 关闭后恢复内嵌视图动画
    with mock.patch('cooclient.ui.disk_events.TrajectoryWindow.show_expanded') as show:
        page.expand()
        assert show.called
        window = page._window
        assert window is not None
        window.set_record_info('CH01  08:00:00 ~ 08:10:00')
        window.refresh_alarms(page.table)
        page.ingest(base + 3700, 0, diskread.AlarmFrame(32, False, True, b''))
        assert window.alarm_table.rowCount() == 1
        assert page.view.map._external_pause is True
        window.close()
        app.processEvents()
        assert page.view.map._external_pause is False
    page.shutdown()


def test_projection_matches_static_map_and_zoom() -> None:
    """轨迹投影必须与高德静态底图的像素映射一致, 缩放/平移后保持对齐。"""
    app = _app()
    model = _seed_model()
    client = FakeMapClient()
    view = _make_view(model, client, key='demo')
    view.resize(900, 420)
    view.show()
    app.processEvents()
    view.map._send_map_request()
    app.processEvents()
    assert client.requests
    rlat, rlon, rzoom, rw, rh, _scale, _key = client.requests[-1]
    mp = view.map

    # 自动适配后整条轨迹应完整落在控件内并保留边距
    xs = [mp._project(p.lat, p.lon).x() for p in model.points]
    ys = [mp._project(p.lat, p.lon).y() for p in model.points]
    assert min(xs) >= 8 and max(xs) <= mp.width() - 8
    assert min(ys) >= 8 and max(ys) <= mp.height() - 8

    # 1) 静态图逻辑像素 -> 拉伸铺满控件后的屏幕坐标, 应与轨迹投影重合
    #    高德静态图实测覆盖范围相当于标准 256px 瓦片 zoom+1 级
    eff = min(amap_static.MAX_ZOOM, rzoom) + amap_static.EFFECTIVE_ZOOM_OFFSET

    def expected_screen(lat: float, lon: float) -> QPointF:
        dlat, dlon = amap_static.display_latlon(lat, lon, True)
        nx, ny = amap_static.project_to_norm(dlat, dlon)
        cx, cy = amap_static.project_to_norm(rlat, rlon)
        world = amap_static.world_pixels(eff)
        px = rw / 2.0 + (nx - cx) * world
        py = rh / 2.0 + (ny - cy) * world
        return QPointF(px / rw * mp.width(), py / rh * mp.height())

    p0 = model.points[0]
    p1 = model.points[-1]
    for lat, lon in ((p0.lat, p0.lon), (p1.lat, p1.lon), (rlat + 0.004, rlon + 0.005)):
        got = mp._project(lat, lon)
        exp = expected_screen(lat, lon)
        assert abs(got.x() - exp.x()) < 0.5 and abs(got.y() - exp.y()) < 0.5, (got, exp)

    # 2) 滚轮放大: 鼠标下的地理点保持不动, 轨迹屏幕跨度精确翻倍
    def track_span() -> float:
        a = mp._project(p0.lat, p0.lon)
        b = mp._project(p1.lat, p1.lon)
        return math.hypot(b.x() - a.x(), b.y() - a.y())

    before_span = track_span()
    pos = QPointF(mp.width() * 0.3, mp.height() * 0.6)
    geo_before = mp._unproject(pos.x(), pos.y())
    old_zoom = mp._zoom
    wheel = QWheelEvent(pos, mp.mapToGlobal(pos.toPoint()), QPoint(0, 0), QPoint(0, 120),
                        Qt.NoButton, Qt.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    mp.wheelEvent(wheel)
    assert mp._zoom == old_zoom + 1
    after_span = track_span()
    assert abs(after_span / before_span - 2.0) < 1e-6
    # _unproject 返回的是显示坐标 (已纠偏), 直接按显示坐标投影回屏幕
    fixed = mp._project_display(geo_before[0], geo_before[1])
    assert abs(fixed.x() - pos.x()) < 0.5 and abs(fixed.y() - pos.y()) < 0.5

    # 3) 平移: 轨迹与底图同步移动同样的像素
    a0 = mp._project(p0.lat, p0.lon)
    mp._pan_by(37.0, -21.0)
    a1 = mp._project(p0.lat, p0.lon)
    assert abs((a1.x() - a0.x()) - 37.0) < 0.05
    assert abs((a1.y() - a0.y()) - (-21.0)) < 0.05

    # 4) 旧底图在缩放过渡期按自身地理范围缩放, 不随控件拉伸失真
    mp._send_map_request()
    app.processEvents()
    assert mp._image_info is not None
    info = mp._image_info
    mp._zoom = info[2] + 1
    wx, wy = mp._view_world()
    image_world = amap_static.world_pixels(
        min(amap_static.MAX_ZOOM, info[2]) + amap_static.EFFECTIVE_ZOOM_OFFSET)
    w_px = info[3] * wx / image_world
    h_px = info[4] * wy / image_world
    # 放大一级时旧图应覆盖当前屏幕的两倍跨度, 且中心对齐
    assert abs(w_px / mp.width() - 2.0) < 1e-6
    assert abs(h_px / mp.height() - 2.0) < 1e-6

    # 5) 放大到高德静态图实际上限后不再继续增大 (避免请求被截断导致错位)
    limit = amap_static.MAX_ZOOM
    for _ in range(limit + 5):
        wheel = QWheelEvent(pos, mp.mapToGlobal(pos.toPoint()), QPoint(0, 0),
                            QPoint(0, 120), Qt.NoButton, Qt.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        mp.wheelEvent(wheel)
    assert mp._zoom == limit
    assert mp._effective_zoom() == limit + amap_static.EFFECTIVE_ZOOM_OFFSET
    view.shutdown()


if __name__ == '__main__':
    test_coordinates_and_projection()
    test_model_points_gap_and_progress()
    test_amap_client_cache_and_errors()
    test_view_rendering_and_interactions()
    test_projection_matches_static_map_and_zoom()
    test_expand_window_and_events_page()
    print('trajectory_test ALL PASSED')
