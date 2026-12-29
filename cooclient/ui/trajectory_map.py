"""轨迹地图画布 (Qt 原生叠加静态底图)。

底图由 amap_static 请求; 轨迹、节点、报警点、车辆光标与比例尺全部按
相机投影实时绘制。轨迹进度由 TrajectoryModel 跟随录像播放时间驱动。
"""

from __future__ import annotations

import datetime
import math
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import (
    QEasingCurve,
    QPointF,
    QRect,
    QRectF,
    QTimer,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QToolTip, QWidget

from ..config import AppSettings, MAP_NAMES
from .amap_static import (
    get_default_client,
    wgs84_to_gcj02,
    EFFECTIVE_ZOOM_OFFSET,
    MAX_LAT,
    MAX_ZOOM,
    MIN_ZOOM,
    TILE_SIZE,
    display_latlon,
    meters_per_pixel,
    project_to_norm,
    unproject_from_norm,
    world_pixels,
)
from .trajectory_model import AlarmMark, GAP_SECONDS, Position, TrajectoryModel

# 夜间底图与高对比轨迹
COLOR_PLAYED = QColor("#4fd1c5")
COLOR_UNPLAYED = QColor("#33506a")
COLOR_HALO = QColor(15, 32, 50, 220)
COLOR_GAP = QColor(82, 110, 138, 165)
COLOR_START = QColor("#16a34a")
COLOR_END = QColor("#e11d48")
COLOR_ALARM = QColor("#ef4444")
COLOR_ALARM_HOVER = QColor("#dc2626")
COLOR_PANEL_BG = QColor(13, 33, 55, 225)
COLOR_PANEL_BORDER = QColor(255, 255, 255, 42)
COLOR_PANEL_TEXT = QColor("#e6f1ff")
COLOR_PANEL_MUTED = QColor("#9cc4e4")
COLOR_FALLBACK_BG = QColor("#0f2032")


def _read_amap_config() -> Tuple[str, bool]:
    try:
        from ..config import AppSettings
        settings = AppSettings()
        return settings.effective_amap_key, bool(settings.amap_adjust_gcj02)
    except Exception:
        return "", True


def _fmt_ts(ts: float) -> str:
    try:
        return datetime.datetime.fromtimestamp(
            ts, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OSError, OverflowError):
        return str(ts)


class TrajectoryMap(QWidget):
    """轨迹地图: 底图 + 轨迹叠加 + 缩放/平移 + 报警点点击。"""

    alarmClicked = Signal(float)

    def __init__(self, model: TrajectoryModel, client=None,
                 config_provider: Optional[Callable[[], Tuple[str, bool]]] = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(160, 120)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)

        self.route_color = COLOR_PLAYED
        self.model = model
        self._managed = client is None and config_provider is None
        self.provider = AppSettings().map_provider if self._managed else "amap"
        self._client = client if client is not None else get_default_client(self.provider)
        self._config_provider = config_provider or self._provider_config
        key, adjust = self._safe_config()
        self._api_key = key
        self._adjust = adjust

        # 相机 (中心为显示坐标: WGS84 或 GCJ-02, 取决于纠偏设置)
        self._center_lat = 31.2304
        self._center_lon = 121.4737
        self._zoom = 14
        self._auto_fit = True
        self._fit_done = False
        self._content_margins = (16, 16, 16, 16)

        # 底图与请求状态
        self._image: Optional[QImage] = None
        # (中心纬度, 中心经度, 缩放级别, 请求逻辑宽, 请求逻辑高); 用于按地理范围定位底图
        self._image_info: Optional[Tuple[float, float, int, int, int]] = None
        # 新底图淡入期间垫在下方的旧底图, 避免缩放/平移时露出空白背景
        self._old_image: Optional[QImage] = None
        self._old_info: Optional[Tuple[float, float, int, int, int]] = None
        self._image_opacity = 1.0
        self._error_kind = ""
        self._error_message = ""
        self._map_token: Optional[str] = None
        self._request_timer = QTimer(self)
        self._request_timer.setSingleShot(True)
        self._request_timer.setInterval(160)
        self._request_timer.timeout.connect(self._send_map_request)
        self._fade = QVariantAnimation(self)
        self._fade.setDuration(200)
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._fade.valueChanged.connect(self._on_fade)
        self._fade.finished.connect(self._on_fade_finished)

        # 几何缓存
        self._geom_rev = -1
        self._geom_cam: Optional[Tuple] = None
        self._geom_size: Tuple[int, int] = (0, 0)
        self._geom_adjust = adjust
        self._screen_pts: List[QPointF] = []
        self._display_latlons: List[Tuple[float, float]] = []
        self._runs: List[Tuple[int, int]] = []   # (start_idx, end_idx) 连续非缺口段
        self._run_polys: List[QPolygonF] = []
        self._gap_pairs: List[Tuple[QPointF, QPointF]] = []

        # 动画
        self._pulse = 0.0
        self._external_pause = False
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick)

        # 交互
        self._preview_ts: Optional[float] = None
        self._pressed_alarm: Optional[AlarmMark] = None
        self._press_pos: Optional[QPointF] = None
        self._last_mouse: Optional[QPointF] = None
        self._panning = False
        self._hover_alarm: Optional[AlarmMark] = None
        self._avoid_rect = QRect()

        self._last_rev = model.revision
        self._ready = False
        model.changed.connect(self._on_model_changed)
        self._sync_timer()
        self._ready = True

    # ------------------------------------------------------------------
    # 配置与相机
    # ------------------------------------------------------------------
    def _provider_config(self):
        settings = AppSettings()
        return settings.map_key(self.provider), settings.amap_adjust_gcj02

    def _safe_config(self) -> Tuple[str, bool]:
        try:
            key, adjust = self._config_provider()
            return str(key or "").strip(), bool(adjust)
        except Exception:
            return "", True

    def refresh_config(self) -> None:
        provider = AppSettings().map_provider if self._managed else self.provider
        switched = provider != self.provider
        if switched:
            self._cancel_request()
            self.provider = provider
            self._client = get_default_client(provider)
            self._auto_fit = True
        key, adjust = self._safe_config()
        changed_key = key != self._api_key
        self._api_key = key
        changed_adjust = adjust != self._adjust
        self._adjust = adjust
        if switched or changed_adjust or changed_key:
            self._cancel_request()
            self._invalidate_geometry()
            self._hover_alarm = None
            self._error_kind = self._error_message = ""
            self._fade.stop()
            self._image = self._old_image = None
            self._image_info = self._old_info = None
            if self._auto_fit and self.model.has_points():
                self.fit_to_track()
            self._schedule_request()
            self.update()

    def set_animation_allowed(self, allowed: bool) -> None:
        self._external_pause = not allowed
        self._sync_timer()

    def set_content_margins(self, left: int, top: int, right: int, bottom: int) -> None:
        margins = (max(0, int(left)), max(0, int(top)),
                   max(0, int(right)), max(0, int(bottom)))
        if margins == self._content_margins:
            return
        self._content_margins = margins
        if self._auto_fit and self.model.has_points():
            self.fit_to_track()
        else:
            self._invalidate_geometry()
            self.update()

    def set_avoid_rect(self, rect: QRect) -> None:
        if rect != self._avoid_rect:
            self._avoid_rect = QRect(rect)
            self.update()

    def set_preview_ts(self, ts: Optional[float]) -> None:
        if ts == self._preview_ts:
            return
        self._preview_ts = ts
        self.update()

    # ---- 投影 ----------------------------------------------------------
    def _display_point(self, lat: float, lon: float) -> Tuple[float, float]:
        # The input switch describes the device. Baidu accepts GCJ-02 centers
        # directly; Google uses the uncorrected geographic position.
        if self.provider == "google":
            if self._adjust:
                return lat, lon
            wlat, wlon = lat, lon
            for _ in range(3):
                glat, glon = wgs84_to_gcj02(wlat, wlon)
                wlat += lat - glat
                wlon += lon - glon
            return wlat, wlon
        return display_latlon(lat, lon, self._adjust)

    def _zoom_offset(self) -> float:
        if self.provider == "google":
            return 0
        if self.provider == "baidu":
            # Approximate Baidu Mercator at one projected metre per pixel at z18.
            return math.log2(40075452.0 / TILE_SIZE) - 18
        return EFFECTIVE_ZOOM_OFFSET

    def _effective_zoom(self, zoom: Optional[int] = None) -> float:
        """高德静态图的真实渲染缩放级别 (实测: zoom+1, 服务端封顶 MAX_ZOOM)。"""
        z = int(self._zoom if zoom is None else zoom)
        z = max(MIN_ZOOM, min(MAX_ZOOM, z))
        return z + self._zoom_offset()

    def _view_world(self) -> Tuple[float, float]:
        """当前相机下整个归一化世界在屏幕上的像素宽高。

        高德静态底图按请求逻辑尺寸 (rw × rh) 渲染后铺满控件, 且实测 scale=2 时
        图片覆盖的地理范围相当于标准 256px 瓦片 zoom+1 级, 因此屏幕每像素对应的
        地理跨度是 world_pixels(effective_zoom) * W / rw。轨迹投影、旧图过渡与
        比例尺共用这一尺度, 缩放/平移时与底图严格同比例变化。
        """
        rw, rh = self._request_size()
        w = max(1.0, float(self.width()))
        h = max(1.0, float(self.height()))
        world = world_pixels(self._effective_zoom())
        return world * w / rw, world * h / rh

    def _project_display(self, lat: float, lon: float) -> QPointF:
        nx, ny = project_to_norm(lat, lon)
        cx, cy = project_to_norm(self._center_lat, self._center_lon)
        world_x, world_y = self._view_world()
        return QPointF(self.width() / 2.0 + (nx - cx) * world_x,
                       self.height() / 2.0 + (ny - cy) * world_y)

    def _project(self, lat: float, lon: float) -> QPointF:
        dlat, dlon = self._display_point(lat, lon)
        return self._project_display(dlat, dlon)

    def _unproject(self, sx: float, sy: float) -> Tuple[float, float]:
        cx, cy = project_to_norm(self._center_lat, self._center_lon)
        world_x, world_y = self._view_world()
        nx = cx + (sx - self.width() / 2.0) / world_x
        ny = cy + (sy - self.height() / 2.0) / world_y
        lat, lon = unproject_from_norm(nx, ny)
        return lat, lon

    def _set_center(self, lat: float, lon: float) -> None:
        self._center_lat = max(-MAX_LAT, min(MAX_LAT, lat))
        self._center_lon = max(-180.0, min(180.0, lon))

    def fit_to_track(self) -> None:
        """按当前尺寸与卡片留白适配整条轨迹。"""
        pts = self.model.points
        if not pts:
            self._auto_fit = True
            self._fit_done = False
            self.update()
            return
        display = [self._display_point(p.lat, p.lon) for p in pts]
        norms = [project_to_norm(lat, lon) for lat, lon in display]
        min_x = min(n[0] for n in norms)
        max_x = max(n[0] for n in norms)
        min_y = min(n[1] for n in norms)
        max_y = max(n[1] for n in norms)
        cx = (min_x + max_x) / 2.0
        cy = (min_y + max_y) / 2.0
        c_lat, c_lon = unproject_from_norm(cx, cy)
        self._set_center(c_lat, c_lon)

        w = max(40, self.width())
        h = max(40, self.height())
        left, top, right, bottom = self._content_margins
        pad_x = min(max(left, right), max(16, int(w * 0.32)))
        # 上下留出足够的跟随余量, 避免刚适配完就被下一个采样点顶出边界而频繁重适配
        pad_y = min(max(top, bottom), max(12, int(h * 0.28)))
        pad_y = max(pad_y, min(int(h * 0.12), 48))
        avail_w = max(32.0, w - 2.0 * pad_x)
        avail_h = max(32.0, h - 2.0 * pad_y)
        span_x = max_x - min_x
        span_y = max_y - min_y
        rw, rh = self._request_size()
        offset = self._zoom_offset()
        if span_x < 1e-8 and span_y < 1e-8:
            zoom = MAX_ZOOM
        else:
            # 屏幕跨度 = span * world_pixels(effective_zoom) * W / rw,
            # 反解允许的最大世界像素后再折回有效缩放级别
            allow_x = avail_w * rw / max(span_x * w, 1e-12) if span_x >= 1e-8 else 1e18
            allow_y = avail_h * rh / max(span_y * h, 1e-12) if span_y >= 1e-8 else 1e18
            world = max(1.0, min(allow_x, allow_y))
            zoom = math.floor(math.log2(world / TILE_SIZE) - offset)
        self._zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        self._auto_fit = True
        self._fit_done = True
        self._invalidate_geometry()
        self._schedule_request()
        self.update()

    # ---- 底图请求 ------------------------------------------------------
    def _request_size(self) -> Tuple[int, int]:
        mw = max(1, self.width())
        mh = max(1, self.height())
        factor = min(1.0, 512.0 / max(mw, mh))
        rw = max(64, int(round(mw * factor)))
        rh = max(64, int(round(mh * factor)))
        # 高德静态图 scale=2 时要求宽高乘积不超过 512*512
        if rw * rh > 512 * 512:
            shrink = math.sqrt((512.0 * 512.0) / (rw * rh))
            rw = max(64, int(rw * shrink))
            rh = max(64, int(rh * shrink))
        return rw, rh

    def _current_request_params(self) -> Tuple:
        rw, rh = self._request_size()
        return (round(self._center_lat, 6), round(self._center_lon, 6),
                int(self._zoom), rw, rh)

    def _schedule_request(self) -> None:
        """安排一次按最新相机参数的底图请求。

        不取消在途请求: 自动跟随/缩放时相机可能高频变化, 若每次变化都中止请求
        会导致永远拿不到新图(界面停留在旧缩放级别的小图块)。在途请求返回后
        会按自身地理范围绘制并按需补发最新请求。
        """
        self._request_timer.stop()
        if self.isVisible() and self.model.has_points():
            self._request_timer.start()

    def _cancel_request(self) -> None:
        timer = getattr(self, '_request_timer', None)
        if timer is None:
            return
        timer.stop()
        if self._map_token is not None:
            try:
                self._client.cancel(self._map_token)
            except Exception:
                pass
            self._map_token = None

    def _send_map_request(self) -> None:
        if not self.model.has_points() or not self.isVisible():
            return
        if self.width() < 32 or self.height() < 32:
            return
        # 已有请求在途: 等它返回后再按最新相机补发, 避免相互取消饿死
        if self._map_token is not None:
            return
        key, adjust = self._safe_config()
        self._api_key = key
        if adjust != self._adjust:
            self._adjust = adjust
            self._invalidate_geometry()
        rw, rh = self._request_size()
        expected = self._current_request_params()
        # 当前底图已是同一相机参数: 无需重复请求
        if self._image_info == expected and self._image is not None:
            return
        lat = round(self._center_lat, 6)
        lon = round(self._center_lon, 6)
        try:
            token = self._client.request(
                lat, lon, int(self._zoom), rw, rh, scale=2, key=key,
                callback=lambda tok, img, kind, msg, exp=expected:
                    self._on_map_reply(exp, tok, img, kind, msg),
            )
        except Exception:
            self._error_kind = "unknown"
            self._error_message = "底图加载失败"
            self._map_token = None
            self.update()
            return
        self._map_token = token

    def _on_fade(self, value) -> None:
        try:
            self._image_opacity = float(value)
        except (TypeError, ValueError):
            self._image_opacity = 1.0
        self.update()

    def _on_fade_finished(self) -> None:
        self._image_opacity = 1.0
        self._old_image = None
        self._old_info = None
        self.update()

    def _on_map_reply(self, expected: Tuple, token: str,
                      image: Optional[QImage], kind: str, message: str) -> None:
        if self._map_token == token:
            self._map_token = None
        if image is not None and not image.isNull():
            # 即使相机在请求期间又移动了, 返回的图仍按自身地理范围有效;
            # 先接收显示(过渡期按地理范围对齐), 再按最新相机补发请求
            if self._image is not None and self._image_info is not None:
                self._old_image = self._image
                self._old_info = self._image_info
            # Preserve road contrast on bright static tiles without changing the cached image.
            self._image = image.convertToFormat(QImage.Format_RGB32)
            if self.provider == "amap":
                self._image.invertPixels()
                tint = QPainter(self._image)
                tint.fillRect(self._image.rect(), QColor(15, 32, 50, 130))
                tint.end()
            self._image_info = expected
            self._error_kind = ""
            self._error_message = ""
            self._image_opacity = 0.0
            self._fade.stop()
            self._fade.start()
            if expected != self._current_request_params():
                self._schedule_request()
        else:
            self._error_kind = kind or "unknown"
            self._error_message = message or "底图加载失败"
            # 保留已有底图(按地理范围缩放/平移显示), 仅在从未获取到底图时走兜底画布
        self.update()

    # ------------------------------------------------------------------
    # 模型与动画
    # ------------------------------------------------------------------
    def _on_model_changed(self) -> None:
        rev = self.model.revision
        if rev != self._last_rev:
            self._last_rev = rev
            self._invalidate_geometry()
            if not self.model.has_points():
                self._auto_fit = True
                self._fit_done = False
                self._cancel_request()
                self._image = None
                self._image_info = None
                self._old_image = None
                self._old_info = None
                self._image_opacity = 1.0
                self._error_kind = ""
                self._error_message = ""
                self._hover_alarm = None
            elif self._preview_ts is not None:
                self._preview_ts = None
        if self.model.has_points() and self._auto_fit:
            if not self._fit_done:
                self.fit_to_track()
            else:
                self._ensure_track_visible()
        if getattr(self, '_ready', False):
            self._sync_timer()
            self.update()

    def _ensure_track_visible(self) -> None:
        """自动跟随时, 新增点超出视野才重新适配, 避免每秒抖动与冗余底图请求。"""
        if self.width() < 40 or self.height() < 40:
            return
        self._ensure_geometry()
        if not self._screen_pts:
            return
        margin = 10.0
        w, h = float(self.width()), float(self.height())
        candidates: List[QPointF] = list(self._screen_pts)
        pos = self.model.position_at(ts=self._effective_ts())
        if pos is not None:
            candidates.append(self._project(pos.lat, pos.lon))
        for pt in candidates:
            if (pt.x() < margin or pt.x() > w - margin
                    or pt.y() < margin or pt.y() > h - margin):
                self.fit_to_track()
                return

    def _sync_timer(self) -> None:
        should = (self.model.is_playing and self.model.has_points()
                  and self.isVisible() and not self._external_pause)
        if should:
            if not self._anim_timer.isActive():
                self._pulse = 0.0
                self._anim_timer.start()
        else:
            self._anim_timer.stop()
            self._pulse = 0.0

    def _tick(self) -> None:
        self._pulse = (self._pulse + 0.045) % 1.0
        self.update()

    # ------------------------------------------------------------------
    # 几何缓存
    # ------------------------------------------------------------------
    def _invalidate_geometry(self) -> None:
        self._geom_rev = -1

    def _rebuild_geometry(self) -> None:
        pts = self.model.points
        self._screen_pts = []
        self._display_latlons = []
        self._runs = []
        self._run_polys = []
        self._gap_pairs = []
        if not pts:
            self._geom_rev = self.model.revision
            return
        for p in pts:
            dlat, dlon = self._display_point(p.lat, p.lon)
            self._display_latlons.append((dlat, dlon))
            self._screen_pts.append(self._project_display(dlat, dlon))
        times = self.model.times
        n = len(pts)
        start = 0
        for i in range(n - 1):
            connected = (times[i + 1] - times[i]) <= GAP_SECONDS
            if not connected:
                self._gap_pairs.append((self._screen_pts[i], self._screen_pts[i + 1]))
                if i > start:
                    self._runs.append((start, i))
                start = i + 1
        if n >= 2 and start < n - 1:
            self._runs.append((start, n - 1))
        self._run_polys = [QPolygonF(self._screen_pts[a:b + 1])
                           for a, b in self._runs]
        self._geom_rev = self.model.revision
        self._geom_cam = (round(self._center_lat, 9), round(self._center_lon, 9), self._zoom)
        self._geom_size = (self.width(), self.height())
        self._geom_adjust = self._adjust

    def _ensure_geometry(self) -> None:
        cam = (round(self._center_lat, 9), round(self._center_lon, 9), self._zoom)
        if (self._geom_rev != self.model.revision
                or self._geom_cam != cam
                or self._geom_size != (self.width(), self.height())
                or self._geom_adjust != self._adjust):
            self._rebuild_geometry()

    def _effective_ts(self) -> float:
        if self._preview_ts is not None:
            return self._preview_ts
        return self.model.current_ts()

    # ------------------------------------------------------------------
    # 绘制
    # ------------------------------------------------------------------
    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        rect = self.rect()
        self._draw_base(painter, rect)
        painter.setClipRect(rect)

        if not self.model.has_points():
            self._draw_empty(painter, rect)
            painter.end()
            return

        self._ensure_geometry()
        pos = self.model.position_at(ts=self._effective_ts())
        self._draw_track(painter, pos)
        self._draw_alarm_markers(painter)
        self._draw_start_end(painter, pos)
        if pos is not None:
            self._draw_cursor(painter, pos)
        self._draw_scale_bar(painter, rect)
        self._draw_compass(painter, rect)
        self._draw_attribution(painter, rect)
        painter.end()

    def _draw_image_layer(self, painter: QPainter, image: QImage,
                          info: Tuple[float, float, int, int, int],
                          opacity: float) -> None:
        """按底图自身覆盖的地理范围在当前相机下绘制, 与轨迹投影严格同尺度。"""
        ilat, ilon, izoom, irw, irh = info
        cur = self._current_request_params()
        painter.save()
        painter.setOpacity(max(0.0, min(1.0, opacity)))
        if (round(ilat, 6), round(ilon, 6), int(izoom), irw, irh) == cur:
            painter.drawImage(QRectF(self.rect()), image)
        else:
            world_x, world_y = self._view_world()
            image_world = world_pixels(self._effective_zoom(izoom))
            w_px = irw * world_x / image_world
            h_px = irh * world_y / image_world
            anchor = self._project_display(ilat, ilon)
            painter.drawImage(
                QRectF(anchor.x() - w_px / 2.0, anchor.y() - h_px / 2.0, w_px, h_px),
                image)
        painter.restore()

    def _draw_base(self, painter: QPainter, rect: QRect) -> None:
        grad = QLinearGradient(0, 0, 0, max(1, rect.height()))
        grad.setColorAt(0.0, QColor("#0f2032"))
        grad.setColorAt(1.0, QColor("#111720"))
        painter.fillRect(rect, grad)
        if self._old_image is not None and self._old_info is not None:
            self._draw_image_layer(painter, self._old_image, self._old_info, 1.0)
        if self._image is not None and not self._image.isNull() and self._image_info is not None:
            self._draw_image_layer(painter, self._image, self._image_info,
                                   self._image_opacity)
        if self._image is None and self._old_image is None:
            # 夜间网格底纹
            painter.save()
            pen = QPen(QColor(96, 125, 155, 26), 1)
            painter.setPen(pen)
            step = 46
            for x in range(0, rect.width() + step, step):
                painter.drawLine(x, 0, x, rect.height())
            for y in range(0, rect.height() + step, step):
                painter.drawLine(0, y, rect.width(), y)
            painter.restore()

    def _draw_empty(self, painter: QPainter, rect: QRect) -> None:
        w, h = rect.width(), rect.height()
        card_w = min(280, max(180, w - 32))
        card_h = 92
        card = QRectF((w - card_w) / 2.0, (h - card_h) / 2.0, card_w, card_h)
        path = QPainterPath()
        path.addRoundedRect(card, 12, 12)
        painter.fillPath(path, QColor(26, 34, 45, 225))
        painter.setPen(QPen(QColor(29, 124, 242, 60), 1))
        painter.drawPath(path)

        # 简单路线图标
        icon_y = card.top() + 28
        p0 = QPointF(card.left() + 26, icon_y)
        p1 = QPointF(card.left() + 38, icon_y - 8)
        p2 = QPointF(card.left() + 50, icon_y + 4)
        pen = QPen(QColor("#4fd1c5"), 2.2, Qt.DashLine)
        pen.setDashPattern([3, 3])
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPolyline(QPolygonF([p0, p1, p2]))
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#16a34a"))
        painter.drawEllipse(p0, 4, 4)
        painter.setBrush(QColor("#e11d48"))
        painter.drawEllipse(p2, 4, 4)

        title_font = QFont()
        title_font.setPixelSize(13)
        title_font.setBold(True)
        painter.setFont(title_font)
        painter.setPen(QColor("#e6edf3"))
        painter.drawText(QRectF(card.left() + 62, card.top() + 14, card_w - 72, 24),
                         Qt.AlignLeft | Qt.AlignVCenter, "暂无有效 GPS 定位")
        sub_font = QFont()
        sub_font.setPixelSize(11)
        painter.setFont(sub_font)
        painter.setPen(QColor("#8b98a9"))
        painter.drawText(QRectF(card.left() + 16, card.top() + 50, card_w - 32, 32),
                         Qt.AlignCenter | Qt.TextWordWrap,
                         "播放含定位信息的录像后将自动绘制轨迹")

    def _draw_track(self, painter: QPainter, pos: Optional[Position]) -> None:
        pts = self._screen_pts
        if not pts:
            return
        times = self.model.times
        ts_cur = self._effective_ts()
        # 1) 缺口连接 (虚线)
        painter.setBrush(Qt.NoBrush)
        gap_pen = QPen(COLOR_GAP, 2)
        gap_pen.setStyle(Qt.DashLine)
        gap_pen.setDashPattern([5, 5])
        gap_pen.setCapStyle(Qt.FlatCap)
        painter.setPen(gap_pen)
        for p0, p1 in self._gap_pairs:
            painter.drawLine(p0, p1)

        # 2) 已采集完整轨迹 (未播放底色 + 白色描边)
        if self._run_polys:
            halo = QPen(COLOR_HALO, 7.0)
            halo.setCapStyle(Qt.RoundCap)
            halo.setJoinStyle(Qt.RoundJoin)
            painter.setPen(halo)
            for poly in self._run_polys:
                painter.drawPolyline(poly)
            base_pen = QPen(COLOR_UNPLAYED, 3.6)
            base_pen.setCapStyle(Qt.RoundCap)
            base_pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(base_pen)
            for poly in self._run_polys:
                painter.drawPolyline(poly)

        # 3) 已播放轨迹 (截至当前回放时刻)
        played_runs: List[List[QPointF]] = []
        cur_pos_screen: Optional[QPointF] = None
        if pos is not None:
            cur_pos_screen = self._project(pos.lat, pos.lon)
        for a, b in self._runs:
            line: List[QPointF] = []
            for i in range(a, b + 1):
                if times[i] <= ts_cur + 1e-6:
                    line.append(pts[i])
                else:
                    break
            last_idx = len(line) - 1
            # 若当前时刻位于该运行段的某个连续线段内部, 追加插值点
            if (pos is not None and not pos.gap and cur_pos_screen is not None
                    and a <= pos.index < b and ts_cur > times[pos.index]):
                global_idx = a + last_idx
                if global_idx == pos.index:
                    if not line or line[-1] != cur_pos_screen:
                        line.append(cur_pos_screen)
                elif global_idx < pos.index:
                    # 理论上不会发生 (times 单调), 防御处理
                    pass
            if len(line) >= 2:
                played_runs.append(line)

        if played_runs:
            halo = QPen(COLOR_HALO, 7.5)
            halo.setCapStyle(Qt.RoundCap)
            halo.setJoinStyle(Qt.RoundJoin)
            painter.setPen(halo)
            for line in played_runs:
                painter.drawPolyline(QPolygonF(line))
            pen = QPen(self.route_color, 4.2)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            for line in played_runs:
                painter.drawPolyline(QPolygonF(line))
        # 单点已播/未播由起终点与光标表达; 若当前时刻早于首点则无已播段

    def _draw_start_end(self, painter: QPainter, pos: Optional[Position]) -> None:
        pts = self._screen_pts
        if not pts:
            return
        # 起点: 绿色圆点 + 白环
        start = pts[0]
        painter.setPen(QPen(QColor(15, 32, 50, 220), 2))
        painter.setBrush(COLOR_START)
        painter.drawEllipse(start, 6, 6)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(15, 32, 50, 220))
        painter.drawEllipse(start, 2, 2)

        # 终点: 红色定位针 (只有一个点时省略, 由车辆光标表达)
        if len(pts) > 1:
            self._draw_pin(painter, pts[-1], COLOR_END, 6.5)

    @staticmethod
    def _draw_pin(painter: QPainter, anchor: QPointF, color: QColor,
                  radius: float = 7.0) -> None:
        cx = anchor.x()
        cy = anchor.y() - radius - 3.0
        painter.save()
        # 阴影
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(15, 25, 40, 45))
        painter.drawEllipse(QPointF(cx, anchor.y() - 1.0), radius * 0.75, radius * 0.28)
        # 针尖
        path = QPainterPath()
        path.moveTo(cx, anchor.y())
        path.lineTo(cx - radius * 0.62, cy + radius * 0.35)
        path.lineTo(cx + radius * 0.62, cy + radius * 0.35)
        path.closeSubpath()
        painter.setPen(QPen(QColor(255, 255, 255, 240), 1.6))
        painter.setBrush(color)
        painter.drawPath(path)
        painter.drawEllipse(QPointF(cx, cy), radius, radius)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.drawEllipse(QPointF(cx, cy), radius * 0.36, radius * 0.36)
        painter.restore()

    def _draw_alarm_markers(self, painter: QPainter) -> None:
        for alarm in self.model.alarms:
            pos = self.model.alarm_marker(alarm)
            if pos is None:
                continue
            screen = self._project(pos.lat, pos.lon)
            hovered = (self._hover_alarm is not None
                       and abs(self._hover_alarm.ts - alarm.ts) < 1e-6)
            if hovered:
                painter.save()
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(239, 68, 68, 55))
                painter.drawEllipse(screen, 15, 15)
                painter.restore()
                self._draw_pin(painter, screen, COLOR_ALARM_HOVER, 8.5)
            else:
                self._draw_pin(painter, screen, COLOR_ALARM, 7.0)
            # 报警点内画一个小感叹号
            cx = screen.x()
            cy = screen.y() - (8.5 if hovered else 7.0) - 3.0
            painter.setPen(QColor("#ffffff"))
            font = QFont()
            font.setPixelSize(9)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(QRectF(cx - 4, cy - 5, 8, 10), Qt.AlignCenter, "!")

    def _draw_cursor(self, painter: QPainter, pos: Position) -> None:
        screen = self._project(pos.lat, pos.lon)
        playing = self.model.is_playing and self._preview_ts is None
        if playing:
            r = 14.0 + self._pulse * 7.0
            alpha = int(90 * (1.0 - self._pulse))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(29, 124, 242, max(0, alpha)))
            painter.drawEllipse(screen, r, r)
        painter.save()
        painter.translate(screen)
        # 阴影
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(15, 25, 40, 55))
        painter.drawEllipse(QPointF(0, 1.6), 12.5, 12.0)
        # 圆底
        if pos.gap:
            painter.setBrush(QColor(255, 251, 235))
            painter.setPen(QPen(QColor("#f59e0b"), 2.5))
        else:
            painter.setBrush(QColor("#ffffff"))
            painter.setPen(QPen(self.route_color, 2.5))
        painter.drawEllipse(QPointF(0, 0), 11.0, 11.0)
        # 航向箭头 (0°=北, 顺时针)
        painter.rotate(pos.heading)
        arrow = QPolygonF([
            QPointF(0.0, -6.6),
            QPointF(4.6, 5.4),
            QPointF(0.0, 3.0),
            QPointF(-4.6, 5.4),
        ])
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor("#f59e0b") if pos.gap else self.route_color)
        painter.drawPolygon(arrow)
        painter.restore()

        # 速度标签 (贴近边缘时换向, 避开信息卡)
        speed_text = f"{pos.speed:.1f} km/h"
        self._draw_floating_label(painter, screen, speed_text, 16, -36)

        if pos.gap:
            self._draw_floating_label(painter, screen, "定位缺口", 16, 14,
                                      QColor(180, 90, 8), QColor("#fff7e6"))

    def _draw_floating_label(self, painter: QPainter, anchor: QPointF, text: str,
                             dx: float, dy: float,
                             fg: Optional[QColor] = None,
                             bg: Optional[QColor] = None) -> None:
        font = QFont()
        font.setPixelSize(11)
        font.setBold(True)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        lw = tw + 14
        lh = 22
        w, h = float(self.width()), float(self.height())
        candidates = [
            (anchor.x() + dx, anchor.y() + dy),
            (anchor.x() - dx - lw, anchor.y() + dy),
            (anchor.x() + dx, anchor.y() - dy - lh + 12),
            (anchor.x() - dx - lw, anchor.y() - dy - lh + 12),
        ]
        chosen: Optional[QRectF] = None
        for cx, cy in candidates:
            r = QRectF(cx, cy, lw, lh)
            if r.left() < 4 or r.top() < 4 or r.right() > w - 4 or r.bottom() > h - 4:
                continue
            if not self._avoid_rect.isNull() and r.intersects(QRectF(self._avoid_rect)):
                continue
            chosen = r
            break
        if chosen is None:
            cx = max(4.0, min(w - lw - 4.0, anchor.x() + dx))
            cy = max(4.0, min(h - lh - 4.0, anchor.y() + dy))
            chosen = QRectF(cx, cy, lw, lh)
        painter.save()
        painter.setPen(QPen(COLOR_PANEL_BORDER, 1))
        painter.setBrush(bg if bg is not None else COLOR_PANEL_BG)
        painter.drawRoundedRect(chosen, 7, 7)
        painter.setFont(font)
        painter.setPen(fg if fg is not None else COLOR_PANEL_TEXT)
        painter.drawText(chosen, Qt.AlignCenter, text)
        painter.restore()

    def _draw_scale_bar(self, painter: QPainter, rect: QRect) -> None:
        if not self.model.has_points():
            return
        rw, _rh = self._request_size()
        mpp = (meters_per_pixel(self._center_lat, self._effective_zoom())
               * rw / max(1.0, float(self.width())))
        if not math.isfinite(mpp) or mpp <= 0:
            return
        raw = 90.0 * mpp
        exp = math.floor(math.log10(max(raw, 1e-6)))
        base = raw / (10 ** exp)
        nice_base = 1.0 if base < 1.5 else (2.0 if base < 3.5 else (5.0 if base < 7.5 else 10.0))
        meters = nice_base * (10 ** exp)
        px = meters / mpp
        px = max(28.0, min(150.0, px))
        label = f"{meters / 1000.0:g} km" if meters >= 1000 else f"{meters:g} m"
        x0 = 12.0
        y0 = rect.height() - 16.0
        font = QFont()
        font.setPixelSize(10)
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(label)
        box = QRectF(x0 - 6, y0 - 24, max(px, tw) + 20, 26)
        painter.save()
        painter.setPen(QPen(QColor(15, 45, 80, 28), 1))
        painter.setBrush(QColor(255, 255, 255, 205))
        painter.drawRoundedRect(box, 6, 6)
        pen = QPen(QColor("#25435f"), 1.6)
        painter.setPen(pen)
        painter.drawLine(QPointF(x0, y0 - 6), QPointF(x0 + px, y0 - 6))
        painter.drawLine(QPointF(x0, y0 - 10), QPointF(x0, y0 - 2))
        painter.drawLine(QPointF(x0 + px, y0 - 10), QPointF(x0 + px, y0 - 2))
        painter.setPen(QColor("#25435f"))
        painter.drawText(QRectF(x0, y0 - 24, px, 14), Qt.AlignCenter, label)
        painter.restore()

    def _draw_compass(self, painter: QPainter, rect: QRect) -> None:
        if not self.model.has_points():
            return
        cx = rect.width() - 26.0
        cy = 26.0
        painter.save()
        painter.setPen(QPen(QColor(15, 45, 80, 26), 1))
        painter.setBrush(QColor(255, 255, 255, 205))
        painter.drawEllipse(QPointF(cx, cy), 16, 16)
        arrow = QPolygonF([
            QPointF(cx, cy - 10),
            QPointF(cx + 4.3, cy + 2),
            QPointF(cx, cy - 1),
            QPointF(cx - 4.3, cy + 2),
        ])
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.route_color)
        painter.drawPolygon(arrow)
        font = QFont()
        font.setPixelSize(8)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor("#25435f"))
        painter.drawText(QRectF(cx - 8, cy + 1, 16, 11), Qt.AlignCenter, "N")
        painter.restore()

    def _draw_attribution(self, painter: QPainter, rect: QRect) -> None:
        font = QFont()
        font.setPixelSize(10)
        painter.setFont(font)
        fm = QFontMetrics(font)
        if self._image is not None:
            text = f"© {MAP_NAMES[self.provider]}地图"
            tw = fm.horizontalAdvance(text)
            box = QRectF(rect.width() - tw - 20, rect.height() - 26, tw + 14, 18)
            painter.save()
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 195))
            painter.drawRoundedRect(box, 4, 4)
            painter.setPen(QColor("#3d5871"))
            painter.drawText(box, Qt.AlignCenter, text)
            painter.restore()
            return
        if not self._error_message or not self.model.has_points():
            return
        text = self._error_message + " · 仅显示轨迹"
        tw = fm.horizontalAdvance(text)
        box = QRectF(rect.width() - tw - 26, rect.height() - 28, tw + 18, 20)
        painter.save()
        painter.setPen(QPen(QColor(180, 100, 10, 70), 1))
        painter.setBrush(QColor(255, 248, 230, 230))
        painter.drawRoundedRect(box, 5, 5)
        painter.setPen(QColor("#8a4b08"))
        painter.drawText(box, Qt.AlignCenter, text)
        painter.restore()

    # ------------------------------------------------------------------
    # 报警点命中与交互
    # ------------------------------------------------------------------
    def _alarms_with_screen(self) -> List[Tuple[AlarmMark, QPointF]]:
        result: List[Tuple[AlarmMark, QPointF]] = []
        for alarm in self.model.alarms:
            pos = self.model.alarm_marker(alarm)
            if pos is None:
                continue
            result.append((alarm, self._project(pos.lat, pos.lon)))
        return result

    def _alarm_hit(self, point: QPointF) -> Optional[AlarmMark]:
        for alarm, screen in reversed(self._alarms_with_screen()):
            if math.hypot(screen.x() - point.x(), screen.y() - point.y()) <= 14.0:
                return alarm
        return None

    def _alarm_tooltip(self, alarm: AlarmMark) -> str:
        text = f"报警点  {_fmt_ts(alarm.ts)}"
        if alarm.label:
            text += f"\n{alarm.label}"
        text += "\n点击定位到该报警时刻"
        return text

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.setFocus()
            pos = event.position()
            self._press_pos = QPointF(pos)
            self._last_mouse = QPointF(pos)
            self._panning = False
            hit = self._alarm_hit(pos)
            self._pressed_alarm = hit
            if hit is not None:
                self.setCursor(Qt.PointingHandCursor)
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if (event.buttons() & Qt.LeftButton) and self._press_pos is not None:
            if not self._panning:
                delta = pos - self._press_pos
                if abs(delta.x()) + abs(delta.y()) > 3.0:
                    self._panning = True
                    self._pressed_alarm = None
                    self.setCursor(Qt.ClosedHandCursor)
            if self._panning and self._last_mouse is not None:
                dx = pos.x() - self._last_mouse.x()
                dy = pos.y() - self._last_mouse.y()
                self._last_mouse = QPointF(pos)
                self._pan_by(dx, dy)
            return
        # 悬停报警点
        hit = self._alarm_hit(pos)
        prev = self._hover_alarm
        self._hover_alarm = hit
        if hit is not None:
            self.setCursor(Qt.PointingHandCursor)
            QToolTip.showText(event.globalPosition().toPoint(),
                              self._alarm_tooltip(hit), self)
        elif prev is not None:
            self.setCursor(Qt.OpenHandCursor)
            QToolTip.hideText()
        if prev is not hit:
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            pos = event.position()
            if self._panning:
                self._panning = False
                self._auto_fit = False
                self.setCursor(Qt.OpenHandCursor)
                self._schedule_request()
            elif self._pressed_alarm is not None:
                hit = self._alarm_hit(pos)
                if hit is not None and abs(hit.ts - self._pressed_alarm.ts) < 1e-6:
                    self.alarmClicked.emit(hit.ts)
            self._pressed_alarm = None
            self._press_pos = None
            self._last_mouse = None
            self.setCursor(Qt.PointingHandCursor if self._hover_alarm is not None
                           else Qt.OpenHandCursor)
            return
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_alarm is not None:
            self._hover_alarm = None
            self.update()
        QToolTip.hideText()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:
        if not self.model.has_points():
            return
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.pixelDelta().y()
        if delta == 0:
            return
        step = 1 if delta > 0 else -1
        new_zoom = max(MIN_ZOOM, min(MAX_ZOOM, self._zoom + step))
        # MAX_ZOOM 为高德静态图实际生效的上限 (更高请求会被服务端截断)
        if new_zoom == self._zoom:
            event.accept()
            return
        pos = event.position()
        geo_lat, geo_lon = self._unproject(pos.x(), pos.y())
        self._zoom = new_zoom
        gx, gy = project_to_norm(geo_lat, geo_lon)
        world_x, world_y = self._view_world()
        cx = gx - (pos.x() - self.width() / 2.0) / world_x
        cy = gy - (pos.y() - self.height() / 2.0) / world_y
        lat, lon = unproject_from_norm(cx, cy)
        self._set_center(lat, lon)
        self._auto_fit = False
        self._invalidate_geometry()
        self._schedule_request()
        self.update()
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.fit_to_track()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _pan_by(self, dx: float, dy: float) -> None:
        world_x, world_y = self._view_world()
        cx, cy = project_to_norm(self._center_lat, self._center_lon)
        cx -= dx / world_x
        cy -= dy / world_y
        lat, lon = unproject_from_norm(cx, cy)
        self._set_center(lat, lon)
        self._invalidate_geometry()
        self._schedule_request()
        self.update()

    # ------------------------------------------------------------------
    # 尺寸与显示事件
    # ------------------------------------------------------------------
    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._invalidate_geometry()
        if self.model.has_points() and self._auto_fit:
            self.fit_to_track()
        else:
            self._schedule_request()
            self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not getattr(self, '_ready', False):
            return
        self.refresh_config()
        if self.model.has_points():
            if self._auto_fit:
                # 隐藏期间尺寸或轨迹可能已变化, 显示时按当前尺寸重新适配并请求底图
                self.fit_to_track()
            else:
                self._schedule_request()
        self._sync_timer()

    def hideEvent(self, event) -> None:
        if getattr(self, '_ready', False):
            self._anim_timer.stop()
            self._cancel_request()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:
        if getattr(self, '_ready', False):
            self._anim_timer.stop()
            self._cancel_request()
        super().closeEvent(event)

    def shutdown(self) -> None:
        if getattr(self, '_ready', False):
            self._anim_timer.stop()
            self._fade.stop()
        self._old_image = None
        self._old_info = None
        self._cancel_request()
