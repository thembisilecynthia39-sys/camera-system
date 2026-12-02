# SuperSplat-Compatible OpenGL 3DGS Rendering Design

## Goal

让 Camera System 内嵌的 OpenGL 3DGS 查看器在默认静态显示下更接近 SuperSplat，同时保留 Jetson 上交互预览所需的性能降级。

## Root cause

当前标准 Gaussian pass 与 SuperSplat 的主要可见差异来自渲染实现，而不是 PLY 数据：

- Camera System 默认对每个 Gaussian 使用 ACES tone mapping；SuperSplat 的官方 viewer 默认使用线性/无 tone mapping 路径。
- 当前投影 pass 用轴对齐矩形包围 2D covariance；SuperSplat 使用 covariance 的特征轴生成紧包围的定向四边形。
- 当前 Gaussian 核以 Mahalanobis 距离 9（3σ）截断；SuperSplat 的标准核以 `exp(-4)` 归一化，对应 Mahalanobis 距离 8。
- 当前早期裁剪只检查 Gaussian 中心是否在固定的 1.3 NDC 范围内，大 Gaussian 在屏幕边缘可能被提前丢弃；SuperSplat 按投影 footprint 与视锥的交集裁剪。
- 当前交互路径会主动限制到 120,000 个 Gaussian、DC 颜色并暂停排序；这属于明确的预览模式，不能影响松手后的静态最终画面。

## Design

### 1. Default appearance

将 `AppearanceSettings` 和 Inspector 的新建默认值改为 `tone_mapping="none"`。ACES、Reinhard 继续保留为用户可选的显示效果；已有 sidecar 中明确保存的 tone mapping 不被覆盖。

### 2. Screen-space splat projection

保留现有 3D covariance、`+0.3` anti-alias covariance 和 determinant-based alpha compensation。把投影后的 2D covariance 做特征分解：

1. 计算两个特征值 `lambda1/lambda2`，其中较小值至少为 `0.1`。
2. 用特征向量生成两条屏幕像素轴，长度为 `2 * sqrt(2 * lambda)`。
3. 将定向四边形传递给 vertex shader，同时继续传递像素坐标给 fragment shader 计算精确 Mahalanobis 距离。
4. 用四边形的屏幕 footprint 做 NDC 视锥裁剪，而不是使用固定中心阈值。
5. 拒绝位于相机后方的中心点，避免 perspective divide 后产生异常 splat。

这样不会修改 Gaussian 的中心、旋转、尺度或颜色数据，只改变 rasterization footprint 和裁剪方式。

### 3. Kernel alignment

把标准 pass 的截断距离改为 `8.0`，使边界权重与 SuperSplat 的 `exp(-4)` 归一化核一致。保留 alpha 下限 `1/255` 和 premultiplied-alpha blending。

### 4. Interaction boundary

保留交互时的 120k/DC/no-sort 预览策略，以避免 Jetson 旋转时卡顿。交互结束时显式请求一次全量深度排序并安排一次 full-quality repaint，确保最终静态画面不会继续使用旧的预览顺序或 DC-only 状态。

## Files

- Modify `src/camera_system_app/domain/viewer.py` and `src/camera_system_app/ui/widgets/viewer_inspector.py` for the linear default appearance.
- Modify `3DGSviewer/q3dviewer/q3dviewer/shaders/gau_prep.glsl` and `gau_vert.glsl` for eigen-axis projection and footprint culling.
- Modify `3DGSviewer/q3dviewer/q3dviewer/shaders/gau_frag.glsl` for the SuperSplat-compatible normalized kernel cutoff.
- Modify `3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_gpu_data.py` for the expanded preprocess record stride.
- Modify `3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_item.py` for the full-quality interaction boundary and updated metrics.
- Add focused behavioral/source-contract tests under `tests/app_shell/`.

## Verification

- Pure state tests prove new appearance defaults are linear while explicit ACES remains round-trippable.
- Shader contract tests prove the expanded preprocess stride, eigen-axis projection, footprint culling, behind-camera rejection, and kernel cutoff are present.
- Interaction tests prove preview state is temporary and release triggers a full-quality repaint/sort request.
- Existing application-shell and q3dviewer tests must remain green.
- Hardware OpenGL smoke tests remain opt-in; final visual acceptance should compare the same PLY, camera pose, FOV, viewport, and background against SuperSplat.

