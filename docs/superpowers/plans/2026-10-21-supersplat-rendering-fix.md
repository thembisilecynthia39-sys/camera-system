# SuperSplat Rendering Fix Implementation Plan

**Goal:** Apply the verified pixel filter, opacity and floating-point accumulation fixes to live Qt viewing and exported frames.

**Architecture:** GaussianItem requests floating-point scene color. BaseGLWidget renders visible scenes requiring it into a reusable RGBA16F RenderTarget, then blits color and depth into the Qt framebuffer. Sized exports use the same color format. The standard Gaussian shaders use physical pixel covariance variance 0.075 and retain low-opacity contributions.

**Tech stack:** Python 3.8, PyQt5/PySide6 shim, OpenGL 4.3, GLSL, pytest, NVIDIA EGL.

The user explicitly authorized implementation after reviewing GPU diagnosis. Execute inline; no further approval gate. Preserve all existing unrelated work and saved appearance preferences. Do not commit pre-existing changes.

## Task 1: Regressions for lost detail and weak opacity

Files: create `tests/app_shell/test_gaussian_rendering_quality.py`.

- [x] Construct real 128×128 BaseGLWidget/GaussianItem fixtures with an identity view and known perspective matrix.
- [x] A Gaussian at z=-2 with scale 0.00625 and alpha 0.5 must retain peak alpha 0.5 and filtered pixel variance 0.115. Read the real preprocess SSBO; the existing path produces variance 0.34 and attenuates alpha.
- [x] Draw 1,024 overlapping neutral Gaussians with alpha 1/1024. Both the live widget framebuffer and sized export must accumulate visible color near 0.316 (roughly 81/255), rather than losing every contribution.
- [x] Verify real rendering still works after a resize and with a transparent background; verify depth survives scene presentation and framebuffer resources are released.
- [x] Run new GPU tests against the old implementation and record expected behavioral failures.

Command:

```bash
env QT_QPA_PLATFORM=xcb QT_XCB_GL_INTEGRATION=xcb_egl PYOPENGL_PLATFORM=egl CAMERA_SYSTEM_HARDWARE_GL_TEST=1 LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0 PYTHONPATH=src:multiwebcam/src:Tx_Rx:3DGSviewer/q3dviewer .venv-jetson/bin/python -m pytest -c pyproject.toml -q tests/app_shell/test_gaussian_rendering_quality.py
```

## Task 2: Production rendering

Files: `3DGSviewer/q3dviewer/q3dviewer/render_target.py`, `base_glwidget.py`, `custom_items/gaussian_item.py`, `shaders/gau_prep.glsl`, `shaders/gau_frag.glsl`.

- [x] Extend `RenderTarget(..., floating_color=False)` to set `GL_RGBA16F` when requested; add `blit_to(framebuffer)` to transfer color and depth into the Qt widget and restore the destination binding.
- [x] Mark `GaussianItem.requires_float_color = True`.
- [x] Add `_scene_target` ownership to BaseGLWidget; lazily allocate/reuse it at physical viewport size in `paintGL()`, and release it with the current context during cleanup or when floating color is no longer needed.
- [x] Pass the same floating-color requirement to RenderTarget in `render_to_array()`.
- [x] Use `cov[0][0] += 0.075f; cov[1][1] += 0.075f;` in the physical-pixel covariance. Remove unconditional determinant-based opacity attenuation. Keep projection, SH, sorting, source transforms and user appearance unchanged.
- [x] Replace thresholded/capped `alpha_prime` with `clamp(alpha, 0.0f, 1.0f) * g`, retaining only the geometric kernel cutoff. Keep premultiplied-alpha blending and the verified RGB appearance behavior.
- [x] Run the new tests and the existing opt-in GPU tests, fixing only regressions related to this change.
- [x] Add a real red-text regression after observing that `QPainter(widget)` redirected away from the float FBO; switch text/XYZ overlays to `QOpenGLPaintDevice` and cover live rendering, differently sized export and the following live frame.

## Task 3: Actual model and application verification

Files: new diagnostic capture in `runtime/supersplat-local/comparison/production/`; update q3dviewer README and `docs/development/3DGS_SUPERSPLAT_RENDERING_DIAGNOSIS.md`.

- [x] Render `book3DGS.ply` through the unmodified production paint and export paths, using each saved SuperSplat camera matrix, 1280×829 viewport and black background.
- [x] Compare against the frozen original GPU baseline and SuperSplat reference. Require improvement at every pose, and verify live/export agreement.
- [x] Smoke-render the other two local PLYs and the real result page, covering overlays, interaction/release and resizing.
- [x] Run the existing application/viewer tests offscreen and the focused GPU suite on NVIDIA.
- [x] Record metrics, screenshots, validation results and remaining model-specific limits. Check whitespace and final diff; leave changes reviewable without committing unrelated work.

## Completion evidence

- Initial GPU regression run: all five initial tests failed against the old path for the expected rendering/storage behavior. The additional text test separately reproduced missing float-scene text before its fix.
- Final NVIDIA GPU suite: **10 passed** (6 new + 4 existing). Offscreen application suite: **283 passed, 10 skipped** (the same opt-in GPU tests), with environment deprecation warnings only.
- Production MAE, main/front/far: **1.516 / 1.409 / 1.995**, down **49.8% / 51.9% / 57.9%** from the original fixed-camera baseline. Live and export differ by at most one 8-bit channel value.
- All three local PLYs render. Real result page verifies saved ACES, full SH3 and all 57,602 splats during drag, release, grid/XYZ labels, resize and 640×480 export. Sidecar SHA-256 remains unchanged.
- Scripts, JSON and screenshots: `runtime/supersplat-local/comparison/production/`. Technical record: `docs/development/3DGS_SUPERSPLAT_RENDERING_DIAGNOSIS.md`.

## Follow-up: click/focus presentation regression

- [x] Reproduce the reported disappearance using real result-page screen captures without any GL readback. The original framebuffer-capture tests masked the failure by synchronizing rendering.
- [x] Compare ordinary rendering, GL readback, `glFlush()` and retained Qt attachments. Confirm that the default discard-before-repaint path interacts with float-scene blits on Jetson.
- [x] Add a failing real-window GPU regression for click and repeated repaints, then set `PartialUpdate` only when the scene requires floating-point color. Keep full redraws, depth, color precision and appearance settings intact.
- [x] Default GLX GPU suite: **11 passed**. Offscreen application suite: **283 passed, 11 skipped**. Environment deprecation warnings only.
- [x] Actual startup format/style/maximized view: 100 screen checks across clicks, paired drags, resize and page changes passed after Qt presentation. Records: `runtime/supersplat-local/comparison/click-regression/production-presented/`.
