# -*- mode: python ; coding: utf-8 -*-
# ============================================================
#  DvrMangerTool —— 目录式(onedir)打包配置  ★ 推荐
#  产出: dist\DvrMangerTool\DvrMangerTool.exe + _internal\ 目录
#
#  与 CooClient_static.spec (单文件) 的区别:
#    单文件版每次启动都要把约 210MB 内容解压到 %TEMP%\_MEIxxxxx,
#    若 %TEMP% 不可写 (企业策略 / 安全软件 / 受控环境) 会直接报
#    "Could not create temporary directory!" 无法启动。
#    目录式版本不解压、不依赖 %TEMP%, 启动也快得多。
#    分发时整个 DvrMangerTool 文件夹一起拷贝即可。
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

metadata = runpy.run_path(os.path.join(_HERE, "tools", "version_resource.py"))
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='DvrMangerTool',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['app.ico'],
    version=metadata["version_resource"](_HERE),
    # 启动即申请管理员权限: 双击时弹 UAC (与厂商 MDVRPlayer.exe 一致)。
    # 录像分区必须读裸盘 \\.\PhysicalDriveN, 没有管理员令牌无法工作,
    # 因此让程序一启动就提权, 避免"先普通权限跑起来、用到时才补提权"的割裂感。
    uac_admin=True,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='DvrMangerTool',
)
