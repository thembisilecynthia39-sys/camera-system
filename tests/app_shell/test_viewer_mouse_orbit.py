"""Mouse orbits must follow the screen axes through every camera orientation."""

from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from camera_system_app.domain.viewer import CameraMode
from camera_system_app.infrastructure.adapters.q3dviewer_adapter import Q3DViewerAdapter


class DragEvent:
    def __init__(self, position):
        self.position = QPointF(position)

    def localPos(self):
        return self.position

    def buttons(self):
        return Qt.MouseButton.RightButton

    def modifiers(self):
        return Qt.KeyboardModifier.NoModifier


@pytest.fixture
def adapter(qapp):
    viewer = Q3DViewerAdapter(Path(__file__).resolve().parents[2])
    viewer.widget.resize(640, 480)
    viewer.set_camera_mode(CameraMode.ORBIT)
    yield viewer
    viewer.release()
    viewer.widget.close()
    viewer.widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qapp.processEvents()


@pytest.mark.parametrize("euler", [
    (0.0, 0.0, 0.0),
    (0.0, -np.pi / 2, 0.0),
    (0.0, np.pi / 2, 0.0),
    (-np.pi / 2, 0.0, 0.0),
    (np.pi / 2, 0.0, 0.0),
    (0.4, -0.6, 0.8),
], ids=["front", "left", "right", "top", "bottom", "rolled"])
@pytest.mark.parametrize("delta, local_offset", [
    ((450, 0), (-5.0, 0.0, 0.0)),
    ((0, 450), (0.0, 5.0, 0.0)),
], ids=["horizontal", "vertical"])
def test_mouse_orbit_uses_independent_view_axes(adapter, euler, delta, local_offset):
    from q3dviewer.utils.maths import euler_to_matrix

    widget = adapter.widget
    center = np.array([1.0, 2.0, 3.0])
    widget.set_camera_state({"center": center, "euler": euler, "distance": 5.0})
    original_rotation = euler_to_matrix(euler)
    origin = QPoint(20, 20)
    destination = origin + QPoint(*delta)

    QTest.mousePress(widget, Qt.MouseButton.RightButton, pos=origin)
    widget.mouseMoveEvent(DragEvent(destination))
    QTest.mouseRelease(widget, Qt.MouseButton.RightButton, pos=destination)

    # 450 px at .2 degrees/px is a quarter turn about the initial screen axes.
    pose = adapter.get_camera_pose()
    expected = center + original_rotation @ np.asarray(local_offset)
    np.testing.assert_allclose(pose.position, expected, atol=1e-10)
    np.testing.assert_allclose(pose.target, center, atol=1e-10)
    assert widget.dist == pytest.approx(5.0)
    np.testing.assert_allclose(widget.get_view_matrix() @ np.r_[center, 1.0],
                               [0.0, 0.0, -5.0, 1.0], atol=1e-10)


@pytest.mark.parametrize("axis, quarter_offsets", [
    (0, [(-5, 0, 0), (0, 0, -5), (5, 0, 0), (0, 0, 5)]),
    (1, [(0, 5, 0), (0, 0, -5), (0, -5, 0), (0, 0, 5)]),
], ids=["horizontal", "vertical"])
def test_mouse_orbit_can_complete_two_turns_across_multiple_drags(adapter, axis, quarter_offsets):
    widget = adapter.widget
    center = np.array([1.0, 2.0, 3.0])
    widget.set_camera_state({"center": center, "euler": [0, 0, 0], "distance": 5.0})
    initial_view = widget.get_view_matrix().copy()

    for quarter in range(8):
        origin = QPoint(20, 20)
        QTest.mousePress(widget, Qt.MouseButton.RightButton, pos=origin)
        for step in range(1, 10):
            delta = QPoint(50 * step, 0) if axis == 0 else QPoint(0, 50 * step)
            destination = origin + delta
            widget.mouseMoveEvent(DragEvent(destination))
            np.testing.assert_allclose(widget.get_view_matrix() @ np.r_[center, 1.0],
                                       [0.0, 0.0, -5.0, 1.0], atol=1e-10)
        QTest.mouseRelease(widget, Qt.MouseButton.RightButton, pos=destination)
        np.testing.assert_allclose(adapter.get_camera_pose().position,
                                   center + quarter_offsets[quarter % 4], atol=1e-10)

    np.testing.assert_allclose(widget.get_view_matrix(), initial_view, atol=1e-10)
