"""CPU-side contracts for shared Gaussian data and circumscribed spheres."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from camera_system_app.infrastructure.adapters.q3dviewer_adapter import prepare_q3dviewer


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_circumscribed_sphere_radius_uses_three_sigma_maximum_axis():
    from q3dviewer.utils.gaussian_sphere import circumscribed_sphere_radius

    scales = np.array([[1.0, 2.0, 0.5], [0.25, 0.5, 0.75]], dtype=np.float32)

    radius = circumscribed_sphere_radius(scales)

    assert radius == pytest.approx(np.array([6.0, 2.25], dtype=np.float32))


def test_circumscribed_sphere_radius_does_not_mutate_source_scales():
    from q3dviewer.utils.gaussian_sphere import circumscribed_sphere_radius

    scales = np.array([1.0, 2.0, 3.0], dtype=np.float32)
    original = scales.copy()

    assert circumscribed_sphere_radius(scales, sigma_multiplier=2.0) == pytest.approx(6.0)
    assert np.array_equal(scales, original)


def test_circumscribed_sphere_radius_rejects_invalid_scales_or_multiplier():
    from q3dviewer.utils.gaussian_sphere import circumscribed_sphere_radius

    with pytest.raises(ValueError):
        circumscribed_sphere_radius(np.ones((2, 2), dtype=np.float32))
    with pytest.raises(ValueError):
        circumscribed_sphere_radius(np.array([1.0, -2.0, 3.0]), sigma_multiplier=3.0)
    with pytest.raises(ValueError):
        circumscribed_sphere_radius(np.ones(3), sigma_multiplier=0.0)


def test_preview_indices_are_deterministic_and_include_first_and_last_rows():
    from q3dviewer.utils.gaussian_sphere import deterministic_preview_indices

    indices = deterministic_preview_indices(10, 4)

    assert indices.dtype == np.uint32
    assert np.array_equal(indices, np.array([0, 3, 6, 9], dtype=np.uint32))
    assert np.array_equal(deterministic_preview_indices(3, 20), np.array([0, 1, 2], dtype=np.uint32))


def test_gaussian_gpu_data_keeps_one_contiguous_source_buffer_and_preview_view():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_gpu_data import GaussianGpuData

    raw = np.arange(5 * 14, dtype=np.float32).reshape(5, 14)
    owner = GaussianGpuData()

    owner.set_data(raw, validated=True)
    preview = owner.build_preview_indices(max_gaussians=3)

    assert owner.count == 5
    assert owner.row_width == 14
    assert owner.sh_dim == 3
    assert owner.gs_data.flags["C_CONTIGUOUS"]
    assert np.shares_memory(owner.gs_data, raw)
    assert np.array_equal(preview, np.array([0, 2, 4], dtype=np.uint32))


def test_preprocess_stride_matches_oriented_screen_space_axes():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_gpu_data import GaussianGpuData

    assert GaussianGpuData.PREP_FLOATS == 14
    assert GaussianGpuData.PREP_FLOATS * 4 == 56


def test_gaussian_item_uses_the_shared_gpu_data_owner_for_existing_set_data_api():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_item import GaussianItem

    item = GaussianItem(sort_enabled=False, sort_backend="opengl")
    raw = np.zeros((2, 14), dtype=np.float32)

    item.set_data(gs_data=raw, validated=True)

    assert item.gpu_data.count == 2
    assert item.gs_data is item.gpu_data.gs_data


def test_render_controller_switches_display_modes_without_reloading_source_data():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_item import GaussianItem

    item = GaussianItem(sort_enabled=False, sort_backend="opengl")
    raw = np.zeros((2, 14), dtype=np.float32)
    item.set_data(gs_data=raw, validated=True)
    source_buffer = item.gpu_data.gs_data

    item.set_display_mode("sphere_wireframe")
    assert item.render_controller.mode == "sphere_wireframe"
    item.set_display_mode("sphere_solid")
    assert item.render_controller.mode == "sphere_solid"
    item.set_display_mode("overlay")
    assert item.render_controller.mode == "overlay"
    item.set_display_mode("standard")

    assert item.gpu_data.gs_data is source_buffer
    assert item.gpu_data.need_update


def test_render_controller_exposes_confirmed_sphere_defaults_and_settings():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_item import GaussianItem

    item = GaussianItem(sort_enabled=False, sort_backend="opengl")

    settings = item.set_sphere_settings(
        sigma_multiplier=4.0,
        opacity=0.35,
        line_width=2.0,
        color=(0.1, 0.2, 0.3),
        all_instances=True,
    )

    assert settings["sigma_multiplier"] == pytest.approx(4.0)
    assert settings["opacity"] == pytest.approx(0.35)
    assert settings["line_width"] == pytest.approx(2.0)
    assert settings["color"] == pytest.approx((0.1, 0.2, 0.3))
    assert settings["all_instances"] is True


def test_gaussian_item_can_limit_final_spherical_harmonic_evaluation():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_item import GaussianItem

    item = GaussianItem(sort_enabled=False, sort_backend="opengl")

    assert item.set_sh_degree(1) == 1
    assert item.sh_degree == 1
    with pytest.raises(ValueError, match="SH degree"):
        item.set_sh_degree(4)


def test_scene_overlay_item_keeps_bounds_and_toggle_state_without_gl_context():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.scene_overlay_item import SceneOverlayItem

    overlay = SceneOverlayItem()
    overlay.set_bounds((-2.0, -1.0, 0.0), (4.0, 3.0, 6.0))
    state = overlay.set_options(
        grid=True,
        axis=True,
        bounds=True,
        center=True,
    )

    assert state == {
        "grid": True,
        "axis": True,
        "bounds": True,
        "center": True,
    }
    assert overlay.bounds[0] == pytest.approx((-2.0, -1.0, 0.0))
    assert overlay.bounds[1] == pytest.approx((4.0, 3.0, 6.0))


def test_scene_overlay_exposes_labeled_xyz_axis_endpoints():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.scene_overlay_item import SceneOverlayItem

    overlay = SceneOverlayItem()
    overlay.set_bounds((-2.0, -1.0, 0.0), (4.0, 3.0, 6.0))

    labels = overlay.axis_labels()

    assert [label["text"] for label in labels] == ["X", "Y", "Z"]
    assert labels[0]["color"] == pytest.approx((1.0, 0.2, 0.2, 0.9))
    assert labels[1]["color"] == pytest.approx((0.2, 1.0, 0.3, 0.9))
    assert labels[2]["color"] == pytest.approx((0.2, 0.5, 1.0, 0.9))
    assert labels[0]["position"][0] > 2.0
    assert labels[1]["position"][1] > 1.0
    assert labels[2]["position"][2] > 0.0


def test_scene_overlay_expands_degenerate_single_gaussian_bounds():
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.scene_overlay_item import SceneOverlayItem

    overlay = SceneOverlayItem()
    overlay.set_bounds((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))

    assert all(upper > lower for lower, upper in zip(*overlay.bounds))


def test_sphere_shader_failure_keeps_standard_renderer_available(monkeypatch, tmp_path):
    prepare_q3dviewer(PROJECT_ROOT)
    from q3dviewer.custom_items.gaussian_item import GaussianItem
    from q3dviewer.custom_items.gaussian_sphere_pass import GaussianSpherePass

    monkeypatch.setattr(
        GaussianSpherePass,
        "initialize_gl",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("sphere shader unavailable")),
    )
    item = GaussianItem(sort_enabled=False, sort_backend="opengl")
    availability = []
    item.render_controller.set_sphere_availability_callback(
        lambda available, error: availability.append((available, error))
    )

    item.render_controller.initialize_gl(tmp_path)

    assert item.render_controller.sphere_available is False
    assert "unavailable" in item.render_controller.sphere_error
    assert availability == [(False, "sphere shader unavailable")]
    assert item.set_display_mode("sphere_solid") == "standard"
    assert item.render_controller.mode == "standard"


def test_sphere_shaders_declare_shared_data_and_ray_intersection_contract():
    shader_dir = PROJECT_ROOT / "3DGSviewer" / "q3dviewer" / "q3dviewer" / "shaders"
    vertex = (shader_dir / "gau_sphere_vert.glsl").read_text(encoding="utf-8")
    fragment = (shader_dir / "gau_sphere_frag.glsl").read_text(encoding="utf-8")

    assert "binding = 0" in vertex
    assert "sphere_sigma_multiplier" in vertex
    assert "GaussianData" in vertex
    assert "ray" in fragment
    assert "sphere_center" in fragment
    assert "discard" in fragment
    assert "render_style" in fragment


def test_sphere_pass_matches_premultiplied_alpha_shader_output():
    source = (
        PROJECT_ROOT
        / "3DGSviewer"
        / "q3dviewer"
        / "q3dviewer"
        / "custom_items"
        / "gaussian_sphere_pass.py"
    ).read_text(encoding="utf-8")

    assert "glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA)" in source


def test_standard_shaders_use_supersplat_footprint_contract():
    shader_dir = PROJECT_ROOT / "3DGSviewer" / "q3dviewer" / "q3dviewer" / "shaders"
    prep = (shader_dir / "gau_prep.glsl").read_text(encoding="utf-8")
    vert = (shader_dir / "gau_vert.glsl").read_text(encoding="utf-8")
    frag = (shader_dir / "gau_frag.glsl").read_text(encoding="utf-8")

    assert "uniform vec2 win_size" in prep
    assert "lambda1" in prep and "lambda2" in prep
    assert "diagonal_vector" in prep
    assert "abs(u.xy) -" in prep
    assert "pc.z >= 0.0" in prep
    assert "axis1" in vert and "axis2" in vert
    assert "cutoff_dist = 8.0" in frag
    assert "exp(-0.5f * cutoff_dist)" in frag
