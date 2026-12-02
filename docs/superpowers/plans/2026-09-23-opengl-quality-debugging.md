# OpenGL Quality Debugging Implementation Plan

**Goal:** Reliable full-quality still capture and depth-correct interactive Gaussian rendering.
**Architecture:** Preserve GaussianItem/RenderTarget boundaries. Resolve reduction from actual count and budget, sort only bounded preview indices on CPU, and keep export state temporary.
**Tech Stack:** Python, NumPy, Qt, PyOpenGL, pytest.

User already approved execution; execute inline without another approval gate. Existing dirty files must be preserved. No application-wide static shader policy changes.

## Task 1: Capture

Files: `q3dviewer/render_target.py`, `q3dviewer/base_glwidget.py`, `tests/app_shell/test_q3dviewer_render_target.py` (viewer package under `3DGSviewer/q3dviewer`).
- [x] Reproduce actual FBO creation and add opt-in GL test that clears/reads a small colored target.
- [x] Use `fmt = QOpenGLFramebufferObjectFormat(); fmt.setAttachment(QOpenGLFramebufferObject.CombinedDepthStencil)` and pass fmt as the constructor third argument.
- [x] Restore `defaultFramebufferObject()`, handle first Gaussian upload/sort during capture, and restore prior preview state in finally.
- [x] Verify real GL capture and unchanged caller state.

## Task 2: Interaction

Files: `q3dviewer/custom_items/gaussian_item.py`, integration tests.
- [x] Add failing tests for small full-SH interaction, sample depth ordering and rotation changes, budget changes, and release invalidation.
- [x] Implement `reduced_preview` from interaction/count/budget; full route retains normal sorting/SH.
- [x] Add cached CPU sorting for deterministic sample indices, using ascending camera-space z; upload preview SSBO before preprocessing/drawing.
- [x] Update obsolete tests that expected all interaction to suppress sorting; verify regressions.

## Task 3: Evidence and documentation

- [x] Expose actual rendered count, SH degree and reduced-preview/sort state in metrics.
- [x] Run viewer suite; run hardware capture and same-camera book comparison using saved `runtime/supersplat-local/comparison/camera.json`.
- [x] Record before/after metrics and clarify small/large interaction behavior in q3dviewer README.

## Verification outcome

280 application tests passed, with 4 opt-in GPU tests skipped in that run. All 4 GPU tests passed separately with the EGL backend. Book PLY interactive RGB now equals the unchanged static baseline exactly. Artifact: `runtime/supersplat-local/comparison/after/RESULT.md`.
