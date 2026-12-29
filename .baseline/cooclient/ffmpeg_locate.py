"""定位 ffmpeg / ffprobe 可执行文件。

查找优先级:
  1. 环境变量 FFMPEG_PATH / FFPROBE_PATH
  2. PyInstaller 打包内嵌副本 (sys._MEIPASS/ffmpeg/)
  3. **项目自带** third_party/ffmpeg/bin/  (源码目录直接运行时; 项目已自带 FFmpeg)
  4. 系统 PATH 与常见安装目录 (兜底)

第 3 条保证「解压项目即用」: 无需另外安装 FFmpeg, 也不依赖外部绝对路径。
"""

from __future__ import annotations

import os
import shutil
import sys
from typing import Optional


def _bundle_dir() -> Optional[str]:
    """PyInstaller 打包后, 资源解压到 sys._MEIPASS。"""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return None


def _bundled(path: str) -> Optional[str]:
    base = _bundle_dir()
    if base:
        cand = os.path.join(base, path)
        if os.path.isfile(cand):
            return cand
    return None


def project_root() -> str:
    """项目根目录 (cooclient 包的上一级)。

    打包后 sys._MEIPASS 是解压根, 此时返回它。
    """
    base = _bundle_dir()
    if base:
        return base
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _project_bundled(name: str) -> Optional[str]:
    """项目仓库内自带的 third_party/ffmpeg/bin/<name>。"""
    cand = os.path.join(project_root(), "third_party", "ffmpeg", "bin", name)
    if os.path.isfile(cand):
        return cand
    return None


_CANDIDATES = [
    "ffmpeg",
    r"C:\tools\ffmpeg\bin\ffmpeg.exe",
    r"D:\tools\ffmpeg\bin\ffmpeg.exe",
    r"C:\ffmpeg\bin\ffmpeg.exe",
    r"/d/tools/ffmpeg/bin/ffmpeg",
    "/usr/bin/ffmpeg",
    "/usr/local/bin/ffmpeg",
]


def find_ffmpeg() -> Optional[str]:
    env = os.environ.get("FFMPEG_PATH")
    if env and os.path.isfile(env):
        return env
    # 打包内嵌优先 (exe 同级 ffmpeg/ffmpeg.exe)
    b = _bundled(os.path.join("ffmpeg", "ffmpeg.exe"))
    if b:
        return b
    # 项目自带 (源码运行)
    p = _project_bundled("ffmpeg.exe")
    if p:
        return p
    for c in _CANDIDATES:
        path = shutil.which(c)
        if path:
            return path
        if os.path.isfile(c):
            return c
    return None


def find_ffprobe() -> Optional[str]:
    env = os.environ.get("FFPROBE_PATH")
    if env and os.path.isfile(env):
        return env
    b = _bundled(os.path.join("ffmpeg", "ffprobe.exe"))
    if b:
        return b
    p = _project_bundled("ffprobe.exe")
    if p:
        return p
    for c in ("ffprobe", r"C:\tools\ffmpeg\bin\ffprobe.exe",
              r"D:\tools\ffmpeg\bin\ffprobe.exe", r"/d/tools/ffmpeg/bin/ffprobe"):
        path = shutil.which(c)
        if path:
            return path
        if os.path.isfile(c):
            return c
    return None
