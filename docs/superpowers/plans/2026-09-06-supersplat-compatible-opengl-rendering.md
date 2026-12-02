# SuperSplat-Compatible OpenGL 3DGS Rendering Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Align the Camera System OpenGL Gaussian splat renderer with the official SuperSplat rendering defaults and footprint math while preserving Jetson interaction preview performance.

**Architecture:** Keep the existing PySide6/q3dviewer pipeline and packed Gaussian SSBO. Replace only the standard pass's screen-space rectangle construction with covariance eigen-axis data, expand the preprocess record by two axis vectors, and use the same axis data for footprint-aware culling. Keep appearance settings and interaction quality policy at their existing application boundaries.

**Tech Stack:** Python 3.8+, NumPy, PySide6, PyOpenGL, OpenGL 4.3 GLSL compute/vertex/fragment shaders, pytest.

## Global Constraints

- Do not modify the PLY loader's Gaussian position, rotation, scale, opacity, or SH conversion.
- Keep `+0.3` covariance anti-aliasing and determinant-based alpha compensation.
- Keep the interaction preview limit at 120,000 Gaussian instances and DC-only SH evaluation.
- Keep ACES and Reinhard available as explicit user-selected appearance modes.
- Do not touch unrelated dirty worktree changes.
- Hardware OpenGL verification remains opt-in; all CPU-side and shader-contract tests must run without a display.

---

### Task 1: Lock the new rendering contracts with failing tests

**Files:**
- Modify: `tests/app_shell/test_viewer_models.py`
- Modify: `tests/app_shell/test_q3dviewer_integration.py`
- Modify: `tests/app_shell/test_q3dviewer_sphere.py`

**Interfaces:**
- Consumes: Current `AppearanceSettings`, `GaussianItem`, and shader source files.
- Produces: Regression tests for linear defaults, full-quality release, expanded preprocess stride, oriented footprint projection, and kernel alignment.

- [ ] **Step 1: Write the failing tests**

Add these tests:

```python
def test_appearance_defaults_to_linear_super_splat_look():
    from camera_system_app.domain.viewer import AppearanceSettings

    assert AppearanceSettings().tone_mapping == "none"


def test_gaussian_interaction_release_requests_a_fresh_full_quality_sort(monkeypatch):
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_item import GaussianItem

    item = GaussianItem(sort_enabled=True, sort_backend="opengl")
    requested = []
    item.request_sort = lambda: requested.append(True)
    item.set_interactive_preview(True, max_gaussians=1000)
    item.set_interactive_preview(False)

    assert requested == [True]


def test_preprocess_stride_matches_oriented_screen_space_axes():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_gpu_data import GaussianGpuData

    assert GaussianGpuData.PREP_FLOATS == 14
    assert GaussianGpuData.PREP_FLOATS * 4 == 56


def test_standard_shaders_use_supersplat_footprint_contract():
    shader_dir = PROJECT_ROOT / "3DGSviewer" / "q3dviewer" / "q3dviewer" / "shaders"
    prep = (shader_dir / "gau_prep.glsl").read_text(encoding="utf-8")
    vert = (shader_dir / "gau_vert.glsl").read_text(encoding="utf-8")
    frag = (shader_dir / "gau_frag.glsl").read_text(encoding="utf-8")

    assert "lambda1" in prep and "lambda2" in prep
    assert "diagonalVector" in prep
    assert "abs(u.xy) -" in prep
    assert "pc.z >= 0.0" in prep
    assert "axis1" in vert and "axis2" in vert
    assert "cutoff_dist = 8.0" in frag
```

Update the existing `test_interaction_preview_keeps_full_sh_storage_stride` to assert that `data_sh_dim` remains the complete source SH width, `render_sh_dim` remains `3` in preview mode, and the new shared preprocess allocation constant is `GaussianGpuData.PREP_FLOATS == 14`.

- [ ] **Step 2: Run the focused tests and verify they fail for the intended reasons**

Run:

```bash
pytest -q tests/app_shell/test_viewer_models.py::test_appearance_defaults_to_linear_super_splat_look tests/app_shell/test_q3dviewer_integration.py::test_gaussian_interaction_release_requests_a_fresh_full_quality_sort tests/app_shell/test_q3dviewer_sphere.py::test_preprocess_stride_matches_oriented_screen_space_axes tests/app_shell/test_q3dviewer_sphere.py::test_standard_shaders_use_supersplat_footprint_contract
```

Expected: FAIL because the appearance default is currently `aces`, `set_interactive_preview(False)` does not request a sort, the preprocess stride is currently 12 floats, and the shaders do not yet contain the oriented-footprint/kernel contract.

- [ ] **Step 3: Commit the failing tests**

```bash
git add tests/app_shell/test_viewer_models.py tests/app_shell/test_q3dviewer_integration.py tests/app_shell/test_q3dviewer_sphere.py
git commit -m "test: define SuperSplat-compatible splat rendering contracts"
```

### Task 2: Make appearance defaults match SuperSplat

**Files:**
- Modify: `src/camera_system_app/domain/viewer.py:370-430`
- Modify: `src/camera_system_app/ui/widgets/viewer_inspector.py:236-250`

**Interfaces:**
- Consumes: Existing `AppearanceSettings` validation/serialization and Inspector tone-mapping combo.
- Produces: New projects and fresh Inspector state default to `tone_mapping="none"`; explicit saved `aces`/`reinhard` values remain unchanged.

- [ ] **Step 1: Implement the minimal default change**

Change the dataclass default and `from_dict` fallback from `"aces"` to `"none"`. Initialize the Inspector combo to the item carrying `"none"` instead of index 0. Do not remove the ACES or Reinhard options.

- [ ] **Step 2: Run the focused state/UI tests**

```bash
pytest -q tests/app_shell/test_viewer_models.py tests/app_shell/test_viewer_ui.py::test_viewer_inspector_exposes_tone_mapping_choices
```

Expected: PASS.

- [ ] **Step 3: Commit the appearance change**

```bash
git add src/camera_system_app/domain/viewer.py src/camera_system_app/ui/widgets/viewer_inspector.py tests/app_shell/test_viewer_models.py
git commit -m "fix: use linear Gaussian display appearance by default"
```

### Task 3: Expand shared preprocess storage for oriented splat axes

**Files:**
- Modify: `3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_gpu_data.py:15-125`

**Interfaces:**
- Consumes: Existing `GaussianGpuData.upload_gl`, `GaussianItem.preprocessGS`, and SSBO binding layout.
- Produces: `GaussianGpuData.PREP_FLOATS = 14`; the preprocess SSBO allocates `count * PREP_FLOATS * 4` bytes without changing source Gaussian row layout.

- [ ] **Step 1: Implement the storage constant and allocation**

Add `PREP_FLOATS = 14` to `GaussianGpuData` and replace the hard-coded `12` in the preprocess buffer allocation with `self.PREP_FLOATS`. Leave the source SSBO stride based on `self.gs_data.shape[1]`.

- [ ] **Step 2: Run the stride and existing data-owner tests**

```bash
pytest -q tests/app_shell/test_q3dviewer_sphere.py::test_preprocess_stride_matches_oriented_screen_space_axes tests/app_shell/test_q3dviewer_sphere.py::test_gaussian_gpu_data_keeps_one_contiguous_source_buffer_and_preview_view tests/app_shell/test_q3dviewer_integration.py::test_interaction_preview_keeps_full_sh_storage_stride
```

Expected: PASS.

- [ ] **Step 3: Commit the storage change**

```bash
git add 3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_gpu_data.py tests/app_shell/test_q3dviewer_sphere.py tests/app_shell/test_q3dviewer_integration.py
git commit -m "refactor: reserve preprocess storage for splat axes"
```

### Task 4: Implement SuperSplat-compatible covariance footprint projection

**Files:**
- Modify: `3DGSviewer/q3dviewer/q3dviewer/shaders/gau_prep.glsl:28-265`
- Modify: `3DGSviewer/q3dviewer/q3dviewer/shaders/gau_vert.glsl:7-65`
- Modify: `3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_item.py:205-235`

**Interfaces:**
- Consumes: The 14-float preprocess record and existing `cov2d`, color, alpha, and view uniforms.
- Produces: `axis1` and `axis2` pixel-space vectors in preprocess storage; vertex positions use their oriented combination; fragments receive the actual pixel offset for the existing covariance inverse calculation.

- [ ] **Step 1: Implement the minimal shader projection change**

In both shaders:

1. Replace `OFFSET_PREP_AREA` with `OFFSET_PREP_AXIS1 = 9`, `OFFSET_PREP_AXIS2 = 11`, `OFFSET_PREP_ALPHA = 13`, and `DIM_PREP = 14`.
2. In `gau_prep.glsl`, after covariance and determinant validation, compute:

```glsl
float diagonal1 = cov2d.x;
float offDiagonal = cov2d.y;
float diagonal2 = cov2d.z;
float mid = 0.5f * (diagonal1 + diagonal2);
float radius = length(vec2((diagonal1 - diagonal2) * 0.5f, offDiagonal));
float lambda1 = mid + radius;
float lambda2 = max(mid - radius, 0.1f);
vec2 eigenvector = vec2(offDiagonal, lambda1 - diagonal1);
if (dot(eigenvector, eigenvector) < 1e-12f)
    eigenvector = vec2(1.0f, 0.0f);
else
    eigenvector = normalize(eigenvector);
vec2 axis1 = 2.0f * sqrt(2.0f * lambda1) * eigenvector;
vec2 axis2 = 2.0f * sqrt(2.0f * lambda2) * vec2(eigenvector.y, -eigenvector.x);
```

3. Reject centers behind the camera before perspective divide with `if (pc.z >= 0.0f)`. Replace the fixed `abs(u.xy) > 1.3` check with an AABB test around the oriented quad:

```glsl
vec2 footprint = abs(axis1) + abs(axis2);
if (any(greaterThan(abs(u.xy) - 2.0f * footprint / win_size, vec2(1.0f))))
    ...
```

Use the actual `win_size` uniform for the pixel-to-NDC conversion. Because the compute shader currently has no `win_size`, add `uniform vec2 win_size` to `gau_prep.glsl`, set it from `_update_viewport_uniforms`, and keep the formula as `2.0f * footprint / win_size`.

4. Store both axes in the preprocess record and retain `covinv`, color, and alpha.
5. In `gau_vert.glsl`, load both axes, set `d_pix = axis1 * vert.x + axis2 * vert.y`, and build NDC position from the same pixel offset multiplied by `2.0 / win_size`.

- [ ] **Step 2: Run shader contract tests and Python syntax checks**

```bash
pytest -q tests/app_shell/test_q3dviewer_sphere.py::test_standard_shaders_use_supersplat_footprint_contract tests/app_shell/test_q3dviewer_sphere.py::test_sphere_shaders_declare_shared_data_and_ray_intersection_contract
python -m compileall -q src 3DGSviewer/q3dviewer/q3dviewer
```

Expected: PASS with no syntax errors. Hardware shader compilation is deferred to the opt-in OpenGL test.

- [ ] **Step 3: Commit the projection change**

```bash
git add 3DGSviewer/q3dviewer/q3dviewer/shaders/gau_prep.glsl 3DGSviewer/q3dviewer/q3dviewer/shaders/gau_vert.glsl 3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_item.py tests/app_shell/test_q3dviewer_sphere.py
git commit -m "fix: use oriented SuperSplat-style Gaussian footprints"
```

### Task 5: Align the Gaussian kernel and finalize interaction quality

**Files:**
- Modify: `3DGSviewer/q3dviewer/q3dviewer/shaders/gau_frag.glsl:44-60`
- Modify: `3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_item.py:366-376`
- Modify: `src/camera_system_app/infrastructure/adapters/q3dviewer_adapter.py:176-181`
- Modify: `3DGSviewer/q3dviewer/README.md:100-120`

**Interfaces:**
- Consumes: Existing premultiplied-alpha blending and interaction signals.
- Produces: Mahalanobis cutoff 8 / `exp(-4)` normalized kernel; release from preview explicitly invalidates depth order and triggers a full-quality repaint; docs describe the new footprint contract.

- [ ] **Step 1: Implement the kernel and interaction changes**

Change the fragment constants to `cutoff_dist = 8.0f` and retain the formula `exp(-0.5f * cutoff_dist)`, which produces `exp(-4)`. In `set_interactive_preview`, when transitioning from `True` to `False`, call `request_sort()` after clearing `sort_suspended`; keep repeated `False` calls idempotent. The adapter's `_end_interaction` only stops the timer, switches the item out of preview, and schedules `widget.update()`; it must not issue a second request. Update the README's kernel description from three-sigma/9 to the SuperSplat-compatible cutoff.

- [ ] **Step 2: Run focused tests**

```bash
pytest -q tests/app_shell/test_q3dviewer_integration.py::test_gaussian_interaction_release_requests_a_fresh_full_quality_sort tests/app_shell/test_q3dviewer_integration.py::test_embedded_viewer_does_not_continuously_render_while_idle tests/app_shell/test_q3dviewer_sphere.py::test_standard_shaders_use_supersplat_footprint_contract
```

Expected: PASS.

- [ ] **Step 3: Commit the kernel and interaction change**

```bash
git add 3DGSviewer/q3dviewer/q3dviewer/shaders/gau_frag.glsl 3DGSviewer/q3dviewer/q3dviewer/custom_items/gaussian_item.py src/camera_system_app/infrastructure/adapters/q3dviewer_adapter.py 3DGSviewer/q3dviewer/README.md tests/app_shell/test_q3dviewer_integration.py tests/app_shell/test_q3dviewer_sphere.py
git commit -m "fix: align splat kernel and full-quality release"
```

### Task 6: Full verification and hardware acceptance notes

**Files:**
- Read: `docs/superpowers/specs/2026-09-06-supersplat-compatible-opengl-rendering-design.md`

**Interfaces:**
- Consumes: All implementation tasks and existing test suites.
- Produces: Evidence that the renderer changes are isolated, tests pass, and the remaining Jetson visual check is explicit.

- [ ] **Step 1: Run all relevant non-hardware tests**

```bash
pytest -q tests/app_shell/test_viewer_models.py tests/app_shell/test_viewer_ui.py tests/app_shell/test_q3dviewer_integration.py tests/app_shell/test_q3dviewer_sphere.py tests/app_shell/test_q3dviewer_render_target.py
```

Expected: PASS; hardware tests may be skipped only when no display/OpenGL context is available.

- [ ] **Step 2: Inspect the final diff for scope and shader layout**

```bash
git diff --check
git diff --stat
git diff -- 3DGSviewer/q3dviewer/q3dviewer/shaders src/camera_system_app/domain/viewer.py src/camera_system_app/ui/widgets/viewer_inspector.py src/camera_system_app/infrastructure/adapters/q3dviewer_adapter.py 3DGSviewer/q3dviewer/q3dviewer/custom_items tests/app_shell
```

Expected: Only the planned renderer/default-setting files and focused tests are changed; unrelated dirty files remain untouched.

- [ ] **Step 3: Run the opt-in Jetson smoke test when a graphical session is available**

```bash
HARDWARE_GL=1 QT_QPA_PLATFORM=xcb pytest -q tests/app_shell/test_q3dviewer_hardware.py
```

Expected: OpenGL 4.3 context initializes, the standard pass renders a finite frame, and sphere modes still render. Compare a stopped full-quality frame with SuperSplat using identical PLY, camera pose, FOV, viewport, and background.
