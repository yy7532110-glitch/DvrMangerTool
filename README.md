# DvrMangerTool

> [软件修改记录](CHANGELOG.md) · [客户端版本号](cooclient/__init__.py)

## v3.0 定版文件

- 本机启动 [DvrMangerTool.exe](dist/replay_v3/DvrMangerTool/DvrMangerTool.exe)，请保留同目录的 `_internal`。
- 客户使用 [分发压缩包](dist/DvrMangerTool_replay_v3_maps.zip)，完整解压后运行。
- [播放器方案](docs/player/播放器界面改版方案_v3.0.md)、[效果图](docs/player/播放器页面效果图_v1.html) 和设置截图在 `docs/player/`，协议资料在 `docs/protocol/`。
- `build.bat` 的常规输出与上述定版文件分开存放。源码交接包不包含本地私有配置 `_dvr_amap_default.py`，重新发布时请核对内置高德密钥。

## 视频显示与精简版组件

实时预览、在线回放和本地回放共用全屏旁的「铺满」按钮。默认按格子的宽高显示完整画面，比例不一致时会拉伸。取消「铺满」即可保持原比例。设置自动保存，抓图和导出仍使用原始画面。

发行包约 47 MiB，完整解压后约 126 MiB。升级时请在新目录解压，直接覆盖旧版会留下多余的 DLL。内置音视频工具针对 DVR 录像编译，支持 H.264、H.265、G.711、AAC、MP4 和 AVI 等常用格式。视频流通过客户端的设备协议接收。特殊编码文件的探测、缩略图或裁剪可能需要完整版 FFmpeg 和 ffprobe。

## 项目简介

基于《服务器通信协议 V1.0（客户对接版）》实现的 Windows PC 客户端。可**搜索局域网设备、获取设备/产品/状态信息、实时预览音视频、回放与下载录像**，并内置**设备模拟器**以便无硬件环境下端到端自测。

技术栈：**Python + PySide6（GUI）+ FFmpeg（H264/G711A 解码）**。

左上角下拉菜单切换 **实时预览 / 在线回放 / 本地回放**。启动时打开本地回放查询页。

---

## 功能一览

| 模块 | 功能 |
|------|------|
| 设备发现 | 读取本机 ARP 缓存 + /24 网段 TCP 端口扫描 + 注册指令确认 + 手动 IP 添加 |
| 设备信息 | 注册信息、产品状态（1001/1015）、设备状态（1009）、设备控制（1019） |
| 实时预览 | 1001 实时音视频：H264 视频解码渲染 + G711A 音频解码播放（音视频同步基线实现） |
| 抓拍 | 1002 抓拍当前帧为图片 |
| 关键帧 | 1007 请求关键帧（I 帧） |
| 录像回放 | 1003 文件查询、1004 文件下载、1006 码流下载，封装为 MP4 播放/保存 |
| 设备模拟器 | 内置 `simulator.py`，用 ffmpeg 生成测试视频+音频帧流，免真实硬件自测 |

---

## 环境依赖

**本项目已自带全部二进制依赖，解压即用**：

| 依赖 | 位置 | 说明 |
|---|---|---|
| FFmpeg / ffprobe | `third_party/ffmpeg/bin/` | 已内置，**无需安装、无需配 PATH** |
| 32 位 bridge.exe、DiskRead.dll 和 vcruntime140.dll | `native/` | 已随项目提供，三个文件需放在同一目录 |
| MinGW 32 位工具链 | `.toolchain/mingw/mingw32/` | 仅改 `bridge.cpp` 重编时才用，已内置 |

唯一需要自备的是 **Python**：

1. **Python** ≥ 3.10（64 位；开发使用 3.13.2）。
2. Python 包：`PySide6`、`sounddevice`（见 `requirements.txt`），由 `setup.bat` 自动安装。

> FFmpeg 解析优先级（`cooclient/ffmpeg_locate.py`）：
> 环境变量 `FFMPEG_PATH` → 打包内嵌 `_MEIPASS/ffmpeg/` → **项目内 `third_party/ffmpeg/bin/`** → 系统 PATH 兜底。
> 因此正常情况完全不需要装 FFmpeg，也不会依赖任何本机绝对路径。

---

## 安装与运行（三步）

```bat
:: 1) 一次性装环境 (自动建 .venv 并 pip install)
setup.bat

:: 2) 从源码运行 GUI
run.bat
::   等价于: .venv\Scripts\python main.py

:: 3) 打包出 exe
build.bat
```

### 无硬件自测（启动内置模拟器）

另开一个终端，运行设备模拟器（默认监听 `5677`）：

```bash
python -m cooclient.simulator
# 或指定端口： python -m cooclient.simulator --port 15677
```

然后在客户端中「手动添加」`127.0.0.1:5677`，即可体验发现、实时预览、录像回放全流程。
（局域网扫描也能自动发现本机 `127.0.0.1` 上的模拟器。）

### 自动自测（headless，无需 GUI / 硬件）

```bat
.venv\Scripts\python -m tests.headless_test
```

覆盖：控制指令应答解析、音频海思私有头剥离、实时帧流 + ffmpeg 解码、录像下载封装 MP4。
4 项应全部打印 `OK`。测试产物写到 `tests\_tmp\`（项目内），跑完可删。

---

## 打包为独立可执行程序（上位机，无需 Python 环境）

项目已内置一键打包脚本 `build.bat`，产物在 `dist\` 下，共两套：

| 产物 | 大小 | 说明 |
|---|---|---|
| `dist\DvrMangerTool\DvrMangerTool.exe` | 整目录约 126 MiB | 目录式，**推荐** |
| `dist\DvrMangerTool.exe` | 以构建结果为准 | 单文件，便于拷贝分发 |

**双击即可打开，无需安装 Python 或 FFmpeg**，等同于一个 PC 端上位机软件。

- 已**捆绑 FFmpeg / FFprobe**，运行时自动探测 `_internal\ffmpeg\ffmpeg.exe`；
- 窗口图标与 exe 图标为内置 `app.ico`；
- 纯 GUI（无黑色控制台窗口）；
- `python tools\make_zip.py` 会按 `cooclient/__init__.py` 中的版本号生成发布包，例如 `DvrMangerTool_replay_v1.0.0.zip`。版本从 1.0.0 开始，界面不显示版本号。
- **深蓝专业监控主题**：左侧设备树、顶部工具栏、中央多分格视频矩阵、底部信息面板。
- 两个 exe 均带 `requireAdministrator` 清单，**双击即弹 UAC**（读裸盘必需）。

### 运行打包后的程序
```bash
dist\DvrMangerTool\DvrMangerTool.exe
# 或解压对应版本的发布包后双击其中的 DvrMangerTool.exe
```

### 重新打包
```bash
pip install pyinstaller pillow sounddevice

:: 最省事: 一键打两套 (推荐)
build.bat

:: 或手动分别打
pyinstaller --noconfirm --workpath build_dir    --distpath dist CooClient.spec
pyinstaller --noconfirm --workpath build_static --distpath dist CooClient_static.spec
```

> 必须用 `.spec` 打包。裸 `pyinstaller main.py` 会漏掉 `bridge.exe`、`DiskRead.dll`、`vcruntime140.dll`、
> 运行时钩子和 UAC 清单，打出来的程序「本地回放不能用、双击不提权」。
> `build_dir` / `build_static` 是临时工作目录，可随时删除，下次自动重建。

> **为什么优先用目录式**
> 单文件版由 PyInstaller 引导器在 Python 启动之前把内容解压到 `%TEMP%\_MEIxxxxx`。
> 如果 `%TEMP%` 不可写（企业策略、安全软件、受控/沙箱环境），引导器会直接报
> `Could not create temporary directory!` 并且**无法启动**，此时任何 Python 层代码都还没机会运行。
> 目录式版本不需要临时目录，因此不受影响，启动也明显更快。
>
> 单文件版**已取消** `runtime_tmpdir='.'`：它是相对**当前工作目录**解析的，
> 而提权启动后 cwd 会变成 `System32`，反而必然失败。
> 现在两个 spec 都开启 `uac_admin=True`，提权后 `%TEMP%` 可正常写入，
> 单文件版恢复到默认的 `%TEMP%\_MEIxxxxx` 解压即可。
> 两个 spec 还都加了运行时钩子 `rthook_tempdir.py`：把 `tempfile` 的根目录固定到
> `%LOCALAPPDATA%\DvrMangerTool\temp`（不可写则回退到 exe 同级 `temp\`），
> 保证导出 MP4、录像下载等依赖临时文件的功能同样不受 `%TEMP%` 限制。

> 两个打包配置默认使用 `third_party/ffmpeg/bin/`。FFmpeg 和 ffprobe 共用同目录的 DLL，升级时请成套更换。可通过 `FFMPEG_BIN` 指定独立的工具目录。

---

## 使用说明

### 界面总览 (专业监控上位机风格)

```
┌─────────────────────────────────────────────────────────────┐
│  分格: [1][2][4][9][16]  码流: [主码流▾] [全屏][抓拍][关键帧]  │  ← 工具栏
├──────────┬──────────────────────────────────────────────────┤
│ 📹设备树   │  ┌──────┐ ┌──────┐                             │
│ ▸设备A    │  │ Cell0│ │ Cell1│   ← VideoGrid 多画面矩阵     │
│   CH01    │  │(视频) │ │(视频)│   支持 1/2/4/9/16 分格      │
│   CH02    │  ├──────┤ ├──────┤   在播路数自动匹配分格        │
│   ...     │  │ Cell2│ │ Cell3│                             │
│ ▸设备B    │  └──────┘ └──────┘                             │
│   CH01    ├──────────────────────────────────────────────────┤
│ [扫描][添加]│ [在线回放] [设备信息]  ← Tab 信息面板          │
├──────────┴──────────────────────────────────────────────────┤
│ 状态栏: 就绪 | ffmpeg: xxx                                  │
└─────────────────────────────────────────────────────────────┘
```

### 1. 发现设备
- 点击「扫描局域网」：读取 ARP 缓存得到候选 IP，对默认端口（5677）做 TCP 探测，
  发送注册指令（1000）确认其为 CooRecoder 设备，确认后加入左侧**设备树**。
- 或在「手动 IP / 端口」框输入后点击「手动添加」。

### 2. 多分格视频预览
- **切换分格**：顶部工具栏的 **[1] [2] [4] [9] [16]** 按钮切换矩阵布局。
- **自动分格**：没点过分格按钮时，双击通道会按在播路数自动选格
  （1 路铺满 / 2 路二分屏 / 3~4 路四分格 / 5~9 路九分格）。
- **固定分格**：点过分格按钮后锁定用户设置；此时双击新通道若格位已满，
  则**替换当前选中格**（单分格即"换台"，旧流自动停止）。
- **选择格子**：点击某个视频格子使其高亮（蓝色边框），成为"当前选中格"。
- **开始预览**：
  - 方式 A：左侧设备树 **双击某通道** → 在当前选中格开始播放该通道。
  - 方式 B：先从树中单击选择设备，设置通道号 → 点「▶ 开始预览」→ 在选中格播放。
- 每个格子**独立运行**自己的 MediaStream + 解码器，可同时预览多路不同通道。
- 「停止全部」一键关闭所有格子的预览；「停止选中」仅停当前格。

### 3. 获取信息
- 单击左侧设备节点 → 右侧自动加载设备信息到「设备信息」Tab（表格形式）。

### 3. 实时预览
- 选择通道 / 码流类型（主/子码流），点击「开始预览」。
- 视频经 FFmpeg 解码为 RGB24 后由 `VideoWidget` 渲染；音频经 G711A→PCM 播放。
  播放后端自动选择：若 PySide6 含 `QtMultimedia` 则用 `QAudioSink`，否则回退到 `sounddevice`（已列入 `requirements.txt`）。无音频设备时自动禁用音频、不影响视频。
- 「抓拍」保存当前帧为 PNG；「请求关键帧」发送 1007 强制设备推 I 帧。
- 「停止」关闭流。

### 4. 在线回放（设备在线，多通道同步）

- 选择设备后，点击「搜索录像」按设定范围查询，或点击「查询本月」。先显示有录像的日期和天数，点击日历或日期按钮才展示当天录像段。
- 查询时只缓存设备返回的录像目录。再次搜索可刷新目录，切换设备会清空原设备的结果。
- 勾选时段或通道后点击「播放」或「导出」，此时才请求录像数据。播放和导出与本地回放共用页面。


### 5. 本地回放（录像分区 / SD 卡直读）与管理员权限

「本地回放」页直接读取 SD 卡/车载硬盘上 DVR 私有格式的录像分区（不经过设备网络）。
进入页面不会自动扫描。点击左侧的检索方式开始操作。

- **录像盘日历搜索** 汇总所有分区的日期索引，点日期或日期按钮后读取当天录像。切换月份后重新读取索引。旧固件没有日期接口时，从存储块起始时间推算日期。日期索引与文件明细有差异时，以点击日期后返回的明细校正绿点。
- **录像盘顺序搜索** 显示块号和时间，点击单块或「全部录像块」读取明细。索引只提供开始时间，≈ 表示下一块边界，末块用 — 表示未知结束时间。单块明细加载后更新为实际时间。
- **选择文件夹** 支持直接打开目录下的 AVI、MP4。优先识别文件名中的通道号和时间，例如 `CH2_20261223_080001.mp4`。时间依次回退到媒体创建时间、文件修改时间减时长。没有通道标记时按 CH1 显示。

查询表把与时段首条起点相差不超过 60 秒的录像合并。单击行勾选整组，也可点通道徽标或展开明细单选。双击直接播放。播放时按公共时间交集分组，未重叠的组依次接播。返回查询保留选中项。

播放快捷键包括空格暂停或继续、F 全屏、Esc 退出全屏、左右方向键跳转 5 秒和 M 静音。抓图保存在设置中的抓图目录下，按录像日期分目录。离开播放页时自动暂停。

单击画面选中通道并切换声音，双击可在单通道放大与原分格间切换。按 F 或点击全屏可全屏查看所选通道，未选中时整组全屏。按 Esc 逐级返回。

轨迹使用录像中的 GPS，默认加载高德底图。播放页「轨迹地图 → 地图设置」分别保存高德 Web 服务 Key、百度服务端 AK 和 Google Maps Static API Key。首次使用带默认配置的发行包无需填写高德密钥，底图需要联网且有可用额度。切换百度或谷歌时需要对应的密钥，取消配置会保留原地图。可单独清除个人密钥、恢复高德默认值或调整设备坐标类型。离线时仍可查看轨迹。传感器读数来自录像元数据。没有 GSensor 读数时可以根据 GPS 速度计算加速度。设备电压按原始值除以 100 换算为 V，模拟量传感器保留原始值。没有可解析的 CAN 数据时，转速与油门通道显示空态。

**导出** 或 **导出本时段** 创建任务，选定目录并点击「开始导出」才写入文件。单文件可拖动两端或输入起止时间，点击应用后再开始。多选按完整文件串行导出。录像盘记录封装成 MP4，目录下的整段录像保留原格式，裁剪片段输出 MP4。同名文件不会被覆盖。导出时可以返回查询或切换模块，任务进度显示在顶栏。

Windows 下打开裸盘 `\\.\PhysicalDriveN` 必须持有管理员令牌，**普通用户权限无法绕过**，
非提权时厂商 `DiskRead.dll` 会因打不开裸盘而崩溃（`0xC0000005`）。

因此打包时开启了 `uac_admin=True`（见两个 `.spec` 的 `EXE(...)`）：

- **双击即弹 UAC**，确认后以管理员身份运行，底部状态栏显示权限；
- 与厂商 `MDVRPlayer.exe` 行为一致，不需要用户额外记「要右键以管理员身份运行」；
- 一次确认即可完成分区枚举、录像检索、回放与导出全流程。

> 顺带解决一个问题：非管理员令牌下部分受控环境会拒绝在 `%TEMP%` 建目录
> （报 `Could not create temporary directory!`），提权后即恢复正常。

若从命令行以普通权限启动（例如脚本调用未提权），程序仍保留了兜底逻辑：
点击录像盘检索按钮时检测到权限不足会弹窗询问是否提权重启，
确认后带 `--disk-tab` 参数重新拉起并自动回到查询页，等待选择检索方式。

---

发布配置在项目根目录的本地模块 _dvr_amap_default.py 中设置 AMAP_KEY。该文件不进入版本控制，打包时由 PyInstaller 收集。客户端内置密钥可被提取，共用服务额度。

## 与安卓参考代码的对应关系

本实现严格对齐安卓 `CooRecoder` 工程的协议逻辑：

| 安卓参考 | 本仓库对应 |
|----------|-----------|
| `ClientCommand.java` 指令/消息 ID | `cooclient/protocol.py`（`CMD_*` / `RSP_*` / `build_*` / `parse_*`） |
| `tjsxFrameInfo.java` 帧头 28 字节结构 | `cooclient/protocol.py` 的 `FrameParser`（含 `########` 同步字、pts、type、chn、len） |
| `H264Utils.java` 起始码 / 海思头剥离 | `FrameParser` 的 `_has_h264_start` 校验；音频帧剥离 `00 01 64 00` |
| `AVPlayController.java` 实时流 | `cooclient/media.py` `MediaStream`、`decoder.py`、`audio_out.py` |
| `ConnectManager.java` TCP 控制/长连接 | `cooclient/transport.py` `TCPClient` |
| `ARPInfo.java` 局域网发现 | `cooclient/discovery.py`（ARP 缓存 + 端口扫描 + 注册确认） |

关键协议约束（与安卓一致）：
- 控制指令为 XML：`<message><head><version/><id/></head><body>...</body></message>`。
- 媒体帧头（`FrameInfo_t`，28 字节）：`########`(8×0x23) + pts(8B 大端, 微秒) + type(4B) + chn(4B) + len(4B 大端)。
- `type`：0=P / 1=I / 2=B / 3=音频 / 4=报警 / 5=二进制 / 6=PCM。
- 视频 payload 为 H264 Annex-B（含 `00 00 00 01` 起始码）；音频 type=3 为 G711A，带 4 字节海思私有头 `00 01 64 00` 需剥离后送解码器。
- 设备命令端口：默认 `5677`（`DevConfig.PORT`）。设备为 TCP 服务端。

---

## 项目结构

```
DvrMangerTool/
├── main.py                  # 入口：QApplication + MainWindow
├── requirements.txt         # Python 依赖
├── README.md
├── HANDOVER.md              # 交接文档（环境、打包、编译、已知坑）
├── setup.bat                # ★ 一次性装环境 (.venv + pip install)
├── run.bat                  # ★ 从源码运行
├── build.bat                # ★ 一键打两套 exe
├── app.ico                  # 应用图标 (Pillow 生成)
├── rthook_tempdir.py        # 运行时钩子：固定 tempfile 根目录
├── CooClient.spec           # onedir 打包配置（推荐）
├── CooClient_static.spec    # onefile 打包配置
├── third_party/ffmpeg/      # ★ 自带 FFmpeg (bin/ffmpeg.exe + ffprobe.exe + DLL + LICENSE)
├── .toolchain/mingw/        # ★ 自带 MinGW 32 位工具链（编译 bridge.exe 用）
├── cooclient/
│   ├── __init__.py          # __version__
│   ├── protocol.py          # 协议层：常量、FrameParser、build/parse 指令
│   ├── transport.py         # TCPClient：短连接指令 / 长连接流
│   ├── discovery.py         # 局域网发现（ARP + 扫描 + 注册确认 + 手动）
│   ├── device.py            # Device 数据模型与信息查询
│   ├── ffmpeg_locate.py     # 定位 ffmpeg/ffprobe（优先项目内 third_party）
│   ├── decoder.py           # FFmpegVideoDecoder / FFmpegAudioDecoder
│   ├── audio_out.py         # AudioSink / AudioPipeline（Qt6 QAudioSink 或 sounddevice）
│   ├── media.py             # MediaStream 实时分发 + download_recording
│   ├── simulator.py         # 设备模拟器（测试用）
│   └── ui/
│       ├── __init__.py
│       ├── play_view.py     # VideoWidget + FrameBridge（含代数机制丢弃过期帧）
│       ├── video_cell.py    # VideoCell 单格视频单元（独立预览生命周期）
│       ├── video_grid.py    # VideoGrid 多分格矩阵管理器 (1/2/4/9/16)
│       ├── playback_grid.py # PlaybackGrid 在线回放分格容器
│       ├── playback_panel.py# 在线回放面板（多通道同时回放）
│       ├── disk_panel.py    # 本地回放工作区和导航
│       ├── replay_*.py      # 查询、同步播放、传感器、导出和通用控件
│       ├── recordings.py    # 录像来源、时间和分组规则
│       ├── settings_dialog.py # 参数配置
│       └── main_window.py   # MainWindow 主界面（深蓝监控上位机风格）
├── tools/
│   ├── gen_icon.py          # 图标生成脚本
│   ├── make_zip.py          # 发布包 zip（打 dist\DvrMangerTool）
│   ├── make_src_zip.py      # ★ 交接用源码 zip（含 FFmpeg + MinGW，解压即可编译）
│   └── probe_device.py      # 真机探针 (连设备抓帧、验编码/字节序)
└── tests/
    ├── headless_test.py     # 4 项端到端自测（无 GUI）
    ├── standalone_it.py     # 独立进程端到端集成测试
    ├── disk_panel_test.py   # 本地回放面板单测
    ├── render_check.py      # 渲染确定性测试
    ├── test_codec_auto.py   # 编码自动探测单测
    └── ui_integration_test.py # UI 事件循环集成测试
```

---

## 交接 / 迁移到其它机器

项目已自带全部二进制依赖（FFmpeg、bridge.exe、MinGW），**整个目录拷走即可**。

```bat
:: 生成交接用完整源码包（含 third_party/ 与 .toolchain/）
python tools\make_src_zip.py
:: 产出 DvrMangerTool_src_<日期>.zip
```

接手方解压后：

```bat
setup.bat     :: 装 Python 依赖（需联网，一次性）
run.bat       :: 运行
build.bat     :: 打包 exe
```

> 唯一前提是对方机器装有 **Python 3.10+ 64 位**。
> 若用 git 协作注意：`.toolchain/` 与 `third_party/ffmpeg/bin/*.{exe,dll}` 已在 `.gitignore`
> 排除（体积大），因此 `git clone` 得到的不是完整工程，请用上面的源码 zip 交接。

---

## 已知限制与扩展点

- **音频同步**为基线实现（按帧推送 + QAudioSink 缓冲），未做精确 A/V 时钟对齐；如需精确同步可引入 `QMultimedia` 时间戳或自定义时钟。
- **局域网发现**依赖 ARP 缓存与端口扫描，跨 VLAN / 不可达子网无法发现；可后续扩展为 UDP 广播发现（需设备端配合）。
- **录制封装**采用分离 H264 + G711A 后 FFmpeg 重封装；若设备支持 MP4/HTTP 流式（安卓另有 `http://HOST:5677/?id=1001&...` variant），可直接走流式以降低延迟。
- **GUI** 已完成多画面分屏（预览 1/2/4/9/16 格、在线回放 1/2/4 格、本地回放 1/4/9/16/20 格），后续可加：PTZ 控制（1019 设备控制已预留）、电子放大、时间轴拖拽回放等。
- 真实硬件未做联调（环境无设备），协议与解码管线已通过模拟器端到端验证。

---

## 自测结果（最近一次）

```
[1] 控制指令应答解析 ... OK
[2] 实时帧流 + ffmpeg 解码 ... 25 帧视频, 176 帧音频, 1280x720 OK
[3] 音频海思头剥离 ... OK
[4] 录像下载封装 mp4 ... OK
全部自测通过 ✅

# 独立进程模拟器端到端集成测试 (python -m cooclient.simulator + tests/standalone_it.py)
# 覆盖: 发现/注册/状态/实时预览解码/文件查询/下载封装MP4 -> 全部通过
```

---

## 版本记录

### v1.0.0（定版）

导航改为 **实时预览 / 在线回放 / 本地回放** 三页。主要能力：

- **打包**：`uac_admin=True`，双击即弹 UAC 提权（与厂商 `MDVRPlayer.exe` 一致），
  解决非管理员令牌下 `%TEMP%` 不可写导致的 `Could not create temporary directory!`。
- **实时预览**：新增 2 分格；修复切换分格后行/列拉伸残留导致单画面不铺满的问题；
  按在播路数自动分格，手工选过分格则锁定并在格满时替换当前格（单分格即换台）。
- **在线回放**：改为多通道同时回放，按检索结果的通道数自动 1/2/4 分格，
  每格独立一路码流，音频只跟随当前选中格。
- **本地回放**：多通道同步回放到同一时间轴（`PlaybackGrid`），
  按通道数自动分格，点时间轴/报警事件全部画面一起定位。
- **通用修复**：`FrameBridge` 增加代数（generation）机制，停止播放时作废已排队的帧，
  避免"点了停止但画面又被残留帧画回来"。
- **本地回放**：点击导航进入时自动刷新一次磁盘分区（正在播放时跳过，防重复扫描）。

**发布产物**（`dist/` 下两套，按需分发）：

| 文件 | 大小 | 说明 |
|---|---|---|
| `dist/DvrMangerTool/DvrMangerTool.exe` | 整目录约 126 MiB | 目录式，启动快、不占 `%TEMP%`，推荐 |
| `dist/DvrMangerTool.exe` | 以构建结果为准 | 单文件，拷贝分发方便 |
