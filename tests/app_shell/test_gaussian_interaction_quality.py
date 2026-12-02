"""Behavioral regressions for sorted, bounded Gaussian interaction."""
import numpy as np
import pytest
from q3dviewer.custom_items import gaussian_item as gm


def make_item(count=5):
    item = gm.GaussianItem(sort_backend='opengl')
    data = np.zeros((count, 59), dtype=np.float32)
    data[:, 2] = np.arange(count, 0, -1)
    item.set_data(gs_data=data, validated=True)
    item.view_matrix = np.eye(4, dtype=np.float32)
    return item


def mute_preprocessing(monkeypatch):
    uniforms = {}
    monkeypatch.setattr(gm, 'glUseProgram', lambda *a: None)
    monkeypatch.setattr(gm, 'glBindBufferBase', lambda *a: None)
    monkeypatch.setattr(gm, 'raw_glDispatchCompute', lambda *a: None)
    monkeypatch.setattr(gm, 'raw_glMemoryBarrier', lambda *a: None)
    monkeypatch.setattr(gm, 'set_uniform', lambda p, v, n: uniforms.__setitem__(n, v))
    return uniforms


def test_small_interaction_keeps_full_sh_and_can_sort(monkeypatch):
    item = make_item()
    uniforms = mute_preprocessing(monkeypatch)
    item.prep_program = 1
    item.set_interactive_preview(True, max_gaussians=5)
    assert not item.sort_suspended
    assert item.preprocessGS() == 5
    assert uniforms['render_sh_dim'] == 48
    assert uniforms['preview_mode'] == 0


def test_reduced_preview_sorts_only_sample_and_updates_after_rotation(monkeypatch):
    item = make_item()
    item.set_interactive_preview(True, max_gaussians=3)
    uploads = []
    monkeypatch.setattr(gm, 'glBindBuffer', lambda *a: None)
    monkeypatch.setattr(gm, 'glBindBufferBase', lambda *a: None)
    monkeypatch.setattr(gm, 'glBufferData', lambda t, n, data, u: uploads.append(data.copy()))
    item.sort_preview()
    np.testing.assert_array_equal(uploads[-1], [4, 2, 0])
    item.view_matrix[2, 3] = 100
    item.sort_preview()
    assert len(uploads) == 1  # translation preserves depth order
    item.view_matrix[2, 2] = -1
    item.sort_preview()
    np.testing.assert_array_equal(uploads[-1], [0, 2, 4])
    item.set_interactive_preview(True, max_gaussians=2)
    item.sort_preview()
    np.testing.assert_array_equal(uploads[-1], [0, 4])
    assert item._preview_count == 2


def test_preview_respects_explicit_no_sort(monkeypatch):
    item = make_item()
    item.sort_enabled = False
    item.set_interactive_preview(True, max_gaussians=3)
    uploads = []
    monkeypatch.setattr(gm, 'glBindBuffer', lambda *a: None)
    monkeypatch.setattr(gm, 'glBindBufferBase', lambda *a: None)
    monkeypatch.setattr(gm, 'glBufferData', lambda t, n, data, u: uploads.append(data.copy()))
    item.sort_preview()
    np.testing.assert_array_equal(uploads[-1], [0, 2, 4])


def test_release_restores_full_draw_count_and_sh(monkeypatch):
    item = make_item()
    uniforms = mute_preprocessing(monkeypatch)
    item.prep_program = 1
    item._preview_count = 3
    item.set_interactive_preview(True, max_gaussians=3)
    assert item.preprocessGS() == 3
    assert uniforms['render_sh_dim'] == 3
    item.set_interactive_preview(False)
    assert item.preprocessGS() == 5
    assert uniforms['render_sh_dim'] == 48
    assert np.isinf(item.prev_Rz).all()


def test_replacing_same_size_model_invalidates_preview_depth_order(monkeypatch):
    item = make_item()
    item.set_interactive_preview(True, max_gaussians=3)
    uploads = []
    monkeypatch.setattr(gm, 'glBindBuffer', lambda *a: None)
    monkeypatch.setattr(gm, 'glBufferData', lambda t, n, data, u: uploads.append(data.copy()))
    item.sort_preview()
    np.testing.assert_array_equal(uploads[-1], [4, 2, 0])
    replacement = item.gs_data.copy()
    replacement[:, 2] *= -1
    item.set_data(gs_data=replacement, validated=True)
    item.sort_preview()
    np.testing.assert_array_equal(uploads[-1], [0, 2, 4])


def test_failed_capture_restores_preview_budget(monkeypatch):
    item = make_item()
    item.set_interactive_preview(True, max_gaussians=3)

    def fail_upload():
        raise RuntimeError('upload failed')

    monkeypatch.setattr(item, 'updateGS', fail_upload)
    with pytest.raises(RuntimeError, match='upload failed'):
        with item.capture_quality():
            pytest.fail('capture must not start after failed upload')
    assert item.interactive_preview
    assert item.sort_suspended
    assert item.interactive_max_gaussians == 3
