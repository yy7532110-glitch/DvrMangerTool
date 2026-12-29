"""高德、百度和 Google 静态地图客户端。

只请求底图图片, 轨迹、节点与控件全部由 Qt 原生绘制。特性:
  - WGS84 -> GCJ-02 坐标纠偏 (可按设置关闭);
  - 内存 + 磁盘两级缓存, 缓存键为参数的 SHA1, 不保存密钥或完整请求 URL;
  - 错误分类为未配置密钥 / 密钥或配额 / 网络不可用, 不回显密钥。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Optional, Tuple

from PySide6.QtCore import QObject, QStandardPaths, QTimer, QUrl, QUrlQuery
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from ..config import MAP_NAMES

TILE_SIZE = 256
MIN_ZOOM = 3
# 高德静态图实测 (scale=2): 请求 zoom 17/18 与 16 返回的图片逐字节相同, 16 即实际上限
MAX_ZOOM = 16
# 高德静态图实测 (scale=2): 图片覆盖范围相当于标准 256px 瓦片 zoom+1 级,
# 即屏幕世界像素 = world_pixels(zoom + EFFECTIVE_ZOOM_OFFSET)
EFFECTIVE_ZOOM_OFFSET = 1
MAX_LAT = 85.05112878
STATIC_MAP_URL = "https://restapi.amap.com/v3/staticmap"
MAX_LOGICAL_SIZE_SCALE2 = 512
MAX_LOGICAL_SIZE_SCALE1 = 1024
MEMORY_CACHE_LIMIT = 24

Callback = Callable[[str, Optional[QImage], str, str], None]


# ---------------------------------------------------------------------------
# 坐标转换
# ---------------------------------------------------------------------------
_GCJ_A = 6378245.0
_GCJ_EE = 0.00669342162296594323


def _out_of_china(lat: float, lon: float) -> bool:
    return not (72.004 <= lon <= 137.8347 and 0.8293 <= lat <= 55.8271)


def _transform_lat(x: float, y: float) -> float:
    ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(y * math.pi) + 40.0 * math.sin(y / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (160.0 * math.sin(y / 12.0 * math.pi) + 320.0 * math.sin(y * math.pi / 30.0)) * 2.0 / 3.0
    return ret


def _transform_lon(x: float, y: float) -> float:
    ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * math.sqrt(abs(x))
    ret += (20.0 * math.sin(6.0 * x * math.pi) + 20.0 * math.sin(2.0 * x * math.pi)) * 2.0 / 3.0
    ret += (20.0 * math.sin(x * math.pi) + 40.0 * math.sin(x / 3.0 * math.pi)) * 2.0 / 3.0
    ret += (150.0 * math.sin(x / 12.0 * math.pi) + 300.0 * math.sin(x / 30.0 * math.pi)) * 2.0 / 3.0
    return ret


def wgs84_to_gcj02(lat: float, lon: float) -> Tuple[float, float]:
    """WGS84 经纬度 -> GCJ-02 (境外坐标原样返回)。返回 (lat, lon)。"""
    if _out_of_china(lat, lon):
        return lat, lon
    dlat = _transform_lat(lon - 105.0, lat - 35.0)
    dlon = _transform_lon(lon - 105.0, lat - 35.0)
    radlat = math.radians(lat)
    magic = math.sin(radlat)
    magic = 1.0 - _GCJ_EE * magic * magic
    sqrtmagic = math.sqrt(magic)
    dlat = (dlat * 180.0) / ((_GCJ_A * (1.0 - _GCJ_EE)) / (magic * sqrtmagic) * math.pi)
    dlon = (dlon * 180.0) / (_GCJ_A / sqrtmagic * math.cos(radlat) * math.pi)
    return lat + dlat, lon + dlon


def display_latlon(lat: float, lon: float, adjust: bool) -> Tuple[float, float]:
    """按纠偏开关返回显示用 (lat, lon)。"""
    return wgs84_to_gcj02(lat, lon) if adjust else (lat, lon)


# ---------------------------------------------------------------------------
# Web Mercator 投影
# ---------------------------------------------------------------------------
def project_to_norm(lat: float, lon: float) -> Tuple[float, float]:
    """经纬度 -> 归一化墨卡托坐标 (x∈[0,1], y∈[0,1], 北小南大)。"""
    lat = max(-MAX_LAT, min(MAX_LAT, lat))
    nx = (lon + 180.0) / 360.0
    s = math.sin(math.radians(lat))
    ny = 0.5 - math.log((1.0 + s) / (1.0 - s)) / (4.0 * math.pi)
    return nx, ny


def unproject_from_norm(nx: float, ny: float) -> Tuple[float, float]:
    """归一化墨卡托坐标 -> (lat, lon)。"""
    lon = nx * 360.0 - 180.0
    n = math.pi * (1.0 - 2.0 * ny)
    lat = math.degrees(math.atan(math.sinh(n)))
    return max(-MAX_LAT, min(MAX_LAT, lat)), lon


def world_pixels(zoom: float) -> float:
    return TILE_SIZE * (2.0 ** float(zoom))


def meters_per_pixel(lat: float, zoom: float) -> float:
    return 156543.03392 * math.cos(math.radians(max(-MAX_LAT, min(MAX_LAT, lat)))) / (2.0 ** zoom)


# ---------------------------------------------------------------------------
# 静态底图客户端
# ---------------------------------------------------------------------------
def _default_cache_dir() -> Path:
    base = ""
    try:
        base = QStandardPaths.writableLocation(QStandardPaths.CacheLocation)
    except Exception:
        base = ""
    if not base:
        base = os.path.join(tempfile.gettempdir(), "DvrMangerTool")
    return Path(base) / "amap_static"


def static_url(provider, lat, lon, zoom, width, height, scale, key):
    """Use a fixed endpoint and the coordinate order required by each service."""
    if provider == "amap":
        url = QUrl(STATIC_MAP_URL)
        params = dict(location=f"{lon:.6f},{lat:.6f}", zoom=zoom,
                      size=f"{width}*{height}", scale=scale, key=key)
    elif provider == "baidu":
        url = QUrl("https://api.map.baidu.com/staticimage/v2")
        params = dict(center=f"{lon:.6f},{lat:.6f}", coordtype="gcj02ll",
                      width=width, height=height, scale=scale, zoom=zoom, ak=key)
    elif provider == "google":
        url = QUrl("https://maps.googleapis.com/maps/api/staticmap")
        params = dict(center=f"{lat:.6f},{lon:.6f}", size=f"{width}x{height}",
                      zoom=zoom, scale=scale, key=key)
    else:
        raise ValueError("未知地图服务")
    query = QUrlQuery()
    for name, value in params.items():
        query.addQueryItem(name, str(value))
    url.setQuery(query)
    return url


class AmapStaticClient(QObject):
    """高德静态地图请求与缓存。

    callback 签名: callback(token, image|None, error_kind, message)
    error_kind ∈ {"", "no_key", "auth", "quota", "network", "unknown"}
    无论缓存命中还是未配置密钥, 回调都经事件队列异步触发, 避免在 request()
    调用栈内重入。
    """

    def __init__(self, parent=None, cache_dir: Optional[str] = None, *, provider="amap") -> None:
        super().__init__(parent)
        self.provider = provider
        self._manager = QNetworkAccessManager(self)
        self._callbacks = {}
        self._replies = {}
        self._seq = 0
        self._mem: "OrderedDict[str, QImage]" = OrderedDict()
        self._cache_dir = Path(cache_dir) if cache_dir else _default_cache_dir()
        self._disk_checked = set()

    # ---- 对外接口 ------------------------------------------------------
    def request(self, center_lat: float, center_lon: float, zoom: int,
                width: int, height: int, scale: int = 2, key: str = "",
                callback: Optional[Callback] = None) -> str:
        self._seq += 1
        token = f"map{self._seq}"
        if callback is not None:
            self._callbacks[token] = callback
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, int(round(zoom))))
        if scale not in (1, 2):
            scale = 2
        cap = MAX_LOGICAL_SIZE_SCALE2 if scale == 2 else MAX_LOGICAL_SIZE_SCALE1
        width = max(64, min(cap, int(width)))
        height = max(64, min(cap, int(height)))
        key = (key or "").strip()
        if not key:
            self._later(token, None, "no_key", f"未配置{MAP_NAMES[self.provider]}地图密钥")
            return token
        if not (math.isfinite(center_lat) and math.isfinite(center_lon)):
            self._later(token, None, "unknown", "地图中心无效")
            return token
        cache_key = self._cache_key(center_lat, center_lon, zoom, width, height, scale)
        # A cached tile obtained with another credential must not mask a key change.
        cache_key = hashlib.sha256((self.provider + key + cache_key).encode()).hexdigest()
        if self.provider != "amap":
            self._start_reply(token, center_lat, center_lon, zoom, width, height, scale,
                              key, cache_key)
            return token
        img = self._mem_get(cache_key)
        if img is not None:
            self._later(token, img, "", "")
            return token
        disk = self._disk_get(cache_key)
        if disk is not None:
            self._mem_put(cache_key, disk)
            self._later(token, disk, "", "")
            return token
        self._start_reply(token, center_lat, center_lon, zoom, width, height, scale,
                          key, cache_key)
        return token

    def cancel(self, token: Optional[str]) -> None:
        if not token:
            return
        self._callbacks.pop(token, None)
        reply = self._replies.pop(token, None)
        if reply is not None:
            try:
                reply.abort()
            except RuntimeError:
                pass
            reply.deleteLater()

    def shutdown(self) -> None:
        for token in list(self._callbacks):
            self.cancel(token)

    # ---- 缓存 ----------------------------------------------------------
    @staticmethod
    def _cache_key(lat: float, lon: float, zoom: int, width: int, height: int,
                   scale: int) -> str:
        raw = json.dumps([round(lat, 6), round(lon, 6), zoom, width, height, scale],
                         separators=(",", ":"))
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def _mem_get(self, key: str) -> Optional[QImage]:
        img = self._mem.get(key)
        if img is not None:
            self._mem.move_to_end(key)
        return img

    def _mem_put(self, key: str, img: QImage) -> None:
        self._mem[key] = img
        self._mem.move_to_end(key)
        while len(self._mem) > MEMORY_CACHE_LIMIT:
            self._mem.popitem(last=False)

    def _disk_path(self, key: str) -> Path:
        return self._cache_dir / f"{key}.img"

    def _disk_get(self, key: str) -> Optional[QImage]:
        path = self._disk_path(key)
        try:
            if not path.is_file():
                return None
            data = path.read_bytes()
        except OSError:
            return None
        img = QImage.fromData(data)
        return img if not img.isNull() else None

    def _disk_put(self, key: str, data: bytes) -> None:
        try:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            path = self._disk_path(key)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        except OSError:
            pass

    # ---- 网络 ----------------------------------------------------------
    def _later(self, token: str, image: Optional[QImage], kind: str, message: str) -> None:
        QTimer.singleShot(0, lambda: self._emit(token, image, kind, message))

    def _emit(self, token: str, image: Optional[QImage], kind: str, message: str) -> None:
        cb = self._callbacks.pop(token, None)
        if cb is not None:
            cb(token, image, kind, message)

    def _start_reply(self, token: str, lat: float, lon: float, zoom: int,
                     width: int, height: int, scale: int, key: str,
                     cache_key: str) -> None:
        url = static_url(self.provider, lat, lon, zoom, width, height, scale, key)
        req = QNetworkRequest(url)
        req.setTransferTimeout(12000)
        req.setAttribute(QNetworkRequest.RedirectPolicyAttribute,
                         QNetworkRequest.RedirectPolicy.SameOriginRedirectPolicy)
        req.setHeader(QNetworkRequest.UserAgentHeader, "DvrMangerTool-Trajectory")
        reply = self._manager.get(req)
        self._replies[token] = reply
        reply.finished.connect(lambda: self._on_reply(token, reply, cache_key))

    def _on_reply(self, token: str, reply: QNetworkReply, cache_key: str) -> None:
        if token not in self._callbacks:
            # 已取消
            self._replies.pop(token, None)
            reply.deleteLater()
            return
        self._replies.pop(token, None)
        try:
            err = reply.error()
            data = bytes(reply.readAll())
            http_status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
        except RuntimeError:
            reply.deleteLater()
            return
        reply.deleteLater()
        if http_status in (401, 403):
            self._emit(token, None, "auth", f"{MAP_NAMES[self.provider]}密钥无效或服务未授权")
            return
        if http_status == 429:
            self._emit(token, None, "quota", "地图请求超出配额或频率限制")
            return
        if err != QNetworkReply.NetworkError.NoError or (http_status and int(http_status) >= 400):
            self._emit(token, None, "network", "网络不可用，无法加载底图")
            return
        # 高德错误时返回 JSON 文本; 成功时返回图片二进制
        stripped = data.lstrip()
        if stripped[:1] == b"{":
            kind, msg = self._classify_json_error(data)
            self._emit(token, None, kind, msg)
            return
        img = QImage.fromData(data)
        if img.isNull():
            self._emit(token, None, "unknown", "底图数据无法解析")
            return
        if self.provider == "amap":
            self._disk_put(cache_key, data)
            self._mem_put(cache_key, img)
        self._emit(token, img, "", "")

    @staticmethod
    def _classify_json_error(data: bytes) -> Tuple[str, str]:
        try:
            obj = json.loads(data.decode("utf-8", "ignore"))
        except (ValueError, UnicodeDecodeError):
            return "unknown", "底图加载失败"
        if not isinstance(obj, dict):
            return "unknown", "底图加载失败"
        status = str(obj.get("status", ""))
        info = str(obj.get("info", "")).upper()
        if status in ("101", "102", "200", "201", "202", "210", "211", "220", "240"):
            return "auth", "地图密钥无效或无权限"
        if status in ("4", "302", "401", "402"):
            return "quota", "地图请求超出配额或频率限制"
        if status == "1":
            return "", ""
        if any(w in info for w in ("KEY", "USER", "SIGN", "SECURITY", "DOMAIN", "PERMISSION", "PRIVILEGE")):
            return "auth", "地图密钥无效或无权限"
        if any(w in info for w in ("OVER_LIMIT", "QUOTA", "QPS", "LIMIT", "EXCEED")):
            return "quota", "地图请求超出配额或频率限制"
        return "unknown", "底图加载失败"


_clients: dict[str, AmapStaticClient] = {}


def get_default_client(provider="amap") -> AmapStaticClient:
    if provider not in _clients:
        from PySide6.QtWidgets import QApplication
        _clients[provider] = AmapStaticClient(QApplication.instance(), provider=provider)
    return _clients[provider]
