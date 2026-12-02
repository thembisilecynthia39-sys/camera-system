# Camera System：Jetson 多摄像头 3DGS 工作站

最后更新：2026-12-02

Camera System 是运行在 Jetson 上的多摄像头 3DGS 工作站。操作员可以采集物体的
八个视角，也可以直接导入已有的八张照片；应用通过 Wi-Fi 或有线网络把任务交给
WSL/Linux 上的 RX 重建服务，下载并校验模型，再在本机查看 3DGS、检查评估结果，
或制作模型展示图片和漫游视频。

本 README 是整个系统的操作入口。摄像头采集由 `multiwebcam` 提供，传输协议由
`Tx_Rx` 提供，3D 渲染由 `q3dviewer` 提供，顶层应用负责把它们组成完整工作流。

快速定位：[模块分工](#功能与仓库边界) · [安装启动](#快速开始) · [配置](#配置) ·
[使用场景](#使用流程) · [数据目录](#运行时目录) · [开发与测试](#开发与测试)。

## 系统流程

```text
Jetson 本机                                    WSL / Linux 重建服务（外部部署）

4 路 USB 摄像头 → 八视角采集 ─┐
                            ├→ 校验、打包 → 所选 HTTP 线路 → RX 接收与 3DGS 重建
已有的 8 张 JPG/JPEG ────────┘                                  │
                                                              ↓
历史任务 ← 本地任务状态       PLY 下载、SHA-256 校验 ← 模型与可选评估产物
                                      │
                         ┌────────────┴────────────┐
                         ↓                         ↓
                  结果查看 / Viewer Studio       评估结果
                  环绕、漫游、图片和视频导出      指标、柱状图、GT / Render
```

TX 指本仓库中的 Jetson 客户端，RX 指远端接收与重建服务。仓库包含客户端、协议模型
和结果展示，**RX HTTP 服务与 GaussianObject 训练程序需要另行部署**。对接接口见
[协议对齐记录](docs/releases/TX_RX_PROTOCOL_ALIGNMENT.md)和
[双通道传输说明](docs/development/WIRED_LAN_TX_RX.md)。

“八视角”指 `0°、45°、90°、135°、180°、225°、270°、315°` 八个采集角度，
当前硬件基线是四路摄像头。角度编号用于组织照片，物体或相机的实际位置由操作员调整。

## 界面概览

界面按“采集 → 重建 → 查看 → 评估”组织，共有七个一级页面。实时采集与
3D 查看使用深色操作面，配置、评估和任务页面使用浅色文档面。

| 页面 | 做什么 | 什么时候使用 |
|---|---|---|
| **01 采集工作台** | 多机位预览、单路聚焦、摄像头参数调整、拍照、录制和采集状态显示 | 连接摄像头、检查画面、拍摄重建照片或录制视频 |
| **02 传输与重建** | 接收采集任务或导入八张照片，选择网络线路，显示上传、远端重建、下载与校验进度 | 发起新重建，或继续失败、中断的任务 |
| **03 结果查看** | 加载本地 Gaussian PLY，调整视角和外观，编辑相机漫游并导出 | 检查模型、制作展示素材、打开已有 PLY |
| **04 评估结果** | 展示 RX 返回的 PSNR、SSIM、LPIPS、平均指标柱状图和八组 GT / Render 对照 | 查看同一任务的图像重建质量与较差视角 |
| **05 历史任务** | 显示任务状态、错误与结果位置，提供选择、重试、打开结果和任务目录等操作 | 重启后恢复任务、查找旧结果或定位失败阶段 |
| **06 设置** | 管理 RX 地址、数据目录、超时和日志级别，查看本机地址，验证 TCP 与 HTTP 通信 | 初次部署、切换服务地址、配置有线入口或排查连接 |
| **07 日志和环境诊断** | 展示应用日志，以及系统、依赖和运行环境检查结果 | 排查启动、依赖、摄像头组件或图形环境问题 |

采集工作台内的“监看总览”“录制采集”“系统设置”等是采集模块的内部视图。
完整重建流程以左侧的“传输与重建”“结果查看”“评估结果”页面为入口。

以下图片保留为早期无硬件界面基线，当前功能和页面数量以上表为准：

| 采集工作台 | 传输与重建 |
|---|---|
| ![等待摄像头的采集工作台](docs/images/ui/capture.png) | ![三阶段传输与重建工作流](docs/images/ui/transfer.png) |

原有截图基线、设计令牌、组件和可访问性约定见
[UI 设计系统](docs/development/UI_DESIGN_SYSTEM.md)。

## 支持平台

生产基线是：

- Jetson Orin Nano；
- JetPack 5.1.1、Ubuntu 20.04；
- Python 3.8；
- JetPack/Ubuntu 原生 PyQt5、OpenCV/GStreamer、CUDA、TensorRT 和
  OpenGL/EGL；
- 4 路 V4L2 USB 摄像头（3 路 USB2.0 + 1 路 USB3.0）；
- Jetson 能通过 HTTP 访问的 WSL 或 Linux 重建服务。

其他 Linux 环境可用于纯 Python 测试，但未作为摄像头、硬件解码或 OpenGL
发布目标。不要用 pip 版本的 Qt 或 OpenCV 覆盖 JetPack 原生组件。

## 功能与仓库边界

| 模块或目录 | 负责什么 | 对应场景或产物 |
|---|---|---|
| [`src/camera_system_app`](src/camera_system_app) | 统一 Qt 窗口、七个页面、任务编排、设置、历史、日志和后台线程 | 操作员使用的完整桌面工作站 |
| [`src/camera_system`](src/camera_system) | 跨模块共享的数据模型、服务接口与适配器 | 让应用通过统一契约调用采集、传输和查看能力 |
| [`multiwebcam`](multiwebcam/README.md) | V4L2 设备发现、身份匹配、预览、聚焦、参数控制、录制、八视角拍照、质量检查与目标检测 | JPEG、MP4、时间戳和采集元数据；可独立运行采集应用 |
| [`Tx_Rx`](Tx_Rx/README.md) | 八图任务清单与哈希、打包上传、重建状态查询、Range 下载、校验、回执及可选评估包接收 | 暂存任务、远端任务 ID、`3DGS.ply`、`evaluation.zip` 和本地结果清单 |
| [`3DGSviewer/q3dviewer`](3DGSviewer/q3dviewer/README.md) | Qt/OpenGL 查看器、Gaussian 渲染、相机控制及点云/网格工具 | 顶层结果页的 3D 视口；独立查看工具见该模块说明 |
| [`3DGSviewer/qt3d-experiments`](3DGSviewer/qt3d-experiments/README.md) | Qt3D 的 Gaussian、实例化、抗锯齿、环境光遮蔽和其他渲染实验 | 独立研究示例，生产查看器使用上面的 `q3dviewer` |
| [`scripts/reconstruction`](scripts/reconstruction) | 对已有 GT / Render 图像生成额外的质量诊断报告 | 主体区域误差、逐视角表格、裁剪对照图 |
| [`scripts/jetson`](scripts/jetson) | Jetson 安装、启动、环境诊断与发布脚本 | 部署设备、启动工作站、生成发布压缩包 |
| [`windows_port`](windows_port/README.md) | Windows 11 的安装、启动和窗口冒烟检查 | 无硬件的 Qt 界面验证入口 |
| [`config/examples`](config/examples)、[`requirements`](requirements/README.md) | 可分发配置模板与分层 Python 依赖 | 新设备初始化、运行时与开发环境安装 |
| [`resources`](resources)、[`packaging`](packaging) | 应用图标、桌面入口和部署资源 | 桌面启动与发布打包 |
| [`tests`](tests)、[`docs`](docs/README.md) | 顶层协议/工作流/界面测试，以及操作、开发和部署说明 | 回归验证、维护和问题定位；各能力包还保留自己的测试 |

顶层应用内部按职责分层：

| 目录 | 维护内容 |
|---|---|
| `domain/` | 采集、重建、查看和诊断的状态、事件、错误 |
| `application/` | 重建工作流、查看会话、漫游时间轴、播放和导出计划 |
| `infrastructure/` | 数据路径、日志、任务存储、视频编码、网络检查和能力适配器 |
| `workers/` | 后台照片导入、传输、模型加载及其他耗时任务 |
| `ui/` | 七个页面、可复用控件、主题和界面信号绑定 |
| `config/`、`bootstrap.py`、`main.py` | 配置读写、服务组装与命令行入口 |

依赖方向和文件放置约定见[架构与开发约定](docs/development/ARCHITECTURE.md)。

Jetson 的 `multiwebcam/src/PySide6/` 是基于系统 PyQt5 的兼容层，供应用统一导入 Qt API；
Windows 外壳使用实际的 PySide6 包。Jetson 安装应沿用系统 Qt 与项目兼容层。

## 快速开始

首次获取代码：

```bash
git clone https://github.com/thembisilecynthia39-sys/camera-system.git
cd camera-system
```

在 Jetson 桌面会话中，从仓库根目录执行：

```bash
./scripts/jetson/install.sh
./scripts/jetson/diagnose.sh
./scripts/jetson/run.sh
```

安装脚本会：

1. 检查并安装缺失的 apt 系统包；
2. 创建继承系统包的 `.venv-jetson`；
3. 安装 [`requirements/jetson.txt`](requirements/jetson.txt)；
4. 以 editable 模式安装顶层应用；
5. 初始化用户配置并安装桌面图标。

可用安装选项：

```bash
./scripts/jetson/install.sh --skip-system-packages
./scripts/jetson/install.sh --skip-python-deps
./scripts/jetson/install.sh --no-desktop
```

安装程序默认使用 PyPI。离线或局域网部署可临时指定镜像：

```bash
CAMERA_SYSTEM_PIP_INDEX_URL=http://镜像地址/simple \
  ./scripts/jetson/install.sh
```

安装不会修改 `~/.bashrc`。如果只需要常规 pip 入口，可使用：

```bash
.venv-jetson/bin/python -m pip install -r requirements.txt
```

只检查窗口、不连接摄像头和重建流程时，可以运行：

```bash
./scripts/jetson/run.sh --no-hardware --windowed
```

### Windows 11 Qt 外壳

如果当前只需要在 Windows 11 x64 上启动主窗口，请使用
[`windows_port/README.md`](windows_port/README.md)中的 PowerShell 安装和启动脚本：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\windows_port\install.ps1
.\windows_port\smoke_test.ps1
.\windows_port\run.ps1
```

这个第一阶段入口使用 Python 3.11 x64，并关闭摄像头、CUDA、GStreamer、
TensorRT 和重建服务初始化；完整 Jetson 硬件链路仍按上面的 Linux/Jetson
流程运行。

## 配置

首次安装会从
[`config/examples/settings.yaml`](config/examples/settings.yaml)生成：

```text
~/.config/camera-system/settings.yaml
```

先填写 Jetson 能访问的 RX 服务地址。有线入口按实际网络填写，下面的地址仅为示例：

```yaml
wsl_service_url: http://192.168.1.100:8000
wired_service_url: http://192.168.77.2:8000
health_path: /health
upload_path: /upload
upload_deduplication_confirmed: false
```

这里必须填写 Jetson 可访问的主机地址，不能填写 Jetson 自身的
`127.0.0.1`，也不能填写 WSL 文件路径。设置页可直接验证当前输入的地址，验证前无需保存：

- **验证 RX 端口**：检查 TCP 连接，成功后显示 TX 与 RX 的实际连接地址和端口。
- **验证 TX ↔ RX 通信**：检查原有 RX 地址的探测路径，默认 `/health`，要求 HTTP 200 且 JSON 中 `status=ok`。
- **验证有线 RX 通信**：检查有线 RX 地址对应的 HTTP 探测接口。

检查异步执行，最多等待 3 秒；结果显示耗时及失败原因。更改地址后需重新验证。
“更新传输与重建地址”只保存原有 RX 地址；有线地址和其他选项使用页面下方的
“保存设置”。主要配置项：

| 配置项 | 含义 | 示例默认值 |
|---|---|---|
| `capture_root` | 八视角采集输出目录 | `captures` |
| `transfer_staging_root` | 任务打包临时目录 | `runtime/staging` |
| `result_root` | 校验成功的 PLY 结果目录 | `result` |
| `wsl_service_url` | WSL/服务器 HTTP 根地址 | `http://192.168.1.100:8000` |
| `wired_service_url` | 有线 RX HTTP 根地址；使用网线传输前配置 | 空字符串 |
| `health_path` | RX 探测路径；RX 无此接口时可设为空 | `/health` |
| `upload_path` | 照片 ZIP 上传接口 | `/upload` |
| `upload_deduplication_confirmed` | RX 是否已确认按校验和持久去重并返回原任务 ID | `false` |
| `upload_timeout_seconds` | 上传总超时 | `300` |
| `request_timeout_seconds` | 普通 HTTP 请求超时 | `30` |
| `status_poll_interval_seconds` | 重建状态轮询间隔 | `2` |
| `reconstruction_timeout_seconds` | 重建轮询总超时 | `21600` |
| `download_timeout_seconds` | 下载总超时 | `600` |
| `max_ply_size_bytes` | 可接收 PLY 大小上限 | `2147483648` |
| `max_evaluation_size_bytes` | 可接收评估 ZIP 大小上限；未配置时使用代码默认值 | `2147483648` |

相对路径以仓库或发布目录为基准。也可以通过 `--config` 指定其他 JSON/YAML
配置，通过 `--project-root` 指定工作区根目录：

```bash
./scripts/jetson/run.sh --config /绝对路径/settings.yaml
```

三个配置文件的作用不同：

| 文件 | 谁读取 | 配置内容 |
|---|---|---|
| `~/.config/camera-system/settings.yaml` | 统一桌面应用与 Jetson 启动脚本 | 服务地址、输出目录、任务超时与日志；安装时由模板初始化 |
| 项目目录中的 `multiwebcam.toml` | 摄像头采集模块 | 设备身份、每路分辨率/帧率、像素格式、录制和推理后端 |
| `Tx_Rx/config.yaml` | 独立传输 CLI/API | `server_url`、`wired_server_url`、默认 `transport` 和独立暂存路径 |

桌面应用的服务配置以统一设置为准，独立 CLI 使用传入的 Tx_Rx 配置。
直接通过 Python 启动且没有指定配置时，应用路径层默认使用
`~/.config/camera-system/settings.json`；标准 Jetson 启动脚本会优先选用已安装的 YAML。

## 使用流程

### 场景一：使用摄像头拍摄新物体

1. 在“采集工作台”加载摄像头，先通过“监看总览”确认连接、画面、帧率和质量状态。
2. 需要调整某一路时进入聚焦视图，设置分辨率、帧率及摄像头支持的控制项。
3. 在“录制采集”中设置采集名称和目录，调整物体的实际朝向后点击“拍照”。
4. 按固定八个角度完成一轮拍摄；系统检查目标与画质、记录照片和元数据，并推进视角编号。
5. 完成的任务交给“传输与重建”，确认任务和线路后点击“上传并重建”。

多路 USB 摄像头独立采集，系统通过时间戳记录并评估时序关系。软件对齐不能替代硬件同步。
同一 USB2 Hub 上的三路摄像头会使用运行时 640×480 配置；高分辨率打开失败时也会尝试
640×480 降级，保存的设备配置保持原值。设备控制、目标检测和采集检查详见
[multiwebcam 使用说明](multiwebcam/README.md)。

### 场景二：已有八张照片，直接重建

1. 打开“传输与重建”，点击“选择八张照片”。
2. 选择八个不同、非空的 `.jpg` 或 `.jpeg` 文件。
3. 应用按文件名的自然数字顺序排序，例如 `1.jpg、2.jpg、…、8.jpg`，依次映射到固定八个角度。
4. 应用把副本保存到独立的 `manual-…` 暂存任务并校验；任务就绪后选择线路，再开始上传。

文件名无需带角度，原照片保留在原位置。照片需要按实际拍摄顺序命名；程序不会从图像内容中
自动恢复真实拍摄角度。此入口不要求连接摄像头。

### 场景三：选择 Wi-Fi 或网线传输

1. 在“设置 → 服务连接”保存两个 RX 地址，分别验证需要使用的入口。
2. 在“传输与重建 → 本任务传输线路”选择“Wi-Fi（HTTP）”或“网线（HTTP）”。
3. 核对显示的服务地址后启动任务。上传、重建请求、状态查询、模型与评估下载、ACK 使用同一所选入口。
4. 传输期间不能换线；失败后可以保留任务，手动换线再重试。

选线随任务保存，失败时不会自动切到另一条线路。两个地址应指向共享任务状态的同一 RX，
才能复用已成功上传的回执和远端任务 ID。上传交付结果不确定时，客户端先核对 RX，
避免盲目重复发送；只有 RX 已确认实现去重契约时，才启用 `upload_deduplication_confirmed`。
网络部署与恢复行为见[双通道传输说明](docs/development/WIRED_LAN_TX_RX.md)。

不使用桌面窗口时，可在仓库根目录运行独立传输 CLI。先设置 `Tx_Rx/config.yaml`
中的服务地址，再传入已完成的照片目录：

```bash
PYTHONPATH=Tx_Rx .venv-jetson/bin/python -m tx_rx.jetson_client.transfer \
  --capture-dir /绝对路径/已完成的八张照片目录 \
  --config Tx_Rx/config.yaml \
  --transport wired
```

`--transport wifi` 使用另一条已配置的入口。选择照片及任务打包的详细规则见
[Tx_Rx 使用说明](Tx_Rx/README.md)。

### 场景四：任务失败、中断，或重新打开旧结果

“传输与重建”展示上传、远端重建和下载校验三个阶段。客户端轮询远端进度，通过 Range
下载模型；SHA-256 校验通过后发布 `3DGS.ply`，并发送 ACK 回执。

在“历史任务”中选择任务可查看当前阶段和错误，失败或中断任务可以重试，完成任务可以
打开结果或任务目录。应用重启时会恢复持久化记录，将上次尚未完成的活动任务标为中断。
重试会利用已有任务身份、回执和有效下载进度；具体恢复位置取决于上次完成的阶段。

没有摄像头或 WSL 服务离线时，应用界面仍能启动；相关页面会显示可操作的
诊断信息。

### 场景五：查看已有 PLY，检查模型细节

在“结果查看”加载本地 Gaussian PLY，或从“历史任务”打开已有结果。
查看本地文件不要求连接摄像头或 RX。

在“参数 → 相机 → 导航模式”选择“轨道 Orbit”：右键拖动绕观察目标旋转，左键拖动
平移，滚轮缩放。鼠标到达窗口边缘后可松开再拖动，继续当前朝向；点击“适配”可恢复
模型中心和合适距离。“飞行 Fly”和 Shift＋右键用于原地转头，适合漫游导航。
操作细节见[鼠标自由环绕说明](docs/development/3DGS_MOUSE_ORBIT.md)。

结果页的本地 3DGS Viewer Studio 提供标准 Gaussian、外接球线框、外接球
实体和叠加四种显示模式。这四种模式共享同一份 GPU Gaussian 数据，切换时不重新加载 PLY。
外接球半径是 `3.0 × max(scale.x, scale.y, scale.z)`，其中 3.0 是可调的默认
sigma 倍数；该显示不会修改原始椭圆或 PLY。交互预览默认使用受控数量的球体，打开
“显示全部外接球”即可检查每一个 Gaussian 的球体实例；模型很大时建议使用高质量
导出查看完整结果。若球体 shader 在当前驱动上不可用，查看器会禁用球体选项并保留
标准 Gaussian 视图。视图面板还可打开地面网格、XYZ 坐标轴、场景包围盒、中心标记
和相机信息叠加；这些辅助线使用独立的 Core Profile 渲染通道，不会复制 Gaussian
数据。

标准 Gaussian 路径保留最高三阶球谐颜色并按视深排序。交互时，超过 12 万个 Gaussian
的模型使用排序后的最多 12 万点 DC 预览，松开控制后恢复完整质量；较小模型保留完整 SH。
渲染使用浮点颜色缓冲后再输出显示图像，相关滤波、透明合成与画面验证记录见
[渲染诊断说明](docs/development/3DGS_SUPERSPLAT_RENDERING_DIAGNOSIS.md)。

### 场景六：制作漫游、截图或模型展示视频

使用 Camera Director 创建漫游时，先移动到视角并点击“添加镜头”，再移动到下一
视角并再次添加；时间轴会自动连接前后视角。播放预览和最终渲染都按固定 FPS 使用
同一套确定性插值。相机面板支持 Orbit/Fly、飞行速度、可编辑的相机位置/目标点和
命名书签；工具栏提供前/后/左/右/上/下标准视角，时间轴可用当前视角更新镜头起点
或终点。窄窗口会在 Inspector 与时间轴之间切换，保证 3D 视口不被挤没。外观
面板的曝光、色调映射、球谐质量（DC 至 SH 3 阶）、对比度、饱和度和暗角会同步到
交互预览与最终输出，背景颜色也可直接编辑。导出支持当前视口、720p、1080p 或
自定义分辨率的 PNG 静帧、PNG 序列和 MP4；输出 FPS 会重新采样同一条时间
轴，确保视频时长和帧率一致。透明背景仅用于 PNG，MP4 优先走 Jetson GStreamer
H.264，必要时回退到 PyAV。导出对话框会显示 Gaussian 数量、估算 GPU 数据、
帧缓冲预算和编码后端；队列有界且不丢帧，取消或编码失败不会发布不完整文件。

查看器项目默认保存为 PLY 旁边同名的 `.splatview.json`，例如 `3DGS.splatview.json`，包含相机、时间轴、显示、
外观和渲染设置。加载时会校验 PLY 文件大小和 SHA-256；源文件发生变化时必须明确
选择是否加载旧设置。更完整的操作步骤见
[Jetson 用户指南中的 Viewer Studio 章节](docs/user/JETSON_USER_GUIDE.md#五-3dgs-viewer-studio漫游外接球和展示输出)。

### 场景七：查看重建评估和八个视角的图像对照

RX 提供评估产物时，客户端会在模型交付后下载、校验并解压 `evaluation.zip`。
“评估结果”页按当前任务展示：

- `results.json` 中的平均 PSNR、SSIM 和 LPIPS；
- RX 生成的 `metrics_bar.png` 柱状图；
- 视角选择器对应的八组 `gt/00000.png`～`00007.png` 与 `renders/` 同名图像。

这些指标、图像和图表由 RX 生成，桌面页面负责显示。评估是可选产物：RX 没有提供评估，
或评估下载校验失败时，已校验成功的 PLY 仍可使用，界面会显示评估不可用的原因。
从历史任务打开结果时，也会恢复已保存的评估上下文。文件与接口要求见
[Tx_Rx 评估产物契约](Tx_Rx/README.md#evaluation-artifact-contract)。

### 场景八：进一步定位主体边缘和较差视角

已有评估图像时，可在仓库根目录运行质量报告工具：

```bash
.venv-jetson/bin/python scripts/reconstruction/quality_report.py \
  /绝对路径/任务结果/evaluation \
  --output runtime/reconstruction-quality/report
```

工具输出 `quality.json`、`report.md` 和 `comparison.png`，分别保存逐视角及合并像素的
全图/主体误差、指标表和较差视角排序、GT/Render/误差裁剪对照。它计算 PSNR、MAE、MSE，
保留 RX 的原始产物，SSIM 和 LPIPS 仍使用 RX 提供的结果。

有参考分割掩码时加 `--masks /绝对路径/掩码目录`；没有时使用 GT 非黑区域近似主体，
报告会明确标注该口径。近似掩码会遗漏深色主体，输入视角上的分数也不能替代独立视角
的质量验证。计算口径和现有实验记录见[重建质量对照](docs/development/RECONSTRUCTION_QUALITY.md)。

### 场景九：只做监看、视频录制或标定素材采集

采集模块可以独立使用：普通录制输出各相机的 MP4 与统一 `timestamps.csv`；
勾选“外参标定”时输出到 `calibration/extrinsic/`，聚焦视图的内参录制输出到
`calibration/intrinsic/`。这些目录保存标定素材，标定计算流程由相应工具完成。
设备加载、录制后端和独立启动方法见[multiwebcam 使用说明](multiwebcam/README.md)。

### 场景十：部署检查、连接诊断和无硬件界面验证

检查本机依赖和运行环境时，使用“日志和环境诊断”或
`./scripts/jetson/diagnose.sh --json`。该诊断不会打开摄像头，也不会请求 RX；
远端端口和 HTTP 连通性在“设置”页验证，真实画面在“采集工作台”检查。
Windows 的无硬件窗口验证使用前面的 `windows_port` 入口。

## 取消、超时与安全退出

应用会把取消请求传播到采集、打包、传输、下载和查看器加载任务。失败或取消时，
保留任务状态与可恢复数据，清理不能复用的临时输出。各阶段的退出边界如下：

- 大型 PLY 在分块读取、转换和校验边界检查取消；正在执行的单个分块完成后
  才会退出；
- 摄像头发现使用可终止的 V4L2 子进程；驱动打开、预热和设备切换仍可能等到
  当前底层调用或超时边界；
- 文件复制、哈希和任务清单校验在分块边界取消；
- 元数据和 ACK 会在发请求前检查取消；已经发出的 HTTP 操作会在短观察窗口
  或网络超时后返回；
- ACK 带幂等键，重复提交不会代表应重复处理同一结果；
- 关闭窗口时应用先停止后台任务、释放摄像头和 OpenGL 资源，再完成退出。

超时是不可立即中断的系统调用和网络请求的最终退出边界。

## 运行时目录

标准 Jetson 安装使用以下目录；应用目录可通过统一配置调整，用户配置和状态目录遵循 XDG 设置：

| 内容 | 默认位置 |
|---|---|
| 用户配置 | `~/.config/camera-system/settings.yaml` |
| 应用日志 | `~/.local/state/camera-system/logs/camera-system.log` |
| 持久化任务与状态 | `~/.local/share/camera-system/tasks/<job_id>/task.json`、`status.json` |
| 摄像头设备配置 | 采集项目根目录的 `multiwebcam.toml` |
| 采集结果 | `captures/` |
| 视频录制与标定素材 | `recordings/`、`calibration/intrinsic/`、`calibration/extrinsic/` |
| 打包暂存 | `runtime/staging/` |
| 重建结果 | `result/` |
| 本地质量诊断报告 | 运行 `quality_report.py` 时通过 `--output` 指定 |

单个重建结果目录的典型内容如下，评估文件仅在 RX 提供且接收成功时存在：

```text
result/<capture_id>/<task_id>/
├── 3DGS.ply                 # 校验成功的模型
├── result_manifest.json     # 本地结果身份和校验信息
├── 3DGS.splatview.json      # 保存查看器项目后生成
├── evaluation.zip          # RX 评估包
└── evaluation/
    ├── results.json        # RX 平均质量指标
    ├── metrics_bar.png     # RX 指标柱状图
    ├── gt/                 # 八张参考图像
    └── renders/            # 八张对应的渲染图像
```

采集图片、视频、PLY、日志、模型权重、虚拟环境和 staging 内容均为本机数据，
不应提交到 Git。

## Python 依赖

| 安装目标 | 文件 |
|---|---|
| Jetson 生产运行时 | [`requirements/jetson.txt`](requirements/jetson.txt) |
| 仓库根目录常规入口 | [`requirements.txt`](requirements.txt) |
| 开发与测试 | [`requirements/dev.txt`](requirements/dev.txt) |

完整边界见 [Python 依赖说明](requirements/README.md)和
[Jetson 依赖策略](docs/development/JETSON_DEPENDENCIES.md)。生产环境故意不
包含 pip PySide6、PyQt5、OpenCV、CUDA、TensorRT、Torch 和 ONNX。

## 开发与测试

安装开发依赖：

```bash
.venv-jetson/bin/python -m pip install -r requirements/dev.txt
```

顶层完整测试：

```bash
.venv-jetson/bin/python -m pytest
```

在 Jetson 上执行不依赖真实摄像头与桌面 OpenGL 的测试：

```bash
QT_QPA_PLATFORM=offscreen \
  LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0 \
  .venv-jetson/bin/python -m pytest -q -m 'not hardware and not hardware_gl'
```

快速验证 Qt 无关的协议与架构：

```bash
.venv-jetson/bin/python -m pytest tests/protocol tests/test_architecture.py
```

子项目测试：

```bash
(cd Tx_Rx && ../.venv-jetson/bin/python -m pytest -q)
(cd multiwebcam && \
  QT_QPA_PLATFORM=offscreen \
  LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0 \
  PYTHONPATH=src ../.venv-jetson/bin/python -m pytest -q)
```

`tests/protocol/` 检查共享模型与能力接口，`tests/app_shell/` 检查 Qt 页面和完整任务工作流，
`tests/reconstruction/` 检查本地质量报告。传输测试会启动本机回环 HTTP 服务，执行环境需要
允许本地 socket。上面的 `libGLdispatch` 路径用于 Jetson arm64，其他平台按本机图形环境设置。

真实摄像头和 OpenGL 验证必须在 Jetson 图形会话中执行。无 X11 的 SSH 会话
只能运行非硬件测试和 `--diagnose`。

命令行入口：

```bash
./scripts/jetson/run.sh --help
./scripts/jetson/run.sh --version
./scripts/jetson/diagnose.sh --json
```

## 发布

生成 Jetson arm64 发布目录、压缩包和 SHA-256 文件：

```bash
./scripts/jetson/release.sh
```

自定义输出目录：

```bash
./scripts/jetson/release.sh --output /绝对路径/dist
```

发布流程和验收清单见
[Jetson 发布说明](docs/releases/JETSON_RELEASE.md)。

## 常见问题

- **诊断提示 GStreamer 不可用**：卸载 pip 的 `opencv-python*`，重新运行
  安装脚本，确保 `cv2` 来自 JetPack/Ubuntu。
- **Qt 提示无法加载 xcb**：确认在本机桌面会话运行，并检查
  `libxcb-xinerama0`、`libxcb-xinput0` 和 Qt 平台插件路径。
- **OpenGL 黑屏或 TLS block 错误**：使用 `scripts/jetson/run.sh` 启动；
  它会在 aarch64 上预加载系统 `libGLdispatch.so.0`。
- **WSL 连接失败**：确认服务监听 `0.0.0.0`、Jetson 能访问目标 IP、端口和
  防火墙已放行。
- **PLY 下载或校验失败**：检查磁盘空间、服务端长度和 SHA-256 元数据后重试；
  只有校验成功的结果才会发布。
- **`pip check` 报 `testresources`、`onnx` 或 Qt 版本不一致**：这些可能来自
  继承的 Ubuntu/NVIDIA 包或可选工具。以 `./scripts/jetson/diagnose.sh`
  的核心依赖结果为验收依据。
- **窗口关闭仍需短暂等待**：应用正在等待当前驱动、文件分块或网络超时边界，
  不要强制断电；日志会记录停止进度。

## 文档

- [Jetson 用户操作说明](docs/user/JETSON_USER_GUIDE.md)
- [Windows 11 Qt 外壳安装与启动](windows_port/README.md)
- [Wi-Fi / 有线配置、任务选线与 RX 对接](docs/development/WIRED_LAN_TX_RX.md)
- [评估产物接口与目录结构](Tx_Rx/README.md#evaluation-artifact-contract)
- [重建质量报告与计算口径](docs/development/RECONSTRUCTION_QUALITY.md)
- [3DGS 鼠标自由环绕](docs/development/3DGS_MOUSE_ORBIT.md)
- [3DGS 渲染诊断与验证记录](docs/development/3DGS_SUPERSPLAT_RENDERING_DIAGNOSIS.md)
- [架构与开发约定](docs/development/ARCHITECTURE.md)
- [UI 设计系统与截图基线](docs/development/UI_DESIGN_SYSTEM.md)
- [全部文档索引](docs/README.md)
- [multiwebcam 文档索引](multiwebcam/docs/README.md)
- [Tx_Rx 当前实现报告](Tx_Rx/markdown/TX纯Python_HTTP客户端实现报告.md)
- [q3dviewer 发布与工具说明](3DGSviewer/q3dviewer/docs/release.md)

开发过程中的 `status`、审查报告和实现报告是特定时点的记录；用户安装和
运行方式以本 README、用户操作说明及发布说明为准。
