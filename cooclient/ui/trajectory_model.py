"""轨迹回放数据模型。

只保存轨迹采样点、报警点和录像播放器推入的时间基准，不持有定时器，
也不自行切换播放状态。当前回放时间 (wall_ts) 是轨迹进度的唯一来源：
视图在两次进度回调之间按单调时钟 × 倍速做有限外推，每次回调重新校准。
"""

from __future__ import annotations

import math
import time
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from typing import List, Optional, Tuple

from PySide6.QtCore import QObject, Signal


GAP_SECONDS = 30.0          # 相邻采样间隔超过该值视为定位缺口
MARK_SNAP_SECONDS = 5.0     # 报警点吸附到邻近 GPS 点的最大时间差
EXTRAPOLATE_CAP = 2.5       # 进度回调丢失时最多外推的墙钟秒数
DEDUP_EPS = 1e-3            # 时间戳去重容差


@dataclass(frozen=True)
class TrackPoint:
    ts: float
    lat: float
    lon: float
    speed: float = 0.0      # km/h
    heading: float = 0.0    # 度, 0=北, 顺时针
    altitude: int = 0
    satellites: int = 0


@dataclass(frozen=True)
class Position:
    ts: float
    lat: float
    lon: float
    speed: float
    heading: float
    altitude: int
    satellites: int
    distance_m: float       # 从轨迹起点累计里程
    gap: bool               # 当前时刻位于定位缺口内, 停留在前一个采样点
    index: int              # 所在采样点或插值前一个采样点的下标


@dataclass(frozen=True)
class AlarmMark:
    ts: float
    marker_ts: Optional[float]
    label: str = ""


def _record_key(record) -> Optional[Tuple]:
    if record is None:
        return None
    return (
        getattr(record, "record_id", None),
        getattr(record, "chn", None),
        getattr(record, "start_time", None),
        getattr(record, "end_time", None),
    )


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """两点球面距离 (米)。"""
    r = 6371000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def lerp_angle(a: float, b: float, f: float) -> float:
    """按最短角度差插值航向。"""
    delta = (b - a + 180.0) % 360.0 - 180.0
    return (a + delta * f) % 360.0


class TrajectoryModel(QObject):
    """单通道轨迹数据与录像驱动的播放状态。"""

    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.record = None
        self._points: List[TrackPoint] = []
        self._times: List[float] = []
        self._cum: List[float] = []
        self._alarms: List[AlarmMark] = []
        self._revision = 0
        self.state = "stopped"
        self.speed = 1.0
        self.wall_ts = 0.0
        self.elapsed = 0
        self.total = 0
        self._anchor = time.monotonic()

    # ---- 记录与数据 ----------------------------------------------------
    def set_record(self, record) -> None:
        """切换到新记录时清空轨迹; 同一条记录保留已采集点。"""
        key = _record_key(record)
        if key != _record_key(self.record):
            self.record = record
            self._points = []
            self._times = []
            self._cum = []
            self._alarms = []
            self.wall_ts = 0.0
            self.elapsed = 0
            self.total = int(getattr(record, "duration", 0) or 0) if record else 0
            self.state = "stopped"
            self._anchor = time.monotonic()
            self._revision += 1
            self.changed.emit()
        elif record is not None:
            self.record = record
            self.total = int(getattr(record, "duration", self.total) or self.total)
            self.changed.emit()

    def clear(self) -> None:
        self._points = []
        self._times = []
        self._cum = []
        self._alarms = []
        self.wall_ts = 0.0
        self.elapsed = 0
        self.state = "stopped"
        self._revision += 1
        self.changed.emit()

    @property
    def revision(self) -> int:
        return self._revision

    @property
    def points(self) -> Tuple[TrackPoint, ...]:
        return tuple(self._points)

    @property
    def times(self) -> Tuple[float, ...]:
        return tuple(self._times)

    @property
    def cumulative_m(self) -> Tuple[float, ...]:
        return tuple(self._cum)

    def has_points(self) -> bool:
        return bool(self._points)

    def add_point(self, stamp: float, fix) -> bool:
        """加入一个 GPS 定位 (fix 需有 latitude/longitude/speed/heading/altitude/satellites)。"""
        try:
            ts = float(stamp)
            lat = float(fix.latitude)
            lon = float(fix.longitude)
        except (TypeError, ValueError, AttributeError):
            return False
        if not (math.isfinite(ts) and math.isfinite(lat) and math.isfinite(lon)):
            return False
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return False
        point = TrackPoint(
            ts=ts, lat=lat, lon=lon,
            speed=float(getattr(fix, "speed", 0.0) or 0.0),
            heading=float(getattr(fix, "heading", 0.0) or 0.0),
            altitude=int(getattr(fix, "altitude", 0) or 0),
            satellites=int(getattr(fix, "satellites", 0) or 0),
        )
        pos = bisect_left(self._times, ts)
        if pos < len(self._times) and abs(self._times[pos] - ts) <= DEDUP_EPS:
            self._points[pos] = point
            self._times[pos] = ts
        else:
            self._points.insert(pos, point)
            self._times.insert(pos, ts)
            self._cum.insert(pos, 0.0)
        self._rebuild_cumulative(pos)
        self._revision += 1
        self.changed.emit()
        return True

    def _rebuild_cumulative(self, start: int) -> None:
        n = len(self._points)
        for i in range(max(0, start), n):
            if i == 0:
                self._cum[i] = 0.0
            else:
                p, q = self._points[i - 1], self._points[i]
                self._cum[i] = self._cum[i - 1] + haversine_m(p.lat, p.lon, q.lat, q.lon)

    @property
    def total_distance_m(self) -> float:
        return self._cum[-1] if self._cum else 0.0

    @property
    def span_seconds(self) -> float:
        if len(self._times) >= 2:
            return max(0.0, self._times[-1] - self._times[0])
        return 0.0

    # ---- 报警点 --------------------------------------------------------
    def add_alarm(self, alarm_ts: float, label: str = "",
                  marker_ts: Optional[float] = None) -> None:
        ts = float(alarm_ts)
        if not math.isfinite(ts):
            return
        # 相同时间戳报警合并; 保留最近一次传入的标签/吸附点
        for i, old in enumerate(self._alarms):
            if abs(old.ts - ts) <= 0.5:
                m_ts = marker_ts if marker_ts is not None else old.marker_ts
                self._alarms[i] = AlarmMark(ts, m_ts, label or old.label)
                self.changed.emit()
                return
        if marker_ts is None:
            near = self._nearest_point_ts(ts, MARK_SNAP_SECONDS)
            marker_ts = near
        self._alarms.append(AlarmMark(ts, marker_ts, label))
        self._alarms.sort(key=lambda a: a.ts)
        self.changed.emit()

    def _nearest_point_ts(self, ts: float, max_gap: float) -> Optional[float]:
        if not self._times:
            return None
        pos = bisect_left(self._times, ts)
        candidates = []
        if pos < len(self._times):
            candidates.append(self._times[pos])
        if pos > 0:
            candidates.append(self._times[pos - 1])
        if not candidates:
            return None
        best = min(candidates, key=lambda t: abs(t - ts))
        return best if abs(best - ts) <= max_gap else None

    @property
    def alarms(self) -> Tuple[AlarmMark, ...]:
        return tuple(self._alarms)

    @property
    def alarm_times(self) -> Tuple[float, ...]:
        return tuple(a.ts for a in self._alarms)

    def alarm_marker(self, alarm: AlarmMark) -> Optional[Position]:
        """报警点在轨迹上的吸附位置 (无吸附点时按报警时刻重新查找 5 秒内定位)。"""
        if not self._points:
            return None
        target = alarm.marker_ts if alarm.marker_ts is not None else alarm.ts
        nearest = self._nearest_point_ts(target, MARK_SNAP_SECONDS)
        if nearest is None:
            return None
        return self.position_at(nearest)

    def prev_alarm(self, ts: float) -> Optional[float]:
        before = [t for t in self.alarm_times if t < ts - 0.05]
        return max(before) if before else None

    def next_alarm(self, ts: float) -> Optional[float]:
        after = [t for t in self.alarm_times if t > ts + 0.05]
        return min(after) if after else None

    # ---- 录像驱动的播放状态 --------------------------------------------
    @property
    def is_playing(self) -> bool:
        return self.state == "playing"

    def _record_duration(self) -> int:
        if self.total > 0:
            return self.total
        return int(getattr(self.record, "duration", 0) or 0) if self.record else 0

    def _sync_elapsed(self, ts: Optional[float] = None) -> None:
        if self.record is None:
            return
        start = float(getattr(self.record, "start_time", 0) or 0)
        if start <= 0:
            return
        t = self.current_ts() if ts is None else ts
        if t > 0:
            self.elapsed = max(0, int(round(t - start)))

    def set_progress(self, wall_ts, elapsed=None, total=None) -> None:
        now = time.monotonic()
        if wall_ts is not None and float(wall_ts) > 0:
            self.wall_ts = float(wall_ts)
        elif wall_ts is not None and self.record is not None and elapsed is not None:
            start = float(getattr(self.record, "start_time", 0) or 0)
            if start > 0:
                self.wall_ts = start + float(elapsed)
        self._anchor = now
        if total is not None:
            try:
                self.total = max(0, int(total))
            except (TypeError, ValueError):
                pass
        if elapsed is not None:
            try:
                self.elapsed = max(0, int(elapsed))
            except (TypeError, ValueError):
                pass
        else:
            self._sync_elapsed()
        self.changed.emit()

    def set_playback_state(self, state: str) -> None:
        if state not in ("playing", "paused", "stopped"):
            state = "paused"
        now = time.monotonic()
        if state != "playing" and self.state == "playing":
            frozen = self._extrapolated(now)
            if self.wall_ts > 0:
                self.wall_ts = frozen
            self._sync_elapsed(frozen if self.wall_ts > 0 else None)
        self.state = state
        self._anchor = now
        self.changed.emit()

    def set_speed(self, speed: float) -> None:
        try:
            sp = float(speed)
        except (TypeError, ValueError):
            return
        if not math.isfinite(sp) or sp <= 0:
            return
        sp = max(0.25, min(sp, 16.0))
        if self.state == "playing" and self.wall_ts > 0:
            now = time.monotonic()
            self.wall_ts = self._extrapolated(now)
            self._sync_elapsed()
            self._anchor = now
        self.speed = sp
        self.changed.emit()

    def _extrapolated(self, now: float) -> float:
        if self.wall_ts <= 0 or self.state != "playing":
            return self.wall_ts
        dt = max(0.0, min(now - self._anchor, EXTRAPOLATE_CAP))
        advance = min(dt * self.speed, max(3.0, 2.0 * self.speed))
        t = self.wall_ts + advance
        if self.record is not None:
            end = float(getattr(self.record, "end_time", 0) or 0)
            start = float(getattr(self.record, "start_time", 0) or 0)
            if end > start:
                t = min(t, end)
        return t

    def current_ts(self, now: Optional[float] = None) -> float:
        """当前轨迹回放时刻。没有进度信息时退回最新采样点时间。"""
        if self.wall_ts <= 0:
            return self._times[-1] if self._times else 0.0
        if now is None:
            now = time.monotonic()
        return self._extrapolated(now)

    def progress_ratio(self, now: Optional[float] = None) -> float:
        if self.record is not None and self.wall_ts > 0:
            start = float(getattr(self.record, "start_time", 0) or 0)
            dur = self._record_duration()
            if dur > 0 and start > 0:
                return max(0.0, min(1.0, (self.current_ts(now) - start) / dur))
        dur = self._record_duration()
        if dur > 0 and self.elapsed > 0:
            return max(0.0, min(1.0, self.elapsed / dur))
        return 0.0

    def progress_seconds(self, now: Optional[float] = None) -> float:
        if self.record is not None and self.wall_ts > 0:
            start = float(getattr(self.record, "start_time", 0) or 0)
            if start > 0:
                return max(0.0, self.current_ts(now) - start)
        return float(max(0, self.elapsed))

    # ---- 位置查询 ------------------------------------------------------
    def position_at(self, ts: Optional[float] = None,
                    now: Optional[float] = None) -> Optional[Position]:
        """求 ts 时刻的轨迹位置; ts 省略时按当前录像进度外推。

        落在超过 GAP_SECONDS 的采样缺口或超出末采样点时, 返回缺口前采样点
        并标记 gap=True, 不跨缺口插值。
        """
        if not self._points:
            return None
        if ts is None:
            ts = self.current_ts(now)
        if ts < self._times[0] - 0.5:
            return None
        idx = bisect_right(self._times, ts) - 1
        if idx < 0:
            return None
        idx = min(idx, len(self._points) - 1)
        p = self._points[idx]
        if idx >= len(self._points) - 1:
            gap = (ts - p.ts) > GAP_SECONDS
            return Position(ts, p.lat, p.lon, p.speed, p.heading, p.altitude,
                            p.satellites, self._cum[idx], gap, idx)
        q = self._points[idx + 1]
        dt = q.ts - p.ts
        if dt > 0 and dt <= GAP_SECONDS and ts > p.ts:
            f = max(0.0, min(1.0, (ts - p.ts) / dt))
            lat = p.lat + (q.lat - p.lat) * f
            lon = p.lon + (q.lon - p.lon) * f
            dist = self._cum[idx] + (self._cum[idx + 1] - self._cum[idx]) * f
            return Position(
                ts, lat, lon,
                p.speed + (q.speed - p.speed) * f,
                lerp_angle(p.heading, q.heading, f),
                p.altitude,
                min(p.satellites, q.satellites),
                dist, False, idx,
            )
        # 恰在采样点、时间重合, 或落在缺口里
        gap = (ts - p.ts) > max(0.25, GAP_SECONDS if dt > GAP_SECONDS else 0.25) \
            and dt > GAP_SECONDS
        if abs(ts - p.ts) <= 0.25:
            gap = False
        return Position(ts, p.lat, p.lon, p.speed, p.heading, p.altitude,
                        p.satellites, self._cum[idx], gap, idx)
