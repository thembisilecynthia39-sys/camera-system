"""Opt-in GPU regressions for Gaussian detail and transparent accumulation."""

from __future__ import annotations

import ctypes
import os

import numpy as np
import pytest


HARDWARE_GL = os.environ.get("CAMERA_SYSTEM_HARDWARE_GL_TEST") == "1"
pytestmark = pytest.mark.skipif(not HARDWARE_GL, reason="requires desktop OpenGL")

if HARDWARE_GL:
    from PySide6.QtGui import QSurfaceFormat

    _format = QSurfaceFormat()
    _format.setRenderableType(QSurfaceFormat.OpenGL)
    _format.setVersion(4, 3)
    _format.setProfile(QSurfaceFormat.CoreProfile)
    _format.setDepthBufferSize(24)
    QSurfaceFormat.setDefaultFormat(_format)


def gaussian_data(count=1, scale=0.125, alpha=0.5, pixel_center=False):
    data = np.zeros((count, 14), dtype=np.float32)
    data[:, 2] = -2.0
    if pixel_center:
        data[:, :2] = 1.0 / 64.0
    data[:, 3] = 1.0  # identity quaternion, wxyz
    data[:, 7:10] = scale
    data[:, 10] = alpha
    return data


@pytest.fixture
def open_scene(qapp):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtTest import QTest
    from q3dviewer.base_glwidget import BaseGLWidget
    from q3dviewer.custom_items.gaussian_item import GaussianItem

    class FixedView(BaseGLWidget):
        def get_view_matrix(self):
            return np.eye(4, dtype=np.float32)

        def get_projection_matrix(self, width=None, height=None):
            return np.array([
                [1, 0, 0, 0],
                [0, 1, 0, 0],
                [0, 0, -1.02, -0.202],
                [0, 0, -1, 0],
            ], dtype=np.float32)

    widgets = []

    def create(data):
        widget = FixedView()
        widgets.append(widget)
        widget.resize(128, 128)
        widget.set_color(np.array([0., 0., 0., 1.], np.float32))
        item = GaussianItem(sort_backend="opengl")
        widget.add_item(item)
        item.set_data(gs_data=data)
        widget.show()
        assert QTest.qWaitForWindowExposed(widget, 3000)
        assert widget.isValid()
        QTest.qWait(100)
        return widget, item

    yield create
    for widget in widgets:
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


def widget_pixels(widget):
    image = widget.grabFramebuffer()
    image = image.convertToFormat(image.Format_RGBA8888)
    bits = image.bits()
    if hasattr(bits, "setsize"):
        bits.setsize(image.byteCount())
    return np.frombuffer(bits, np.uint8).reshape(image.height(), image.width(), 4).copy()


def screen_pixels(widget):
    """Observe the presented window without repainting or reading its GL FBO."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QGuiApplication

    position = widget.mapToGlobal(QPoint(0, 0))
    image = QGuiApplication.primaryScreen().grabWindow(
        0, position.x(), position.y(), widget.width(), widget.height()).toImage()
    image = image.convertToFormat(image.Format_RGBA8888)
    bits = image.bits()
    if hasattr(bits, "setsize"):
        bits.setsize(image.byteCount())
    return np.frombuffer(bits, np.uint8).reshape(image.height(), image.width(), 4).copy()


def test_small_gaussian_preserves_source_opacity_and_pixel_footprint(open_scene):
    from OpenGL.GL import GL_SHADER_STORAGE_BUFFER, glBindBuffer, glFinish
    from OpenGL.raw.GL.VERSION.GL_1_5 import glGetBufferSubData

    widget, item = open_scene(gaussian_data(scale=0.00625, alpha=0.5))
    widget_pixels(widget)
    widget.makeCurrent()
    try:
        prep = np.empty(14, dtype=np.float32)
        glBindBuffer(GL_SHADER_STORAGE_BUFFER, item.ssbo_pp)
        glFinish()
        glGetBufferSubData(GL_SHADER_STORAGE_BUFFER, 0, prep.nbytes,
                           ctypes.c_void_p(prep.ctypes.data))
        # fx=64, z=-2, scale=.00625 -> variance .04; filter adds .075.
        np.testing.assert_allclose(prep[[3, 5, 13]], [1 / .115, 1 / .115, .5], rtol=1e-4)
    finally:
        widget.doneCurrent()


def test_sub_byte_opacity_accumulates_in_live_frame_and_sized_export(open_scene):
    from PySide6.QtTest import QTest

    widget, _item = open_scene(gaussian_data(count=1024, alpha=1 / 1024, pixel_center=True))
    live = widget_pixels(widget)
    exported = widget.render_to_array(128, 128)
    # .5 * (1 - (1 - 1/1024)**1024) is about 81/255.
    for frame in (live, exported):
        assert 70 <= int(frame[:, :, 0].max()) <= 90
    np.testing.assert_allclose(live[:, :, :3], exported[:, :, :3], atol=1)

    widget.resize(192, 96)
    QTest.qWait(100)
    resized = widget_pixels(widget)
    assert resized.shape == (96, 192, 4)
    assert 70 <= int(resized[:, :, 0].max()) <= 90


def test_weak_splats_preserve_premultiplied_transparent_export(open_scene):
    widget, _item = open_scene(gaussian_data(count=1024, alpha=1 / 1024, pixel_center=True))
    widget.set_color(np.array([0., 0., 0., 0.], np.float32))
    frame = widget.render_to_array(128, 128)
    assert 150 <= int(frame[:, :, 3].max()) <= 175
    assert 70 <= int(frame[:, :, 0].max()) <= 90
    assert np.all(frame[:, :, 0] <= frame[:, :, 3])
    np.testing.assert_allclose(frame[:, :, :3] * 2., frame[:, :, 3:4].repeat(3, axis=2), atol=2)


def test_opaque_gaussian_can_cover_a_pixel_without_an_alpha_cap(open_scene):
    widget, _item = open_scene(gaussian_data(alpha=1.0, pixel_center=True))
    widget.set_color(np.array([0., 0., 0., 0.], np.float32))
    frame = widget.render_to_array(128, 128)
    assert int(frame[:, :, 3].max()) == 255


@pytest.mark.parametrize("mode", ["standard", "sphere_wireframe", "sphere_solid"])
def test_sh_degree_updates_each_nonzero_color_band_without_reloading(open_scene, mode):
    data = np.pad(gaussian_data(alpha=1.0), ((0, 0), (0, 45)))
    # With the camera at the origin, the center ray is -Z. Each higher
    # degree adds one independently observable channel: R, then G, then B.
    data[0, 17] = 0.5  # Y(1, 0), red
    data[0, 30] = 0.5  # Y(2, 0), green
    data[0, 49] = 0.5  # Y(3, 0), blue
    widget, item = open_scene(data)
    item.set_display_mode(mode)
    assert item.render_controller.mode == mode
    source_buffer = item.gpu_data.gs_data
    previous = None

    for degree in range(4):
        item.set_sh_degree(degree)
        frame = widget_pixels(widget)
        assert int(frame[:, :, :3].max()) > 20
        if previous is not None:
            difference = np.abs(frame.astype(int) - previous.astype(int))
            assert int(difference[:, :, degree - 1].max()) > 10
            other_channels = [channel for channel in range(3) if channel != degree - 1]
            assert int(difference[:, :, other_channels].max()) <= 1
        previous = frame

    assert item.gpu_data.gs_data is source_buffer


def test_sphere_uniform_color_is_independent_of_sh_degree(open_scene):
    data = np.pad(gaussian_data(alpha=1.0), ((0, 0), (0, 45)))
    data[0, 17] = 0.5
    data[0, 30] = 0.5
    data[0, 49] = 0.5
    widget, item = open_scene(data)
    item.set_display_mode("sphere_solid")
    item.set_sphere_settings(color_mode="uniform", color=(0.2, 0.6, 0.9))
    item.set_sh_degree(0)
    dc_frame = widget_pixels(widget)

    item.set_sh_degree(3)

    np.testing.assert_array_equal(widget_pixels(widget), dc_frame)


def test_float_scene_preserves_depth_and_releases_its_gpu_storage(open_scene):
    from OpenGL.GL import (
        GL_DEPTH_BUFFER_BIT, GL_DEPTH_COMPONENT, GL_FLOAT,
        glClear, glClearDepth, glIsTexture, glReadPixels,
    )
    from q3dviewer.base_item import BaseItem

    class DepthProbe(BaseItem):
        def paint(self):
            glClearDepth(.25)
            glClear(GL_DEPTH_BUFFER_BIT)
            glClearDepth(1.)

    widget, _item = open_scene(gaussian_data())
    widget.add_item(DepthProbe())
    widget_pixels(widget)
    widget.makeCurrent()
    try:
        depth = np.frombuffer(glReadPixels(64, 64, 1, 1, GL_DEPTH_COMPONENT, GL_FLOAT), np.float32)
        assert float(depth[0]) == pytest.approx(.25, abs=1e-5)
        target = getattr(widget, "_scene_target", None)
        assert target is not None
        texture = int(target.fbo.texture())
        del target
    finally:
        widget.doneCurrent()
    widget.cleanup_gl()
    widget.makeCurrent()
    try:
        assert not glIsTexture(texture)
    finally:
        widget.doneCurrent()


def test_qt_text_remains_visible_over_a_float_gaussian_scene(open_scene):
    from q3dviewer.custom_items.text_item import Text2DItem

    widget, _item = open_scene(gaussian_data())
    widget.add_item(Text2DItem(text="XYZ", pos=(8, 30), color="red", size=16))
    for frame in (widget_pixels(widget), widget.render_to_array(192, 96), widget_pixels(widget)):
        rgb = frame[:, :, :3].astype(np.int16)
        red_text = (rgb[:, :, 0] > rgb[:, :, 1] + 30) & (rgb[:, :, 0] > rgb[:, :, 2] + 30)
        assert np.count_nonzero(red_text[:40, :80]) > 30


@pytest.mark.skipif(
    os.environ.get("QT_XCB_GL_INTEGRATION") == "xcb_egl",
    reason="screen presentation uses the application's default GLX backend",
)
def test_composited_float_scene_survives_click_and_repeated_repaints(qapp, tmp_path):
    from pathlib import Path
    from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
    from PySide6.QtTest import QTest
    from camera_system_app.config.settings import SettingsManager
    from camera_system_app.infrastructure.paths import AppPaths
    from camera_system_app.ui.main_window import MainWindow
    from camera_system_app.ui.theme import application_stylesheet
    from camera_system_app.ui.viewer_bindings import ViewerBindings

    project_root = Path(__file__).resolve().parents[2]
    path = Path(os.environ.get("CAMERA_SYSTEM_HARDWARE_PLY", project_root / "result/book3DGS.ply"))
    if not path.is_file():
        pytest.skip("requires a local PLY; set CAMERA_SYSTEM_HARDWARE_PLY")
    paths = AppPaths.discover(project_root=str(project_root), environment={"HOME": str(tmp_path)})
    previous_style = qapp.styleSheet()
    qapp.setStyleSheet(application_stylesheet())
    window = MainWindow(paths, SettingsManager(paths).defaults())
    bindings = ViewerBindings(window, project_root, window)
    try:
        window.resize(1280, 840)
        window.show()
        window.raise_()
        window.activateWindow()
        window.navigation.setCurrentRow(2)
        bindings.open_result(str(path))
        for _ in range(100):
            QTest.qWait(50)
            if bindings._adapter is not None and bindings._worker is None:
                break
        assert bindings._adapter is not None and bindings._worker is None
        # Adding the GL viewport can recreate the native top-level window.
        window.raise_()
        window.activateWindow()
        assert QTest.qWaitForWindowActive(window, 3000)
        QTest.qWait(300)
        widget = bindings._adapter.widget
        origin = widget.mapTo(window, QPoint(0, 0))
        region = np.s_[origin.y() + 12:origin.y() + widget.height() - 12,
                       origin.x() + 12:origin.x() + widget.width() - 12, :3]
        initial = screen_pixels(window)[region]
        assert np.count_nonzero(initial.max(2) > 60) > 1000

        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, pos=widget.rect().center())
        for _ in range(5):
            widget.update()
            QTest.qWait(80)
            # grabFramebuffer/glReadPixels synchronize the GPU and hide this bug.
            presented = screen_pixels(window)[region]
            np.testing.assert_allclose(presented, initial, atol=1)
    finally:
        bindings.shutdown()
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qapp.processEvents()
        qapp.setStyleSheet(previous_style)
