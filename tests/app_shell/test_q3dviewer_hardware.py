"""Opt-in Jetson/NVIDIA OpenGL rendering verification."""

from __future__ import annotations

import os
import struct
from pathlib import Path

import numpy as np
import pytest


HARDWARE_GL = os.environ.get("CAMERA_SYSTEM_HARDWARE_GL_TEST") == "1"

if HARDWARE_GL:
    from PySide6.QtGui import QSurfaceFormat

    _format = QSurfaceFormat()
    _format.setRenderableType(QSurfaceFormat.OpenGL)
    _format.setVersion(4, 3)
    _format.setProfile(QSurfaceFormat.CoreProfile)
    _format.setDepthBufferSize(24)
    QSurfaceFormat.setDefaultFormat(_format)


@pytest.fixture(autouse=True)
def dispose_test_gl_windows(qapp):
    """Destroy GL windows between tests, before another context is current."""
    if not HARDWARE_GL:
        yield
        return
    import gc
    from PySide6.QtCore import QCoreApplication, QEvent
    before = set(qapp.topLevelWidgets())
    yield
    for widget in set(qapp.topLevelWidgets()) - before:
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()
    gc.collect()


@pytest.mark.skipif(not HARDWARE_GL, reason="requires the Jetson X11 OpenGL session")
def test_jetson_core_profile_renders_gaussian_ply(qapp, tmp_path):
    from OpenGL.GL import GL_RENDERER, GL_VERSION, glGetString
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtGui import QGuiApplication

    from camera_system_app.infrastructure.adapters.q3dviewer_adapter import (
        Q3DViewerAdapter,
        load_gaussian_ply,
    )

    project_root = Path(__file__).resolve().parents[2]
    assert QGuiApplication.platformName() == "xcb"
    configured_path = os.environ.get("CAMERA_SYSTEM_HARDWARE_PLY")
    path = Path(configured_path) if configured_path else tmp_path / "3DGS.ply"
    if not configured_path:
        names = (
            "x", "y", "z", "f_dc_0", "f_dc_1", "f_dc_2", "opacity",
            "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3",
        )
        header = [
            "ply", "format binary_little_endian 1.0", "element vertex 1",
            *("property float {}".format(name) for name in names),
            "end_header", "",
        ]
        values = (0, 0, 0, 0.2, -0.1, 0.3, 2, -2, -2, -2, 1, 0, 0, 0)
        path.write_bytes(
            "\n".join(header).encode("ascii") + struct.pack("<14f", *values)
        )
    data = load_gaussian_ply(path, project_root)
    adapter = Q3DViewerAdapter(project_root)
    errors = []
    adapter.rendering_failed.connect(errors.append)
    adapter.set_gaussians(data)
    default_center = adapter.widget.center.copy()
    default_euler = adapter.widget.euler.copy()
    default_distance = adapter.widget.dist
    adapter.widget.rotate(0.1, 0.0, 0.1)
    adapter.widget.translate(np.array([0.2, 0.1, 0.0]))
    adapter.widget.update_dist(0.5)
    assert not np.allclose(adapter.widget.euler, default_euler)
    assert not np.allclose(adapter.widget.center, default_center)
    assert adapter.widget.dist != default_distance
    adapter.reset_view()
    assert np.allclose(adapter.widget.euler, default_euler)
    assert np.allclose(adapter.widget.center, default_center)
    assert adapter.widget.dist == default_distance
    adapter.widget.resize(640, 480)
    adapter.widget.show()
    QTest.qWait(800)
    qapp.processEvents()
    click_center = adapter.widget.center.copy()
    click_distance = adapter.widget.dist
    interaction_started = []
    adapter.widget.interaction_started.connect(
        lambda: interaction_started.append(True)
    )
    QTest.mouseClick(
        adapter.widget,
        Qt.MouseButton.LeftButton,
        pos=adapter.widget.rect().center(),
    )
    QTest.qWait(250)
    qapp.processEvents()
    assert interaction_started == []
    assert np.array_equal(adapter.widget.center, click_center)
    assert adapter.widget.dist == click_distance

    class _DragEvent:
        def __init__(self, position, button):
            self._position = QPointF(position)
            self._button = button

        def localPos(self):
            return self._position

        def buttons(self):
            return self._button

        def modifiers(self):
            return Qt.KeyboardModifier.NoModifier

    drag_origin = adapter.widget.rect().center()
    left_center = adapter.widget.center.copy()
    left_euler = adapter.widget.euler.copy()
    left_distance = adapter.widget.dist
    QTest.mousePress(
        adapter.widget,
        Qt.MouseButton.LeftButton,
        pos=drag_origin,
    )
    adapter.widget.mouseMoveEvent(
        _DragEvent(drag_origin + QPoint(40, 20), Qt.MouseButton.LeftButton)
    )
    QTest.mouseRelease(
        adapter.widget,
        Qt.MouseButton.LeftButton,
        pos=drag_origin + QPoint(40, 20),
    )
    QTest.qWait(250)
    qapp.processEvents()
    assert not np.array_equal(adapter.widget.center, left_center)
    assert np.array_equal(adapter.widget.euler, left_euler)
    assert adapter.widget.dist == left_distance
    assert not adapter.item.interactive_preview

    right_center = adapter.widget.center.copy()
    right_euler = adapter.widget.euler.copy()
    right_distance = adapter.widget.dist
    QTest.mousePress(
        adapter.widget,
        Qt.MouseButton.RightButton,
        pos=drag_origin,
    )
    adapter.widget.mouseMoveEvent(
        _DragEvent(drag_origin + QPoint(35, 15), Qt.MouseButton.RightButton)
    )
    QTest.mouseRelease(
        adapter.widget,
        Qt.MouseButton.RightButton,
        pos=drag_origin + QPoint(35, 15),
    )
    QTest.qWait(250)
    qapp.processEvents()
    assert np.array_equal(adapter.widget.center, right_center)
    assert not np.array_equal(adapter.widget.euler, right_euler)
    assert adapter.widget.dist == right_distance
    assert not adapter.item.interactive_preview

    from q3dviewer.utils.maths import euler_to_matrix

    def camera_position():
        state = adapter.widget.get_camera_state()
        rotation = euler_to_matrix(np.asarray(state["euler"], dtype=np.float64))
        return np.asarray(state["center"], dtype=np.float64) + rotation.dot(
            np.array([0.0, 0.0, state["distance"]])
        )

    adapter.widget.set_camera_mode("fly")
    adapter.widget.set_fly_speed(2.0)
    fly_position = camera_position()
    QTest.mousePress(
        adapter.widget,
        Qt.MouseButton.RightButton,
        pos=drag_origin,
    )
    adapter.widget.mouseMoveEvent(
        _DragEvent(drag_origin + QPoint(30, 12), Qt.MouseButton.RightButton)
    )
    QTest.mouseRelease(
        adapter.widget,
        Qt.MouseButton.RightButton,
        pos=drag_origin + QPoint(30, 12),
    )
    QTest.qWait(250)
    qapp.processEvents()
    assert camera_position() == pytest.approx(fly_position, abs=1e-5)
    adapter.widget.set_camera_mode("orbit")

    class _WheelEvent:
        def angleDelta(self):
            return QPoint(0, 120)

    wheel_center = adapter.widget.center.copy()
    wheel_euler = adapter.widget.euler.copy()
    wheel_distance = adapter.widget.dist
    adapter.widget.wheelEvent(_WheelEvent())
    QTest.qWait(250)
    qapp.processEvents()
    assert np.array_equal(adapter.widget.center, wheel_center)
    assert np.array_equal(adapter.widget.euler, wheel_euler)
    assert adapter.widget.dist < wheel_distance
    assert not adapter.item.interactive_preview

    projection = adapter.widget.projection_matrix.copy()
    adapter.widget.update_dist(0.5)
    QTest.qWait(100)
    qapp.processEvents()
    assert not np.allclose(adapter.widget.projection_matrix, projection)
    adapter.reset_view()

    assert adapter.widget.isValid()
    context_format = adapter.widget.context().format()
    assert context_format.profile() == QSurfaceFormat.CoreProfile
    assert (context_format.majorVersion(), context_format.minorVersion()) >= (4, 3)
    adapter.widget.makeCurrent()
    renderer = (glGetString(GL_RENDERER) or b"").decode()
    version = (glGetString(GL_VERSION) or b"").decode()
    frame = adapter.widget.grabFramebuffer()
    adapter.widget.doneCurrent()

    assert "NVIDIA" in renderer
    assert "Tegra" in renderer or "Orin" in renderer
    assert version.startswith(("4.3", "4.4", "4.5", "4.6"))
    assert not frame.isNull()
    converted = frame.convertToFormat(frame.Format_RGBA8888)
    buffer = converted.constBits()
    byte_count = converted.byteCount()
    if hasattr(buffer, "setsize"):
        buffer.setsize(byte_count)
    pixels = np.frombuffer(buffer, dtype=np.uint8, count=byte_count)
    pixels = pixels.reshape(converted.height(), converted.width(), 4)
    assert np.any(pixels[:, :, :3] != pixels[0, 0, :3])
    assert not errors

    for mode in ("sphere_wireframe", "sphere_solid", "overlay"):
        adapter.item.set_display_mode(mode)
        adapter.widget.update()
        QTest.qWait(250)
        qapp.processEvents()
        sphere_frame = adapter.widget.grabFramebuffer()
        assert not sphere_frame.isNull()
        assert sphere_frame.size() == frame.size()
    from camera_system_app.domain.viewer import DisplaySettings

    adapter.set_display_settings(
        DisplaySettings(
            show_grid=True,
            show_axis=True,
            show_bounds=True,
            show_center=True,
        )
    )
    adapter.widget.update()
    QTest.qWait(250)
    qapp.processEvents()
    overlay_frame = adapter.widget.grabFramebuffer()
    assert not overlay_frame.isNull()
    assert overlay_frame.size() == frame.size()
    for width, height in ((1600, 900), (1024, 680)):
        adapter.widget.resize(width, height)
        QTest.qWait(250)
        qapp.processEvents()
        sized_frame = adapter.widget.grabFramebuffer()
        assert not sized_frame.isNull()
        assert sized_frame.width() == width
        assert sized_frame.height() == height
    assert not errors
    adapter.release()
    assert not adapter.item.is_initialized()
    adapter.widget.close()


@pytest.mark.skipif(not HARDWARE_GL, reason='requires desktop OpenGL')
def test_sized_capture_allocates_color_depth_and_restores_widget(qapp):
    from q3dviewer.base_glwidget import BaseGLWidget
    from q3dviewer.render_target import RenderTarget
    from OpenGL.GL import glClearColor, glClear, GL_COLOR_BUFFER_BIT
    from PySide6.QtTest import QTest

    widget = BaseGLWidget()
    widget.resize(160, 120)
    widget.show()
    assert QTest.qWaitForWindowExposed(widget, 3000)
    assert widget.isValid()
    target = None
    try:
        widget.makeCurrent()
        target = RenderTarget(32, 24)
        target.bind()
        glClearColor(0.25, 0.5, 0.75, 1.0)
        glClear(GL_COLOR_BUFFER_BIT)
        pixels = target.read_rgba()
        np.testing.assert_allclose(pixels[0, 0], [64, 128, 191, 255], atol=1)
        assert pixels.shape == (24, 32, 4)
        target.release()
        widget.set_color(np.array([0.25, 0.5, 0.75, 1.0]))
        before = widget.get_camera_state()
        frame = widget.render_to_array(48, 30)
        assert frame.shape == (30, 48, 4)
        np.testing.assert_allclose(frame[0, 0], [64, 128, 191, 255], atol=1)
        assert widget.get_camera_state() == before
        assert not widget.grabFramebuffer().isNull()
    finally:
        widget.makeCurrent()
        target = None
        widget.doneCurrent()
        widget.close()


@pytest.mark.skipif(not HARDWARE_GL, reason='requires desktop OpenGL')
def test_capture_draws_new_gaussians_once_at_full_quality_and_restores_preview(qapp):
    from q3dviewer.base_glwidget import BaseGLWidget
    from q3dviewer.custom_items.gaussian_item import GaussianItem
    from q3dviewer.utils.cloud_io import get_example_gs
    from PySide6.QtTest import QTest

    widget = BaseGLWidget()
    item = GaussianItem(sort_backend='opengl')
    widget.add_item(item)
    widget.resize(200, 160)
    widget.set_cam_position(center=[0, 0, 0], distance=4, euler=[0, 0, 0])
    widget.show()
    assert QTest.qWaitForWindowExposed(widget, 3000)
    assert widget.isValid()
    try:
        data = get_example_gs()
        item.set_data(gs_data=data.view(np.float32).reshape(len(data), -1))
        item.set_interactive_preview(True, max_gaussians=2)
        before = widget.get_camera_state()
        first = widget.render_to_array(160, 120)
        second = widget.render_to_array(160, 120)
        assert np.count_nonzero(first[:, :, :3]) > 100
        np.testing.assert_array_equal(first, second)
        assert item.interactive_preview
        assert item.interactive_max_gaussians == 2
        assert widget.get_camera_state() == before
        item.set_interactive_preview(False)
        full = widget.render_to_array(160, 120)
        np.testing.assert_array_equal(first, full)
    finally:
        widget.close()


@pytest.mark.skipif(not HARDWARE_GL, reason='requires desktop OpenGL')
def test_reduced_preview_uploads_sorted_sample_to_gpu(qapp):
    from q3dviewer.base_glwidget import BaseGLWidget
    from q3dviewer.custom_items.gaussian_item import GaussianItem
    from q3dviewer.utils.cloud_io import get_example_gs
    from OpenGL.GL import (
        glBindBuffer, GL_SHADER_STORAGE_BUFFER, glGetIntegerv,
        GL_SHADER_STORAGE_BUFFER_BINDING, glGetBufferParameteriv,
        GL_BUFFER_SIZE, glFinish,
    )
    # The convenience wrapper does not populate its output with this EGL stack.
    from OpenGL.raw.GL.VERSION.GL_1_5 import glGetBufferSubData
    import ctypes
    from PySide6.QtTest import QTest

    widget = BaseGLWidget()
    item = GaussianItem(sort_backend='opengl')
    widget.add_item(item)
    widget.resize(160, 120)
    widget.show()
    assert QTest.qWaitForWindowExposed(widget, 3000)
    assert widget.isValid()
    try:
        data = np.tile(get_example_gs()[0:1].view(np.float32).reshape(1, -1), (5, 1))
        data[:, 2] = [5, 4, 3, 2, 1]
        item.set_data(gs_data=data)
        item.set_interactive_preview(True, max_gaussians=3)
        widget.makeCurrent()
        item.initialize()
        item.updateGS()
        item.view_matrix = np.eye(4, dtype=np.float32)
        item.sort_preview()
        glBindBuffer(GL_SHADER_STORAGE_BUFFER, item.ssbo_preview_gi)
        order = np.full(3, 99, dtype=np.uint32)
        glFinish()
        assert int(glGetIntegerv(GL_SHADER_STORAGE_BUFFER_BINDING)) == item.ssbo_preview_gi
        assert glGetBufferParameteriv(GL_SHADER_STORAGE_BUFFER, GL_BUFFER_SIZE) == 12
        glGetBufferSubData(GL_SHADER_STORAGE_BUFFER, 0, order.nbytes, ctypes.c_void_p(order.ctypes.data))
        np.testing.assert_array_equal(order, [4, 2, 0])
        assert item.preprocessGS() == 3
        item.view_matrix[2, 2] = -1
        item.sort_preview()
        glBindBuffer(GL_SHADER_STORAGE_BUFFER, item.ssbo_preview_gi)
        order = np.full(3, 99, dtype=np.uint32)
        glFinish()
        assert int(glGetIntegerv(GL_SHADER_STORAGE_BUFFER_BINDING)) == item.ssbo_preview_gi
        assert glGetBufferParameteriv(GL_SHADER_STORAGE_BUFFER, GL_BUFFER_SIZE) == 12
        glGetBufferSubData(GL_SHADER_STORAGE_BUFFER, 0, order.nbytes, ctypes.c_void_p(order.ctypes.data))
        np.testing.assert_array_equal(order, [0, 2, 4])
        item.set_interactive_preview(False)
        assert item.preprocessGS() == 5
        assert not item.sort_suspended
    finally:
        widget.close()
