# OpenGL capture and interaction quality

User approved the investigation-based implementation on 2026-09-23. Preserve existing unrelated work and explicit appearance preferences.

- Correct RenderTarget construction with an explicit QOpenGLFramebufferObjectFormat and CombinedDepthStencil attachment. Restore the widget framebuffer after capture, and prepare Gaussian uploads/sorting before the one-shot export draw. Capture must temporarily use full quality then restore interactive state.
- For models within the configured preview budget (default 120,000), interaction retains all Gaussians, requested SH degree and depth sorting. The interactive flag still records user interaction.
- For larger models, keep deterministic bounded sampling/DC but CPU-sort that sample along current view depth; never launch full-model sorting during reduced preview. Camera translation alone does not reorder depth. Changing preview budget or source invalidates the sample/order cache. Respect explicitly disabled sorting.
- Release requests an immediate full-quality sort/repaint. Diagnostics distinguish requested interaction from actual reduced rendering and expose actual count/SH/sort state.
- Preserve current appearance defaults (none, exposure 0, contrast/saturation 1). Do not change saved appearance or global AA/alpha/color-buffer policy: the comparison did not establish a single static-quality fix.
- Verify with failing behavioral tests, the existing viewer tests, and actual Jetson rendering of book3DGS.ply against saved SuperSplat matrices. Keep each change independently reviewable; no commit of pre-existing work.
