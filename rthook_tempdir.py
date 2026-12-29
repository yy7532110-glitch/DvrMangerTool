# -*- coding: utf-8 -*-
"""PyInstaller 运行时钩子: 把临时目录固定到可写位置。

背景: 部分受控环境 (企业策略、安全软件、沙箱) 会让进程无法在 %TEMP%
下创建目录, 导致 mkstemp / mkdtemp 全部失败 —— 表现为导出 MP4、
录像下载等操作报错。单文件打包更严重: 引导器解压阶段就会直接报
"Could not create temporary directory!" 而无法启动。

策略: 打包运行时不再使用系统 %TEMP%, 而是固定指向
  1) %LOCALAPPDATA%\\DvrMangerTool\\temp   —— 常规位置, 按用户隔离
  2) <exe 同级>\\temp                     —— 便携/绿色版场景
哪个可写就用哪个 (探测方式是"建一个文件再删掉", 不留残留目录);
都不可写则保持系统默认不动, 让上层报出原始错误。

注意: 单文件版引导器的解压发生在 runtime hook 之前, 那一步由
spec 里的 runtime_tmpdir 控制 (已设为 '.'), 与本文件无关。
"""
import os
import sys
import tempfile


def _writable(path):
    """创建目录并尝试写入一个临时文件, 成功返回 True。"""
    probe = None
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, "._write_probe")
        with open(probe, "wb") as fh:
            fh.write(b"x")
        return True
    except Exception:
        return False
    finally:
        if probe:
            try:
                os.remove(probe)
            except Exception:
                pass


def _install():
    if not getattr(sys, "frozen", False):
        # 源码运行时不干预, 保留开发者本机的正常行为
        return

    candidates = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(os.path.join(local, "DvrMangerTool", "temp"))
    candidates.append(os.path.join(os.path.dirname(sys.executable), "temp"))

    for base in candidates:
        if _writable(base):
            tempfile.tempdir = base
            os.environ["TEMP"] = base
            os.environ["TMP"] = base
            return


_install()
