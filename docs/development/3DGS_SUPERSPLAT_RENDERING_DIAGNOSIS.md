# 3DGS 显示差异的 GPU 诊断

日期：2026-10-21。对象：当前工作区内嵌 q3dviewer 与本地 SuperSplat 2.32.5 / PlayCanvas 2.21.4 的固定画面对比。

已验证的主要差异是屏幕空间滤波尺度、透明度补偿与截断、颜色累积精度之间的联合作用。保存的 ACES 外观会额外改变观感，但关闭 ACES 后仍有上述差异。

诊断完成后，已按用户授权将验证有效的组合应用到生产 shader、实时查看和导出路径。模型和已保存的查看器外观保持原样。下文先保留受控诊断过程，末尾记录正式修复及验证结果。

## 控制条件和复现

- 模型：`result/book3DGS.ply`，57,602 个高斯，三阶 SH 存储布局（48 个颜色系数）。2026-11-02 复核原始 PLY 后确认：有效非零系数最高为 SH1，SH2、SH3 系数均为零。
- 使用已保存的 SuperSplat view / projection / model 矩阵、1280×829 输出和黑色背景，覆盖主视角、另一侧视角、远景三个条件。
- 诊断阶段的 OpenGL 在 NVIDIA Tegra Orin 上通过 EGL pbuffer 离屏运行，使用 GaussianItem、加载器、compute shader、排序器和绘制路径；正式修复后另用真实 Qt 窗口和应用结果页验证。
- SuperSplat 参考为 2026-09-23 保存的该版本截图，不是本次重新抓取的在线最新版。参考图按 alpha 合成到黑底。
- 新离屏基准与三个旧 OpenGL 基准的 RGB 均逐像素一致，平均绝对差为 0，确认实验重现了原始差异。
- 单项实验仅替换诊断进程内的 shader 字符串或 FBO 颜色格式，不改写生产文件。正式修复前的 shader 已冻结在 `production/before-source/`，诊断脚本优先读取该副本，因此修复后仍能复现旧基准和消融实验。

诊断入口：[probe_render.py](../../runtime/supersplat-local/comparison/deep/probe_render.py)。它保存全部变体和 [metrics.json](../../runtime/supersplat-local/comparison/deep/metrics.json)。

```bash
.venv-jetson/bin/python runtime/supersplat-local/comparison/deep/probe_render.py
.venv-jetson/bin/python runtime/supersplat-local/comparison/deep/make_figures.py
```

第一个命令需要 NVIDIA 设备访问权限。第二个命令只生成比较图。

## 1. 同为 +0.3，实际像素滤波尺度不同

本地的像素焦距是 `projection[0,0] * width / 2`，而该版本 PlayCanvas 的协方差计算使用 `projection[0,0] * width`。

在已对齐的主视角中，这两个值分别是约 834.064 和 1668.129。协方差随焦距平方变化，所以 PlayCanvas 的中间协方差为本地的四倍；其顶点偏移换回实际像素时又缩小一半。高斯本体的投影大小因此一致，但在中间单位中直接加入的 `0.3` 不能按相同的像素方差理解。

设没有滤波时本地实际像素协方差为 C：

```text
本地有效协方差：       C + 0.300 I
SuperSplat 有效协方差：(4 C + 0.300 I) / 4 = C + 0.075 I
```

额外滤波项的标准差分别是 sqrt(0.3)=0.548 像素和 sqrt(0.075)=0.274 像素。这里的“两倍”指额外滤波核的标准差，并非所有高斯的整体尺寸扩大两倍。细小高斯受这一差异影响尤其明显。

依据：本地 [像素焦距](../../3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_item.py)、[协方差滤波](../../3DGSviewer/q3dviewer/q3dviewer/shaders/gau_prep.glsl) 和 [像素到 NDC 的转换](../../3DGSviewer/q3dviewer/q3dviewer/shaders/gau_vert.glsl)，以及本地 PlayCanvas 的 `gsplatCorner.js` 和 `renderer.js`。官方 [gsplatCorner](https://github.com/playcanvas/engine/blob/main/src/scene/shader-lib/glsl/chunks/gsplat/vert/gsplatCorner.js) 也可用于检查这一单位约定，但本次实验以本地固定版本为准。

只把本地方差改为 0.075，主体平均像素差由 3.018 降到 2.904，说明滤波尺度确有影响，但单改这一项不足以对齐整条渲染链路。

## 2. 透明度补偿与阈值会让完整高斯不再贡献任何片元

本地总是执行：

```text
alpha *= sqrt(det(C) / det(C + 0.3 I))
```

小面积或细长高斯的行列式很小，补偿会显著降低其透明度。片元阶段接着丢弃 `alpha_prime < 1/255` 的像素。若高斯的峰值透明度已低于该阈值，其整个 footprint 都不会贡献画面。

直接读取实际 GPU preprocess SSBO 得到：

| 视角 | 投影高斯数 | 补偿后峰值 alpha < 1/255 | 关闭补偿后低于同一阈值 |
|---|---:|---:|---:|
| 主视角 | 57,602 | 25,599 | 22 |
| 另一侧 | 57,602 | 23,836 | 22 |
| 远景 | 57,602 | 34,518 | 22 |

主视角的透明度补偿系数中位数约为 0.0305，远景约为 0.00628。因此即便统计显示“全量高斯”，实际仍有很多高斯被这条规则消掉。这些数量不能直接换算成画质损失比例。

作为参考的 SuperSplat 材质没有开启 `GSPLAT_AA`，普通 forward pass 也没有本地同等的 `1/255` 丢弃与 `0.99` 上限。其 pick pass 有阈值，但不能用来解释普通显示画面。

单独关闭补偿使主视角差异从 3.018 变为 3.099，反而略增；同时对齐滤波方差后则降到 2.353。这证明需要联合对齐这些规则，不能将补偿开关本身判定为适合所有模型的错误。训练时使用的滤波策略仍应纳入最终产品设置。

## 3. 8 位逐层混合会继续损失微弱贡献

本地基准使用 RGBA8 颜色缓冲，参考版本的 SuperSplat 使用 RGBA16F。若每层混合后的目标颜色立即被量化到 8 bit，许多很弱的贡献可能在累积过程中被舍入掉；最后才把浮点累积结果转成显示颜色，会有不同结果。

单独换成 16F 的收益不稳定。但对齐滤波方差、关闭补偿并移除上述 alpha 限制之后，从 8 bit 换成 16F 的三组差异分别从 2.252→1.517、1.805→1.411、2.718→1.997，表明它在恢复微弱贡献后成为重要因素。

## 实测结果

这里的指标是固定对象掩码内 RGB 通道的平均绝对差，单位为 0–255 中的通道级差；越小表示越接近该参考图，不等于通用画质评分。所有变体使用参考图或原始基准任一 RGB 通道 >5 的同一掩码，避免黑色背景稀释误差。

| 实验 | 主视角 MAE | 另一侧 MAE | 远景 MAE |
|---|---:|---:|---:|
| 当前中性外观基准 | 3.018 | 2.931 | 4.743 |
| 当前基准启用 ACES | 12.477 | 12.220 | 13.216 |
| 只改滤波方差 0.075 | 2.904 | 2.860 | 4.640 |
| 只关闭透明度补偿 | 3.099 | 3.075 | 4.991 |
| 只移除 alpha 丢弃/上限 | 2.917 | 2.538 | 4.139 |
| 只改 RGBA16F | 3.006 | 3.028 | 4.973 |
| 滤波方差 0.075 + 关闭补偿 | 2.353 | 2.199 | 3.224 |
| 上述组合 + 移除 alpha 丢弃/上限 | 2.252 | 1.805 | 2.718 |
| 上述组合 + RGBA16F | **1.517** | **1.411** | **1.997** |

最后一行相对中性基准的 MAE 降低约 49.7%、51.8%、57.9%；主体通道差异 P95 从 10/8/15 降到 5/4/5。它仍保留本地的 RGB 上限截断，与 SuperSplat 不是逐像素等价的实现。

比较图：[固定模型和相机的主体裁剪](../../runtime/supersplat-local/comparison/deep/comparison.png)。裁剪为观察而放大，指标均来自原始分辨率。

## 已检查且不支持作为当前主因的项目

- **全质量排序方向或越界**：读取 GPU 深度与排序 SSBO，三个视角的逆序和无效索引数均为 0。
- **交互抽样与 SH 阶数**：57,602 低于 120k 预算，本次静态实验读取全部 SH 字段并按三阶上限求色。较大模型仍有单独的交互预览策略，不能用本次静态结论解释所有模型的拖动表现。
- **SuperSplat 数据量化**：在诊断副本上模拟 float16 基础颜色/透明度/尺度/四元数，以及高阶 SH 的 11/10/11-bit 编码，对已对齐路径的 MAE 影响约千分位。
- **分桶排序**：直接运行本地 PlayCanvas 自带 SortWorker，将其索引上传到诊断 SSBO。相对精确排序，已对齐路径的 MAE 改变量小于 0.02，未解释主要差异。
- **逆协方差片元计算的数值稳定性**：把片元改为特征轴 UV 上的 `8*dot(uv,uv)`，与本地逆协方差求 Mahalanobis 距离的 MAE 差异小于 0.0001，未支持它是本模型的主因。
- **高亮提前截断**：主视角有 1,421 个高斯的求色值超过 1，但单独解除 RGB 上限截断的效果不稳定；在组合实验中也不是继续降低平均差异的因素。因此不能将其视为本次主要根因。

## 正式修复与验证

已同时应用以下修改：

- 预处理使用实际像素方差 0.075，保留源 alpha，去掉无条件行列式透明度衰减。
- 片元保留低于 1/255 的微弱贡献，去掉 0.99 alpha 上限，保留 `exp(-4)` 几何核截断、预乘混合、SH 和现有颜色外观处理。
- `GaussianItem` 请求 RGBA16F 场景颜色。实时画面复用相同尺寸的浮点 FBO，窗口缩放时重建，呈现时复制颜色和深度到 Qt FBO；导出也使用相同浮点累积。
- Qt 文字及 XYZ 标签使用绑定到当前场景/导出目标的 `QOpenGLPaintDevice`，避免 QPainter 重定向到 widget 后被最终场景覆盖。标签位置随导出尺寸与屏幕 DPR 计算。
- FBO 在当前 OpenGL 上下文中释放。现有投影、排序、交互质量策略和保存的外观保持不变。

通过未经诊断替换的正式 `paintGL()` / `render_to_array()` 采集得到：

| 视角 | 修复前 MAE | 正式修复 MAE | MAE 降低 | 实时/导出最大通道差 |
|---|---:|---:|---:|---:|
| 主视角 | 3.018 | **1.516** | 49.8% | 1 |
| 另一侧 | 2.931 | **1.409** | 51.9% | 1 |
| 远景 | 4.743 | **1.995** | 57.9% | 1 |

上述对比均使用中性外观控制变量。真实应用加载 `book3DGS.splatview.json` 时仍恢复用户保存的 ACES；已在验证前后检查文件 SHA-256 未变化。

验证结果：

- 6 项新增 GPU 回归先复现旧路径问题，再验证滤波、alpha、低透明度重叠、透明导出、缩放、深度保留、资源释放及文字叠加；与 4 项原有 GPU 测试合计 **10 passed**。
- 应用测试 **283 passed、10 skipped**；跳过项就是已单独在 NVIDIA 上通过的 GPU 测试。只有环境依赖的弃用警告。
- 另外两个本地 PLY（54,847 / 55,237 个高斯）均通过正式适配器显示检查。
- 真实 `MainWindow` 的“03 结果查看”页通过异步加载、拖动/松手、XYZ 标签/网格、窗口缩放和 640×480 导出。拖动时该模型仍绘制 57,602 个高斯、保持三阶计算上限，排序未暂停；松手后结束交互。
- 浮点目标纹理格式经实际 GPU 查询为 `GL_RGBA16F`，深度复制和清理经像素/资源查询验证。

正式验证脚本：[verify_renderer.py](../../runtime/supersplat-local/comparison/production/verify_renderer.py)、[verify_result_page.py](../../runtime/supersplat-local/comparison/production/verify_result_page.py)。产物：[指标](../../runtime/supersplat-local/comparison/production/metrics.json)、[修复前后对比图](../../runtime/supersplat-local/comparison/production/comparison.png)、[真实结果页与坐标标签](../../runtime/supersplat-local/comparison/production/qt03-page-overlays.png)。这些本机诊断产物保存在 git 忽略的 `runtime/`，回归测试和本文保存在源码树。

复验命令：

```bash
env -u QT_XCB_GL_INTEGRATION -u PYOPENGL_PLATFORM QT_QPA_PLATFORM=xcb CAMERA_SYSTEM_HARDWARE_GL_TEST=1 LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0 PYTHONPATH=src:multiwebcam/src:Tx_Rx:3DGSviewer/q3dviewer .venv-jetson/bin/python -m pytest -c pyproject.toml -q tests/app_shell/test_gaussian_rendering_quality.py tests/app_shell/test_q3dviewer_hardware.py
env QT_QPA_PLATFORM=offscreen LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0 PYTHONPATH=src:multiwebcam/src:Tx_Rx:3DGSviewer/q3dviewer .venv-jetson/bin/python -m pytest -c pyproject.toml -q tests/app_shell -m 'not hardware and not hardware_gl'
```

## 点击后消失的回归修复（同日追加）

正式使用中发现首次显示正常，但鼠标单击后画面消失。已用真实结果页复现，根因位于新增浮点呈现路径与 Qt 默认 `NoPartialUpdate` 缓冲丢弃行为的配合。该模式在已呈现过的帧下一次重绘前丢弃 Qt FBO 的颜色、深度和模板附件；本机 Jetson 上向该目标执行浮点场景 blit 时出现显示丢失。Qt 5.12.8 的 [render / invalidateFbo 源码](https://github.com/qt/qtbase/blob/v5.12.8/src/widgets/kernel/qopenglwidget.cpp#L808) 可确认上述默认丢弃流程，具体驱动内部时序不在本次结论范围内。

原先的 `grabFramebuffer()` 验证会触发重绘及 GPU 读回，掩盖了这一问题。新的受控检查只通过 `QScreen.grabWindow()` 观察桌面合成后的画面，不调用 `glReadPixels`、`grabFramebuffer` 或 GPU 完成等待。结果如下：

| 检查条件 | 首帧 | 单击/连续拖动后 |
|---|---|---|
| 原浮点路径，无 GL 读回 | 正常 | 模型消失 |
| 每帧加入 GL 读回 | 正常 | 正常，掩盖原问题 |
| 只加入 `glFlush()` | 正常 | 拖动后仍可消失 |
| 浮点路径保留 Qt 显示附件 | 正常 | 正常 |

修复仅在可见场景需要浮点颜色时切换到 `QOpenGLWidget.PartialUpdate`，避免自动丢弃呈现附件；场景本身仍完整清空并重新渲染、复制颜色与深度。未加入逐帧 GPU 等待或 CPU 读回，之前的滤波、透明度和 RGBA16F 画质修复均保留。

新增 `test_composited_float_scene_survives_click_and_repeated_repaints` 用真实 `MainWindow`、结果加载和屏幕帧验证这一行为，旧实现失败（约 23% 的主体区域 RGB 元素不匹配），修复后通过。此次默认启动后端 GLX 验证结果为 **11 项 GPU 测试通过**，应用套件 **283 passed、11 skipped**，其中跳过项已在 GPU 套件单独执行。

按实际启动设置（GLX、Fusion、24 位深度/8 位模板、最大化窗口）另做 100 次单击、拖动、缩放和切页检查，等待 Qt `frameSwapped` 后直接采样屏幕，100 次均保留模型可见。产物：[连续交互记录](../../runtime/supersplat-local/comparison/click-regression/production-presented/stress-results.json)、[最终屏幕](../../runtime/supersplat-local/comparison/click-regression/production-presented/07-stress-complete-screen.png)。

屏幕回归要求应用的默认 GLX 呈现链路。强制 `xcb_egl` 的测试环境在本机该组合下初始视口即为黑屏，原先的 FBO 读回测试不能代表其桌面呈现结果；因此不以它替代实际启动环境的屏幕验证，新屏幕用例在该强制环境中显式跳过。其余 FBO 测试仍可在 EGL 执行。

复现与连续交互脚本：[probe_click.py](../../runtime/supersplat-local/comparison/click-regression/probe_click.py)。旧路径截屏：[单击前](../../runtime/supersplat-local/comparison/click-regression/glx-nosync/00-idle-screen.png)、[单击后](../../runtime/supersplat-local/comparison/click-regression/glx-nosync/01-press-screen.png)。正式修复截屏：[单击后](../../runtime/supersplat-local/comparison/click-regression/production-normal-startup/01-press-screen.png)。

## 结论边界

定量画质结论限定于一个 PLY 的三个固定视角；另外两个模型只完成显示验证。SuperSplat 参考来自先前 Firefox 报告 `llvmpipe, or similar` 的环境，本地此次是 NVIDIA EGL，残余差异的来源尚未完全分解。这些指标衡量接近固定参考图的程度，不是通用画质分数，也不是所有训练类型的滤波策略评估；未进行专项性能基准。正式路径采用本次参考的普通非 AA 材质行为，未来若支持专用抗锯齿训练模型，应单独匹配其透明度补偿策略。
