# TX 评估结果接入 Qt 应用设计

## 状态

已获用户确认。本设计覆盖 TX/Qt 接收 RX 评估结果、保存评估文件及在现有结果页展示的完整流程。

## 背景与目标

RX baseline 会在训练视角上生成：

```text
train/ours_2000/
├── gt/00000.png ... 00007.png
├── renders/00000.png ... 00007.png
├── results.json
└── metrics_bar.png
```

`results.json` 保留 `PSNR`、`SSIM`、`LPIPS` 字段；`metrics_bar.png` 是 baseline 根据本次平均指标生成的总体柱状图。RX 将这些文件打包为独立的 `evaluation.zip`，TX 下载并保存。TX 不重新计算指标，也不重新生成图表。

本次 TX 目标：

1. 扩展协议模型，描述评估 ZIP 的 metadata 和 ACK。
2. 以 Range 分块方式下载并校验 `evaluation.zip`。
3. 安全解压并验证固定文件集合、数量、路径和指标 JSON。
4. 将评估结果持久化到现有任务目录和任务状态。
5. 增加独立的“04 · 评估结果”主导航页，并在现有“结果查看”页保留评估状态提示和快捷入口。
6. 在菜单 04 中展示柱状图、三个平均指标和 8 组 GT/Render 对比。
7. RX 没有评估接口或评估结果时，PLY 仍可成功完成和查看。

## 非目标

- 不在 TX 端计算 PSNR、SSIM 或 LPIPS。
- 不在 TX 端生成或修改 `metrics_bar.png`。
- 不重新渲染 GT/Render。
- 不改变现有 PLY 的下载、校验、ACK 协议。
- 不在本次工作中修改 RX 服务端代码。
- 评估页面不改变 PLY 查看器和传输流程；结果页只保留摘要和快捷入口。

## 设计决策

### 交互入口

采用“主导航 04 评估结果页 + 结果查看页摘要/快捷入口”，而不是把完整评估内容永久嵌入 3D 视口。

理由：

- 保持现有 PLY 查看器的空间和交互不变；
- 评估是结果查看的附属内容，入口与 PLY 位于同一工作流；
- 独立页面适合放置较大的图表和 GT/Render 图片；
- 结果页摘要让用户快速确认评估包是否已到达，完整内容集中在菜单 04。

当前界面假设为 Jetson Linux 桌面环境、矩形窗口、最小约 `1024×680`、默认约 `1600×900`，中文界面，鼠标和键盘输入。新 UI 复用当前 PySide6 Widgets、QSS、语义颜色和 `MetricCard`。

### 结果传输关系

PLY 与评估结果是同一任务下的两个独立 artifact：

```text
GET /result/<task_id>/metadata
GET /result/<task_id>
POST /result/<task_id>/ack

GET /result/<task_id>/evaluation/metadata
GET /result/<task_id>/evaluation
POST /result/<task_id>/evaluation/ack
```

PLY 是核心结果；评估结果是附加结果。评估不可用或传输失败不能删除或使 PLY 失效。

### 评估包契约

`evaluation.zip` 的根目录固定为：

```text
gt/00000.png ... gt/00007.png
renders/00000.png ... renders/00007.png
results.json
metrics_bar.png
```

不得包含 `train/ours_2000/`、任务绝对路径、`..` 路径或符号链接。`results.json` 至少包含三个有限数值字段：

```json
{
  "SSIM": 0.91,
  "PSNR": 24.1,
  "LPIPS": 0.12
}
```

TX 保存原始 JSON，不改名为 `metrics.json`。

## 数据模型设计

### 协议模型

在 `Tx_Rx/tx_rx/protocol/models.py` 增加：

```python
class EvaluationMetrics(StrictModel):
    SSIM: float
    PSNR: float
    LPIPS: float


class EvaluationMetadata(BaseModel):
    magic: str
    version: str
    message_type: str
    task_id: str
    capture_id: str
    filename: str
    file_size: int
    sha256: str
    chunk_size: int
    chunk_count: int
    created_at: Optional[datetime] = None
    gt_count: int
    render_count: int
    metrics_filename: str
    metrics_chart_filename: str
    metrics: EvaluationMetrics


class EvaluationAck(BaseModel):
    message_type: str
    task_id: str
    capture_id: str
    acknowledged_at: Optional[datetime] = None
```

评估 metadata 必须满足：

- `magic == "GOBJ"`；
- `version == "1.0"`；
- `message_type == "evaluation_result"`；
- `filename == "evaluation.zip"`；
- `metrics_filename == "results.json"`；
- `metrics_chart_filename == "metrics_bar.png"`；
- `gt_count == 8`；
- `render_count == 8`；
- `chunk_count == ceil(file_size / chunk_size)`；
- `task_id` 和 `capture_id` 与当前任务一致；
- `sha256` 为 64 位小写十六进制字符串。

RX 可能返回额外字段，TX 模型继续采用 `extra="ignore"` 兼容；身份、协议常量、文件名和大小范围由客户端显式校验。

### 本地任务模型

在 `ReconstructionJob` 增加以下可选持久化字段：

```text
evaluation_archive_path: Optional[Path]
evaluation_path: Optional[Path]
evaluation_size: int
evaluation_sha256: Optional[str]
evaluation_metrics: Optional[Dict[str, float]]
evaluation_error: Optional[str]
evaluation_acknowledged_at: Optional[str]
```

`evaluation_path` 指向解压后的 `evaluation/` 目录；`evaluation_archive_path` 指向本地 `evaluation.zip`；`evaluation_metrics` 保留 JSON 中的 `PSNR`、`SSIM`、`LPIPS`。

`ResultAvailableEvent` 增加可选评估目录和指标，使 Qt 绑定可以在任务完成时打开评估窗口，而无需重新扫描远端。

## 本地目录与原子性

在现有 `task_nested` 结果布局下保存：

```text
<result_root>/<capture_id>/<task_id>/
├── 3DGS.ply
├── evaluation.zip
├── evaluation/
│   ├── gt/
│   ├── renders/
│   ├── results.json
│   └── metrics_bar.png
└── result_manifest.json
```

下载使用 `evaluation.zip.part`，全部分块、完整文件大小和 SHA-256 校验通过后原子发布为 `evaluation.zip`。解压到同级临时目录，完成成员校验后原子发布为 `evaluation/`。不在校验前覆盖已存在的有效评估目录。

重复下载必须幂等：如果本地 ZIP、解压目录、大小、SHA-256 和内容均有效，则直接复用；如果存在不一致的最终文件，不得静默覆盖，应使用临时文件完成新的完整发布。

## 客户端模块设计

新增 `Tx_Rx/tx_rx/jetson_client/evaluation.py`，将评估流程与 PLY 流程分离，同时复用 Range 下载的通用校验逻辑。

对外提供以下职责明确的函数：

```python
def get_evaluation_metadata(
    task_id: str,
    capture_id: str,
    config: TxRxConfig,
    session: Optional[Any] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> Optional[EvaluationMetadata]:
    ...


def download_evaluation(
    metadata: EvaluationMetadata,
    config: TxRxConfig,
    session: Optional[Any] = None,
    cancel_check: Optional[CancelCheck] = None,
    progress_callback: Optional[ProgressCallback] = None,
) -> EvaluationDownloadResult:
    ...


def acknowledge_evaluation(
    metadata: EvaluationMetadata,
    result: EvaluationDownloadResult,
    config: TxRxConfig,
    session: Optional[Any] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> EvaluationAck:
    ...
```

`get_evaluation_metadata()` 对 RX 的 HTTP 404/409 unavailable 响应返回 `None`；网络错误、身份错误、模型错误和不符合协议的 2xx 响应必须抛出明确异常。

`download_evaluation()` 必须完成：

1. 评估 ZIP 的 Range 分块下载；
2. Range 响应头、分块 SHA-256、完整文件大小和完整文件 SHA-256 校验；
3. 安全 ZIP 成员校验；
4. `results.json` 解析和指标校验；
5. PNG 文件存在性、数量和非空校验；
6. 原子保存 ZIP 和解压目录；
7. 返回评估目录、ZIP 路径、SHA-256、大小和指标。

## 重建工作流设计

`ReconstructionWorkflow._execute()` 的结果阶段调整为：

```text
等待远端 finished
    ↓
下载并校验 PLY
    ↓
发布 PLY 本地文件
    ↓
发送 PLY ACK
    ↓
查询 evaluation metadata
    ├── 404/409：记录评估不可用，继续完成任务
    └── 成功：下载、解压、校验 evaluation.zip
                    ↓
                发送 evaluation ACK
    ↓
持久化 COMPLETED 和 result_manifest.json
```

评估相关状态沿用现有 `DOWNLOADING`、`VERIFYING`、`ACKNOWLEDGING` 状态，通过 `stage_message` 区分“下载 PLY”和“下载评估结果”，避免无必要地扩展状态机。

最终任务状态规则：

- PLY 成功、评估成功：`COMPLETED`，无 `evaluation_error`；
- PLY 成功、RX 无评估：`COMPLETED`，`evaluation_path=None`，写入可读的 `evaluation_error`；
- PLY 成功、评估校验/下载失败：`COMPLETED`，保留 PLY，写入 `evaluation_error`；
- PLY 失败：沿用现有失败流程。

已有已完成任务的快速返回必须继续校验 PLY 完整性。若本地已存在有效评估目录，事件带出评估信息；若没有评估，快速返回不应因为评估缺失而使旧任务失败。

## Qt 界面设计

### 结果页入口

在 `ViewerToolbar` 增加一个“评估”按钮和 `evaluation_requested` 信号。`ResultViewerPage` 负责：

- 根据当前任务是否有有效 `evaluation_path` 控制按钮状态；
- 提供 `set_evaluation(...)` 和 `show_evaluation(...)`；
- RX 无评估时显示非阻塞提示“评估结果暂不可用”；
- PLY 加载和评估查看相互独立。

按钮应支持鼠标、键盘焦点和明确的 accessible name。评估不可用时，按钮禁用但原因通过状态文字表达，不依赖颜色单独传达状态。

### EvaluationDialog

新增 `src/camera_system_app/ui/widgets/evaluation_dialog.py`，使用 Qt Widgets 原生控件，不引入新的图表或图像依赖。

布局从上到下：

1. 标题和任务标识；
2. `metrics_bar.png` 预览，使用 `QScrollArea` 或按窗口尺寸等比缩放；
3. 三个 `MetricCard`：PSNR、SSIM、LPIPS；
4. 视角选择 `QComboBox`，提供 0 至 7；
5. GT 与 Render 并排图片区域；
6. 图片缺失时显示明确的空状态和文件路径。

指标卡显示原始结果的小数值，不在 Qt 端做归一化。GT/Render 图片按窗口可用空间等比缩放，不拉伸变形；窗口较小时允许滚动。对话框支持 Escape 关闭，焦点顺序遵循标题、视角选择、图片区域、关闭按钮的阅读顺序。

### Qt 数据绑定

`ReconstructionBindings` 在任务完成事件中向 `ResultViewerPage` 传递评估目录和指标；历史任务打开结果时从持久化 `ReconstructionJob` 恢复同样的信息。网络下载、ZIP 解压和 SHA-256 计算全部留在 `TransferWorker` 所在线程，不在 Qt 主线程执行。

## 配置设计

在 `TxRxConfig` 增加：

```text
max_evaluation_size_bytes: int = 2147483648
```

从现有配置文件读取；缺失时使用默认值。`AppSettings` 及其默认值、序列化/反序列化同步增加该字段，设置页第一版不增加单独控件，避免扩大设置界面范围。

## 错误处理

错误分为三类：

1. **评估不可用**：RX 返回 404/409，任务完成，UI 显示评估不可用。
2. **评估内容非法**：ZIP 路径穿越、文件缺失、数量错误、指标字段错误、PNG 无效，保留 PLY，写入具体 `evaluation_error`，不发布不完整的最终评估目录。
3. **传输错误**：超时、取消、Range 头错误、分块哈希错误、整包哈希错误，保留 `.part` 以支持诊断，不发布最终 ZIP；PLY 仍保持可用。

所有错误信息必须包含任务 ID 或评估上下文，不能把服务器绝对路径作为用户唯一提示；详细路径写入日志，用户提示使用中文可读描述。

## 测试设计

### 协议与下载

修改或新增：

```text
Tx_Rx/tests/test_models.py
Tx_Rx/tests/test_evaluation.py
Tx_Rx/tests/test_http_protocol.py
```

覆盖：

- 正确 metadata 解析；
- task/capture 身份不匹配；
- 404/409 unavailable；
- Range 多分块下载；
- 分块哈希错误；
- 整包哈希错误；
- 文件大小超限；
- ZIP 成员路径穿越；
- 缺失 GT、Render、results.json 或 metrics_bar.png；
- GT/Render 数量和文件名错误；
- 指标字段缺失、类型错误或非有限值；
- 重复下载幂等；
- evaluation ACK payload 和服务端响应。

### 工作流

修改：

```text
tests/app_shell/test_reconstruction_workflow.py
```

覆盖：

- PLY 和评估均成功时的完整流程；
- RX 无评估接口时仍完成 PLY 流程；
- 评估 ZIP 校验失败时任务仍保留有效 PLY；
- `ReconstructionJob` 和 `result_manifest.json` 正确持久化；
- 已完成任务恢复后能读取评估目录和指标；
- 下载工作在线程中执行。

### Qt 界面

新增或修改：

```text
tests/app_shell/test_evaluation_dialog.py
tests/app_shell/test_ui_design_system.py
tests/app_shell/test_viewer_project_integration.py
```

覆盖：

- 评估按钮在有/无评估目录时的状态；
- 指标卡显示 PSNR、SSIM、LPIPS；
- metrics_bar.png 能加载；
- 视角 0～7 切换后 GT/Render 路径同步；
- 缺图时显示空状态；
- Escape 可关闭对话框；
- 现有 PLY 查看器行为不回归。

## 验收标准

功能完成必须满足：

1. RX 提供评估接口时，TX 自动下载并校验 `evaluation.zip`。
2. 本地同时保留 `3DGS.ply`、`evaluation.zip` 和解压后的评估目录。
3. Qt 结果页能打开评估对话框。
4. 对话框显示 `metrics_bar.png`、PSNR、SSIM、LPIPS。
5. 对话框能切换并查看 8 组 GT/Render。
6. RX 没有评估接口时，现有 PLY 流程完全可用。
7. 所有新增文件校验、传输和 UI 错误都有可读提示。
8. 新增测试通过，现有测试全部通过。
