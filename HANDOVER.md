# DvrMangerTool 工程交接说明

每次修改代码时，同步更新[软件修改记录](CHANGELOG.md)的“未发布”部分，写明解决的问题、改动和实际验证结果。发布时按版本归档。

> 面向接手开发的同学。读完这份文档应能独立搭建环境、跑起来、改代码、打包发布。
> 维护者：钱工（dqian）→ 交接给：____

---

## 0. 这是什么

Windows PC 客户端，用于对接 **CooRecoder / 车载 DVR 设备**（《服务器通信协议 V1.0 客户对接版》）。功能：

- 局域网搜索设备 / 手动添加
- 实时预览（多分格 1/4/9/16）音视频
- 录像回放：设备在线查询/播放/下载录像
- **录像分区回放**：直接读 DVR 存储介质（SD 卡/硬盘）的私有分区，离线播放录像（无需设备在线）
- 抓拍、本地录像文件管理、设备信息查看

技术栈：**Python 3.10+ / PySide6（GUI）/ FFmpeg（H264/G711A 解码）**，附一个 **C++ 32 位桥接程序**（读物理磁盘）。

---

## 1. 运行环境

**本项目已自带全部二进制依赖 —— 解压即用，唯一需要自备的是 Python。**

| 组件 | 版本要求 | 来源 |
|---|---|---|
| Python | ≥ 3.10（开发用 3.13.2） | **需自备**，64 位 |
| PySide6 / sounddevice | 见 `requirements.txt` | `setup.bat` 自动装到 `.venv` |
| FFmpeg + ffprobe | 9.1 共享库精简版 | ★ **已内置** `third_party/ffmpeg/bin/` |
| bridge.exe、DiskRead.dll 和 vcruntime140.dll | x86 | ★ **已内置** `native/`（预编译） |
| MinGW 32 位工具链 | GCC 15.2.0 | ★ **已内置** `.toolchain/mingw/mingw32/` |
| Visual Studio 2022 | — | **不需要**（仅在你想用 MSVC 编译 bridge 时可选） |

```bat
:: 接手后三条命令即可
setup.bat     :: 建 .venv + pip install（需联网，一次性）
run.bat       :: 从源码运行
build.bat     :: 打包出 exe
```

> FFmpeg 解析优先级（`cooclient/ffmpeg_locate.py`）：
> `FFMPEG_PATH` 环境变量 → 打包内嵌 `_MEIPASS/ffmpeg/` → **项目内 `third_party/ffmpeg/bin/`** → 系统 PATH 兜底。
> 所以既不需要装 FFmpeg，也不会依赖开发机上的任何绝对路径。
> 如需改用其它版本的 FFmpeg，请将两个 exe 及其配套 DLL 一起更新到 `third_party/ffmpeg/bin/` 即可。

---

## 2. 目录结构（源码 vs 产物）

**要交接的是整个项目目录**（含 `third_party/` 与 `.toolchain/`）；
`build_dir/`、`build_static/` 和 `__pycache__/` 可重新生成。保留定版程序 `dist/replay_v3/`、客户包 `dist/DvrMangerTool_replay_v3_maps.zip` 和性能对照源码 `.baseline/`。

```
DvrMangerTool/
├── main.py                  # 入口
├── requirements.txt         # Python 依赖
├── README.md                # 使用说明
├── HANDOVER.md              # 本交接文档
├── setup.bat                # ★ 一次性装环境 (.venv + pip)
├── run.bat                  # ★ 从源码运行
├── build.bat                # ★ 一键打两套 exe
├── .gitignore
├── app.ico                  # 图标
├── rthook_tempdir.py        # 运行时钩子: 固定 tempfile 根目录
├── CooClient.spec           # ★ onedir 打包配置（推荐）
├── CooClient_static.spec    # onefile 打包配置
├── third_party/ffmpeg/      # ★ 自带 FFmpeg（bin/ffmpeg.exe + ffprobe.exe + DLL + LICENSE）
├── .toolchain/mingw/        # ★ 自带 MinGW 32 位工具链（编译 bridge.exe）
├── cooclient/               # ★ 主程序（Python）
│   ├── protocol.py          #   协议层：指令构造/解析、帧头解析
│   ├── transport.py         #   TCP 客户端（短连接指令 / 长连接流）
│   ├── discovery.py         #   局域网发现（ARP + 端口扫描 + 注册确认）
│   ├── device.py            #   Device 模型 + 设备/产品状态查询
│   ├── media.py             #   实时流 MediaStream + download_recording
│   ├── decoder.py           #   FFmpeg 视频/音频解码器
│   ├── audio_out.py         #   音频输出（QAudioSink / sounddevice）
│   ├── ffmpeg_locate.py     #   定位 ffmpeg（含打包内嵌 _MEIPASS）
│   ├── config.py            #   QSettings 配置持久化
│   ├── platform_util.py     #   平台相关（隐藏子进程窗口等）
│   ├── diskread.py          #   ★ 录像分区：封装 bridge.exe 调用
│   ├── disk_player.py       #   ★ 录像分区播放器（读帧→解码→渲染）
│   ├── local_player.py      #   本地 mp4 播放
│   ├── simulator.py         #   设备模拟器（无硬件自测用）
│   └── ui/
│       ├── main_window.py   #   主窗口（导航/设备树/工具栏/信息面板）
│       ├── video_grid.py    #   多分格矩阵
│       ├── video_cell.py    #   单格视频单元
│       ├── play_view.py     #   VideoWidget + FrameBridge 渲染管线 (含过期帧作废)
│       ├── playback_panel.py#   在线回放面板 (多通道同时回放)
│       ├── playback_grid.py #   回放分格容器 (在线/本地回放共用)
│       ├── disk_panel.py    #   ★ 本地回放面板 (录像分区同步多画面)
│       └── settings_dialog.py
├── native/                  # ★★ C++ 桥接（读物理磁盘）
│   ├── bridge.cpp           #   桥接源码（子命令：parts/units/recs/stream）
│   ├── build.bat            #   一键编译脚本（自动探测 VS/SDK）
│   ├── bridge.exe           #   预编译好的 32 位产物（可直接用；改 .cpp 需重编）
│   ├── DiskRead.dll/.lib/.h #   厂商 SDK（32 位）
│   ├── vcruntime140.dll     #   DiskRead.dll 所需的微软 x86 运行库
│   ├── access_struct.h 等   #   SDK 头文件
│   └── comm_list.cpp/.h     #   SDK 依赖
├── tests/                   # 自测脚本
│   ├── headless_test.py     #   4 项无 GUI 端到端自测
│   ├── standalone_it.py     #   独立进程端到端测试
│   ├── disk_panel_test.py   #   本地回放面板单测
│   ├── render_check.py      #   渲染确定性测试
│   ├── test_codec_auto.py   #   编码自动探测单测
│   └── ui_integration_test.py # UI 事件循环集成测试
├── tools/                   # 图标生成、便携包生成、真机探针
└── docs/                    # protocol 协议文档和 player 播放器设计资料
```

> `reference/playersdk/` 已删除：其内容与 `native/` 下的 SDK 文件**逐字节相同**（MD5 全部一致），
> 属纯重复备份，`native/` 即为权威副本。
```

**关键点**：`native/bridge.exe` 已经预编译好放在仓库里，**接手同学不改 C++ 就直接能打包**；
即使要改 `bridge.cpp` 重编，也不用装 Visual Studio —— 项目已自带 MinGW 工具链（见第 6 节）。

---

## 3. 开发环境搭建（新人 3 步）

```bat
:: 1) 解压项目到任意目录（必须包含 third_party/ 和 .toolchain/）

:: 2) 一次性装 Python 依赖（自动建 .venv 并 pip install）
setup.bat

:: 3) 运行
run.bat
```

没有 Python 时先装 Python 3.10+ 64 位（勾选 Add to PATH），或设置：
```bat
set PYTHON_EXE=C:\Path\To\python.exe
setup.bat
```

---

## 4. 运行与自测

```bat
:: 直接运行 GUI (用 .venv 里的 python)
run.bat
::   等价: .venv\Scripts\python main.py

:: 无硬件自测（起一个设备模拟器，监听 5677）
.venv\Scripts\python -m cooclient.simulator
:: 然后在 GUI 里"手动添加" 127.0.0.1:5677

:: 纯 headless 自测（不需要 GUI/硬件，4 项应全部 OK）
.venv\Scripts\python -m tests.headless_test
```

---

## 5. 打包发布

当前有**两套** spec，产物都在 `dist/`：

| spec | 产物 | 大小 | 适用 |
|---|---|---|---|
| `CooClient.spec`（onedir） | `dist\DvrMangerTool\`（exe + `_internal\`） | 整目录约 126 MiB | **推荐**，启动快、不占 `%TEMP%` |
| `CooClient_static.spec`（onefile） | `dist\DvrMangerTool.exe` | 以构建结果为准 | 单文件便于拷贝分发，启动解压到 `%TEMP%` |

```bat
:: 一键打两套（自动用 .venv 里的 pyinstaller）
build.bat

:: 或手动
.venv\Scripts\python -m PyInstaller --noconfirm --workpath build_dir    --distpath dist CooClient.spec
.venv\Scripts\python -m PyInstaller --noconfirm --workpath build_static --distpath dist CooClient_static.spec
```

精简版基于 FFmpeg 9.1 源码，编译参数及运行库收集步骤见 `tools/build_ffmpeg.sh`。使用 64 位 MSYS2 UCRT64 构建，依赖 GCC、Make、NASM、pkgconf、zlib、libx264 和 x265。将脚本的输出目录作为一个整体替换到 `third_party/ffmpeg/`。客户端按原有协议接收设备数据后通过管道或文件交给 FFmpeg。精简版关闭了 FFmpeg 独立联网功能，Qt 地图与设备连接不依赖它。

`tools/release_files.py` 控制两种打包方式的可选组件。Qt Multimedia 仍使用 PySide6 自带的动态库，独立 FFmpeg 工具使用另一套配套 DLL。两套 DLL 请保留在各自的目录中。更换 Qt 版本后需要重新检查依赖和渲染。添加 PDF、QML、OpenGL 或虚拟键盘功能时应同步调整筛选规则。

**不需要设置 `FFMPEG_BIN`**：两个 spec 的默认值就是项目内 `third_party/ffmpeg/bin`。
仅当你临时想用别的 FFmpeg 目录时才需要设环境变量覆盖：
```bat
set FFMPEG_BIN=D:\other\ffmpeg\bin
```
spec 会校验 `ffmpeg.exe` / `ffprobe.exe` 是否存在，缺失时直接报错退出（不会产出坏包）。

`build_dir` / `build_static` 是 PyInstaller 临时工作目录，**可随时删除**，下次打包自动重建。

> 两个 spec 都会打包 FFmpeg 和 `native/` 下的三个 x86 文件。目录版将这三个文件放在
> `_internal/bridge/`，单文件版启动时解压到 `sys._MEIPASS` 下的 `bridge/`。
> `build.bat` 会校验两个产物中的文件与源文件一致。
> 更新运行库时使用微软签名的 x86 VC 运行库（当前为 14.50.35719.0）。
> `_internal/VCRUNTIME140.dll` 供 64 位主程序使用，不能拿它替换 bridge 目录里的副本，否则可能出现错误 193。
>
> 两个 spec 都开启了 `uac_admin=True`：双击即弹 UAC 以管理员身份运行
> （读裸盘 `\\.\PhysicalDriveN` 必需，与厂商 `MDVRPlayer.exe` 一致）。
> 提权同时解决了非管理员令牌下写 `%TEMP%` 被拒导致的
> `Could not create temporary directory!`。

---

## 6. C++ 桥接（bridge.exe）编译

**修改 `native/bridge.cpp` 或 `native/bridge_dynload.h` 后需要重编译**。`bridge.exe` 是 **32 位 x86**（厂商 `DiskRead.dll` 只有 32 位，
64 位 Python 无法直接 ctypes 加载，故用子进程桥接）。

**开箱即用 —— 不需要装任何 IDE**：

```bat
cd native
build.bat
:: 优先找 VS2022; 找不到时自动回退到项目自带 MinGW 工具链 (.toolchain\mingw\mingw32)
:: 成功打印 BUILD_OK
```

强制走 MinGW 也可以：

```bat
cd native
build_mingw.bat
:: 工具链路径可用环境变量 MINGW32_BIN 覆盖
```

> MinGW 版本用 `-DBRIDGE_DYNAMIC_DLL` 编译：不链接 MSVC 的 `DiskRead.lib`，
> 改为运行时 `GetProcAddress` 解析 `DiskRead.dll` 的导出（见 `native/bridge_dynload.h`）。
> 产物静态链接，只依赖 `KERNEL32.dll` + `msvcrt.dll`，比 MSVC 版少一个 VC 运行库依赖，
> 更适合分发到没装 VC++ 运行库的机器。
> 工具链来源：清华镜像 `msys2/mingw/mingw32` 下 32 位包（gcc/binutils/headers/crt/
> winpthreads/gettext-runtime/libiconv/zlib/zstd/libgcc/gcc-libs），另需补一个空的
> `lib\default-manifest.o`（新版 MSYS2 已不再随包提供，脚本会自动生成）。

编译产物 `native/bridge.exe` 直接被打进最终 exe，替换后重新 `pyinstaller` 即可。

### bridge.exe 协议（stdio 二进制）
- `parts` → 文本 `PART <num> <offset> <length>`（物理磁盘分区）
- `units <partIdx>` → `UNIT <unitId> <unitTime>`
- `recs <partIdx> <unitId>` → `REC <recId> <chn> <start> <end> <size> <type> <alarm>`
- `stream <partIdx> <recId> <chn> <start> <end> <size> <type>` → 二进制帧流：
  `INF1`+参数 / `FRM1`+pts+type+chn+len+data / `END1`

> 读物理磁盘**需要管理员权限**。若"录像分区"页刷新不出分区，右键 exe「以管理员身份运行」。

---

## 7. 协议与关键技术要点

- **控制指令**是 XML：`<message><head><version/><id/></head><body>...</body></message>`，设备是 TCP 服务端，默认端口 **5677**。
- **媒体帧头 28 字节**：`########`(8×0x23) + pts(8B 大端微秒) + type(4B) + chn(4B) + len(4B 大端)。
- `type`：0=P / 1=I / 2=B / 3=音频 / 4=报警 / 5=二进制 / 6=PCM。
- 视频 payload 是 H264 Annex-B（标准 `00 00 00 01` 起始码）；音频 type=3 带 4 字节海思私有头 `00 01 64 00` 需剥离。
- **时间戳**：设备返回的时间戳是**东八区本地时间直接当 Unix time**，不要做 UTC 换算。在线回放的显示和查询都按设备墙钟编码，见 `device_stamp`。2026-12-26 真机验证，按 CST8 转换会把当天起点移到前一天 16 点，漏掉当天 16 点以后的录像。
- **录像分区**：物理磁盘上 DVR 私有格式分区；视频帧同样是 Annex-B H264（`01`=I 帧含 SPS/PPS，`00`=P 帧），音频 G726 带海思头 `00 01 a0`。

---

## 8. 已知坑（务必看，都是踩过的）

> ⚠️ **坑 #1（最高频）：threading.Thread 里不能用 QTimer.singleShot / 直接改 UI**
> 后台线程用的是 `threading.Thread`（不是 QThread），**没有 Qt 事件循环**，`QTimer.singleShot` 永不触发，
> 表现为"数据查到了但界面不刷新"。一律改用**类级 Qt Signal**（`.emit()` 跨线程自动排队到主线程）。
> 本项目所有后台回填 UI 都用这个模式，新加功能照抄。
>
> ⚠️ **坑 #2：PySide6 的 Signal 必须声明为类属性**
> `class X(QWidget): sig = Signal(str)` —— 放类体里。**不要**在 `__init__` 里 `self.sig = Signal(str)`，
> 那样拿到的是未绑定描述符，没有 `.connect()`，一调就崩。
>
> ⚠️ **坑 #3：GUI exe（console=False）中未捕获异常会被静默吞掉**
> 点了没反应又没报错时，先怀疑回调里有未捕获异常。关键槽函数加 try/except + 日志/弹窗。
>
> ⚠️ **坑 #4：batch 文件注释用英文/ASCII**
> 中文注释 + UTF-8 存盘，在 cmd（GBK 代码页）下会乱码，导致 batch 解析错乱。本项目 `native/build.bat` 全英文注释。
>
> ⚠️ **坑 #5：batch 里 for 引用含括号路径（如 `C:\Program Files (x86)`）**
> `)` 会误闭合 for 的括号块。用 `pushd` 进目录 + 相对 `dir`，或延迟展开规避（`native/build.bat` 已处理）。
>
> ⚠️ **坑 #6：32 位 DLL vs 64 位 Python**
> `DiskRead.dll` 是 32 位，64 位 Python 无法 ctypes 加载。必须走 `bridge.exe` 子进程桥接，不要试图直接 ctypes.
>
> ⚠️ **坑 #7：out_static 复制别漏**
> 打包产物在 `dist/`，交付前确认用的是最新时间戳的产物，历史上多次漏复制导致"跑的是旧版"。
>
> ⚠️ **坑 #8：停止播放后画面"又回来了"**
> `FrameBridge` 用 `Qt.QueuedConnection` 把解码帧投递到 GUI 线程。点停止时，解码线程
> 可能还有若干帧已 emit 但排队未处理 —— 清空后它们会把画面重新画上去（表现为"点了停止
> 但画面停在最后一帧，且没有任何提示文字"）。
> 解决：`FrameBridge.invalidate()` 递增「代数」并停收帧，`resume()` 恢复。**停止/清空画面
> 前必须先 `invalidate()`，开始播放前必须 `resume()`**，`_on_frame` 会丢弃代数不匹配的帧。
>
> ⚠️ **坑 #9：QGridLayout 切换分格后行列拉伸残留**
> `setRowStretch/ setColumnStretch` 不会因为移除了控件而自动清零。从 4 格切到 1 格时，
> 残留的 stretch 会把空间继续分给已不存在的行/列，表现为单画面只占左上角一小块而不铺满。
> 解决：先把 4×4 范围内所有行列 stretch 置 0，再给当前布局设 1（见 `video_grid.py`）。

---

## 9. 交接清单

**推荐方式：一条命令生成完整交接包**

```bat
python tools\make_src_zip.py
:: 产出 DvrMangerTool_src_<日期>.zip
```

该 zip 已包含**全部**可编译可运行所需内容：`cooclient/`、`native/`（含预编译 bridge.exe、
DiskRead SDK、源码、两种编译脚本）、`third_party/ffmpeg/`（FFmpeg 9.1 shared）、
`.toolchain/`（MinGW 32 位）、`tests/`、`tools/`、两个 spec、`setup.bat` / `run.bat` / `build.bat`、
`rthook_tempdir.py`、`app.ico`、`README.md`、`HANDOVER.md`、协议文档。

接手方解压后只需装 Python 依赖（`setup.bat`），即可 `run.bat` 运行、`build.bat` 打包。

**不必交接（产物/缓存）**：`build_dir/`、`build_static/`、`dist/`、`.venv/`、`__pycache__/`、
`*_portable.zip`、`DvrMangerTool_src_*.zip`、`snapshots/`、`*.log`、`native/*.obj`。

> ⚠️ 若改用 git 协作：`.toolchain/` 与 `third_party/ffmpeg/bin/*.{exe,dll}` 已在 `.gitignore` 排除
> （共约 565 MiB）。`git clone` 得到的工程**不完整**（缺 FFmpeg 与编译器），
> 请务必用上面的 `make_src_zip.py` 交接，或单独传输这两个目录。
