"""客户端参数配置 (持久化)。

通过 QSettings 持久保存用户在「参数配置」对话框中设置的值，
跨进程重启仍然有效。配置项覆盖:
  - device_port   设备命令端口 (默认 5677)
  - web_port      设备 Web 管理端口 (默认 80)
  - web_path      设备 Web 入口路径 (默认 /login.html)
  - default_stream 默认码流 0=主码流 1=子码流
  - startup_layout 启动时分格数
  - snapshot_dir  抓拍图片保存目录
  - record_dir    录像文件保存目录
  - ffmpeg_path    ffmpeg 可执行文件路径 (为空则用自动探测)
  - amap_key      高德静态地图 Web 服务密钥
  - amap_adjust_gcj02 是否将设备 WGS84 轨迹纠偏为 GCJ-02
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QSettings

# Included by PyInstaller when the release build has local deployment settings.
try:
    from _dvr_amap_default import AMAP_KEY as DEFAULT_AMAP_KEY
except ImportError:
    DEFAULT_AMAP_KEY = ""


# 设备 Web 管理端口默认值 (车载 DVR 通常内嵌 http 服务)
DEFAULT_WEB_PORT = 80
DEFAULT_WEB_PATH = "/login.html"
DEFAULT_DEVICE_PORT = 5677
MAP_NAMES = {"amap": "高德", "baidu": "百度", "google": "谷歌"}


class AppSettings:
    """全局配置。读取/写入 QSettings，UI 与逻辑层共享同一实例。"""

    def __init__(self) -> None:
        self._qs = QSettings("DvrMangerTool", "DvrMangerTool")
        self.device_port: int = DEFAULT_DEVICE_PORT
        self.web_port: int = DEFAULT_WEB_PORT
        self.web_path: str = DEFAULT_WEB_PATH
        self.default_stream: int = 0
        self.startup_layout: int = 4
        self.snapshot_dir: str = ""
        self.record_dir: str = ""
        self.ffmpeg_path: str = ""
        self.amap_key: str = ""
        self.amap_adjust_gcj02: bool = True
        self.load()

    # ---- 读取 ----------------------------------------------------------
    def load(self) -> None:
        self.device_port = _to_int(self._qs.value("device_port", DEFAULT_DEVICE_PORT))
        self.web_port = _to_int(self._qs.value("web_port", DEFAULT_WEB_PORT))
        self.web_path = str(self._qs.value("web_path", DEFAULT_WEB_PATH) or DEFAULT_WEB_PATH)
        self.default_stream = _to_int(self._qs.value("default_stream", 0))
        self.startup_layout = _to_int(self._qs.value("startup_layout", 4))
        self.snapshot_dir = str(self._qs.value("snapshot_dir", "") or "")
        self.record_dir = str(self._qs.value("record_dir", "") or "")
        self.ffmpeg_path = str(self._qs.value("ffmpeg_path", "") or "")
        self.baidu_key = str(self._qs.value("baidu_key", "") or "").strip()
        self.google_key = str(self._qs.value("google_key", "") or "").strip()
        self.map_provider = str(self._qs.value("map_provider", "amap"))
        self.amap_key = str(self._qs.value("amap_key", "") or "").strip()
        self.amap_adjust_gcj02 = _to_bool(
            self._qs.value("amap_adjust_gcj02", True), True)

        if self.map_provider not in MAP_NAMES or not self.map_key(self.map_provider):
            self.map_provider = "amap"

    def map_key(self, provider: str) -> str:
        return {"amap": self.effective_amap_key, "baidu": self.baidu_key,
                "google": self.google_key}[provider]

    def select_map(self, provider: str) -> None:
        if not self.map_key(provider):
            raise ValueError("请先配置对应地图密钥")
        self.map_provider = provider
        self._qs.setValue("map_provider", provider)
        self._qs.sync()

    # ---- 写入 ----------------------------------------------------------
    def save(self) -> None:
        self._qs.setValue("device_port", self.device_port)
        self._qs.setValue("web_port", self.web_port)
        self._qs.setValue("web_path", self.web_path)
        self._qs.setValue("default_stream", self.default_stream)
        self._qs.setValue("startup_layout", self.startup_layout)
        self._qs.setValue("snapshot_dir", self.snapshot_dir)
        self._qs.setValue("record_dir", self.record_dir)
        self._qs.setValue("ffmpeg_path", self.ffmpeg_path)
        self._qs.sync()

    @property
    def effective_amap_key(self) -> str:
        return self.amap_key or DEFAULT_AMAP_KEY

    def save_map(self, key: str, adjust: bool, *, baidu=None, google=None) -> None:
        """Keep the map override independent from the live preview settings."""
        for provider, value in (("baidu", baidu), ("google", google)):
            if value is None:
                continue
            field = provider + "_key"
            setattr(self, field, value.strip())
            if value.strip():
                self._qs.setValue(field, value.strip())
            else:
                self._qs.remove(field)
        self.amap_key = key.strip()
        self.amap_adjust_gcj02 = bool(adjust)
        if self.amap_key:
            self._qs.setValue("amap_key", self.amap_key)
        else:
            self._qs.remove("amap_key")
        self._qs.setValue("amap_adjust_gcj02", bool(self.amap_adjust_gcj02))
        self._qs.sync()

    def effective_ffmpeg(self, auto_path: Optional[str] = None) -> str:
        """返回应使用的 ffmpeg 路径: 用户配置优先, 否则自动探测。"""
        if self.ffmpeg_path and self.ffmpeg_path.strip():
            return self.ffmpeg_path.strip()
        return auto_path or ""


def _to_int(v) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _to_bool(v, default: bool = True) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return default
