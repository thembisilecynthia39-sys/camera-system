"""Regression coverage for status churn during continuous camera preview."""

import pytest
from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from multiwebcam.ui.components import StatusBadge
from multiwebcam.ui.theme import Palette, app_stylesheet
from multiwebcam.ui.views import GridView, SourceTile


class _StatusEvents(QObject):
    """Observe real Qt style and property changes on status widgets."""

    def __init__(self, *widgets):
        super().__init__()
        self.changes = []
        for widget in widgets:
            widget.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.PaletteChange, QEvent.DynamicPropertyChange):
            self.changes.append((watched, event.type()))
        return False


@pytest.mark.parametrize("level, text", [("warn", "警告"), ("bad", "严重")])
def test_preview_frames_preserve_quality_status_without_style_churn(level, text):
    tile = SourceTile(0, "Camera")
    tile.setStyleSheet(app_stylesheet())
    tile.set_connected(True)
    tile.update_quality(level.upper(), level)
    events = _StatusEvents(tile._state_chip, tile._state_dot, tile._quality_label)
    frame = QPixmap(16, 16)

    for index in range(30):
        tile.display_frame(frame)
        assert tile._state_chip.text() == text
        tile.update_quality(f"{level.upper()} | sharp {index}", level)

    assert not events.changes
    assert tile._quality_label.toolTip() == f"{level.upper()} | sharp 29"

    tile.set_error("Disconnected")
    assert tile._state_chip.text() == "离线"
    assert events.changes
    tile.display_frame(frame)
    assert tile._state_chip.text() == "在线"


def test_unignoring_restores_connection_status_without_a_connection_change():
    tile = SourceTile(0, "Camera")
    tile.set_connected(True)
    tile.set_ignored(True)
    tile.set_connected(True)
    assert tile._state_chip.text() == "忽略"

    tile.set_ignored(False)
    assert tile._state_chip.text() == "在线"
    tile.set_connected(False)
    assert tile._state_chip.text() == "未连接"


def test_continuous_frames_do_not_refresh_camera_count_or_unchanged_alerts():
    view = GridView(capture_only=True)
    view.setStyleSheet(app_stylesheet())
    view.add_source(0, "Camera 0")
    view.add_source(1, "Camera 1")
    view.set_source_error(1, "Disconnected")
    frame = QPixmap(16, 16)
    view.display_frames({0: frame})
    events = _StatusEvents(
        view._system_status.cameras,
        view._alert_rows[0][1],
        view._alert_rows[0][2],
    )

    for _ in range(30):
        view.display_frames({0: frame})

    assert view._system_status.cameras._label.text() == "1 路摄像头"
    assert view._alert_rows[0][2].text() == "检测到 1 路断连，请检查或重新加载"
    assert not events.changes

    view.display_frames({1: frame})
    assert view._system_status.cameras._label.text() == "2 路摄像头"
    assert view._alert_rows[0][2].text() == "暂无告警"
    assert events.changes


def test_status_badge_text_updates_do_not_repolish_an_unchanged_severity():
    badge = StatusBadge("camera", "1 路摄像头")
    badge.setStyleSheet(app_stylesheet())
    badge.set_status("1 路摄像头", "good")
    events = _StatusEvents(badge)

    badge.set_status("1 路摄像头", "good")
    badge.set_status("2 路摄像头", "good")

    assert badge._label.text() == "2 路摄像头"
    assert not events.changes

    badge.set_status("0 路摄像头", "bad")
    assert events.changes


@pytest.mark.parametrize(
    "state, expected_color",
    [("good", Palette.SUCCESS), ("warn", Palette.WARNING), ("bad", Palette.DANGER)],
)
def test_status_badge_repaints_indicator_after_it_is_shown(state, expected_color):
    app = QApplication.instance() or QApplication([])
    badge = StatusBadge("activity", "待机", show_muted_indicator=False)
    badge.setStyleSheet(app_stylesheet())
    badge.show()
    app.processEvents()

    badge.set_status("运行状态已变化", state)
    app.processEvents()

    pixels = badge._dot.grab().toImage()
    actual_color = pixels.pixelColor(pixels.width() // 2, pixels.height() // 2)
    assert actual_color.name() == expected_color.lower()
    badge.close()
