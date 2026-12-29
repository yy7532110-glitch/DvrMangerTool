# -*- mode: python ; coding: utf-8 -*-
# ============================================================
#  DvrMangerTool —— 单文件(静态)打包配置
#  产出: 单个 DvrMangerTool.exe, 无需任何外部 DLL / ffmpeg / Python
#        运行时 ffmpeg/ffprobe 由 PyInstaller 自动解压到临时目录
#        (sys._MEIPASS), ffmpeg_locate.py 已支持该路径。
# ============================================================
import os
import runpy
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import collect_all

# ffmpeg 目录: 默认用项目自带的 third_party/ffmpeg/bin (解压即用, 无需外部安装)。
# 可用环境变量 FFMPEG_BIN 覆盖为其它 ffmpeg 目录。
_HERE = os.path.abspath(os.path.dirname(SPEC))
_FFMPEG_BIN = os.environ.get(
    "FFMPEG_BIN", os.path.join(_HERE, "third_party", "ffmpeg", "bin"))

for _exe in ("ffmpeg.exe", "ffprobe.exe"):
    _p = os.path.join(_FFMPEG_BIN, _exe)
    if not os.path.isfile(_p):
        raise SystemExit(
            f"[spec] 缺少 {_p}\n"
            f"       项目自带 FFmpeg 应位于 third_party/ffmpeg/bin/。\n"
            f"       若放在别处, 请设置环境变量 FFMPEG_BIN 指向该目录。")

release = runpy.run_path(os.path.join(_HERE, "tools", "release_files.py"))
bridge_files = release["bridge_files"](_HERE)
datas = [('app.ico', '.')]
# ffmpeg / ffprobe 内嵌进 exe, 运行时解压到 <_MEIPASS>/ffmpeg/
# Keep the CLI's shared libraries beside the tools and separate from Qt Multimedia.
# These are standalone subprocesses, so PyInstaller need not resolve their imports.
ffmpeg_files = [("ffmpeg/" + name, os.path.join(_FFMPEG_BIN, name), "DATA")
                for name in sorted(os.listdir(_FFMPEG_BIN))
                if name.lower() in ("ffmpeg.exe", "ffprobe.exe") or name.lower().endswith(".dll")]
for name in ("LICENSE", "README.txt"):
    notice = os.path.join(_FFMPEG_BIN, "..", name)
    if os.path.isfile(notice):
        datas.append((notice, "ffmpeg"))
binaries = []
hiddenimports = ['sounddevice']
hiddenimports += collect_submodules('cooclient')
tmp_ret = collect_all('sounddevice')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['rthook_tempdir.py'],
    excludes=["numpy"],
    noarchive=False,
    optimize=0,
)
keep_file = release["keep_file"]
a.binaries = list(filter(keep_file, a.binaries))
a.datas = list(filter(keep_file, a.datas))
# Append after Analysis to avoid duplicate copies in the application DLL search path.
a.datas += ffmpeg_files + bridge_files
pyz = PYZ(a.pure)

# 单文件: 把 binaries / datas 全部打进 EXE, 不再用 COLLECT 生成目录
metadata = runpy.run_path(os.path.join(_HERE, "tools", "version_resource.py"))
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='DvrMangerTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app.ico'],
    version=metadata["version_resource"](_HERE),
    # 启动即申请管理员权限: 双击时弹 UAC (与厂商 MDVRPlayer.exe 一致)
    uac_admin=True,
)
