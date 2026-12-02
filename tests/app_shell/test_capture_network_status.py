"""Exercise the workstation indicators against a real local TCP listener."""
from dataclasses import replace
from types import SimpleNamespace
import time

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from camera_system_app.config.settings import SettingsManager
from camera_system_app.infrastructure.paths import AppPaths
from camera_system_app.ui import capture_bindings as bindings_module
from camera_system_app.ui.main_window import MainWindow
from multiwebcam.ui.theme import Palette, app_stylesheet
from multiwebcam.ui.views import GridView


class _CameraAdapter(QObject):
    view_changed = Signal(object)
    state_changed = Signal(object)
    capture_completed = Signal(object)

    def __init__(self):
        super().__init__()
        self.current_view = GridView(capture_only=True)
        self.current_view.setStyleSheet(app_stylesheet())

    def initialize_view(self):
        self.view_changed.emit(self.current_view)

    def start(self):
        pass

    def set_result_review_active(self, active):
        return True

    def stop(self):
        self.current_view.shutdown()
        return True


@pytest.fixture
def workstation(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    addresses = [("eth0", "192.168.77.1")]
    monkeypatch.setattr(bindings_module, "local_ipv4_addresses", lambda: list(addresses), raising=False)
    environment = {name: str(tmp_path / name.lower()) for name in (
        "HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"
    )}
    paths = AppPaths.discover(project_root=str(tmp_path), environment=environment)
    settings = SettingsManager(paths).defaults()
    controller = SimpleNamespace(settings=settings)
    window = MainWindow(paths, settings)
    adapter = _CameraAdapter()
    binding = bindings_module.CaptureBindings(window, controller, adapter, parent=window)
    window.show()
    try:
        yield SimpleNamespace(app=app, addresses=addresses, controller=controller,
                              binding=binding, adapter=adapter,
                              bar=adapter.current_view._bottom_status)
    finally:
        binding.shutdown()
        window.close()
        window.deleteLater()
        app.processEvents()


def _wait_for_state(badge, expected):
    deadline = time.monotonic() + 4
    while badge.property("state") != expected and time.monotonic() < deadline:
        QTest.qWait(10)
    assert badge.property("state") == expected, badge._label.text()


def test_configured_wired_service_lights_both_indicators(workstation):
    server = QTcpServer()
    assert server.listen(QHostAddress.LocalHost, 0)
    endpoint = "http://127.0.0.1:{}".format(server.serverPort())
    workstation.controller.settings = replace(
        workstation.controller.settings, wired_service_url=endpoint
    )
    try:
        workstation.binding.initialize()
        _wait_for_state(workstation.bar.client_one, "good")
        assert workstation.bar.client_two.property("state") == "good"
        assert endpoint in workstation.bar.client_one.toolTip()
        assert "192.168.77.1" in workstation.bar.client_two.toolTip()
        for badge in (workstation.bar.client_one, workstation.bar.client_two):
            pixels = badge._dot.grab().toImage()
            assert pixels.pixelColor(pixels.width() // 2, pixels.height() // 2).name() == Palette.SUCCESS.lower()
    finally:
        server.close()


def test_unconfigured_wsl_and_disconnected_local_network_are_explicit(workstation):
    workstation.addresses.clear()
    workstation.binding.initialize()
    QTest.qWait(20)
    assert "未配置" in workstation.bar.client_one._label.text()
    assert workstation.bar.client_one.property("state") == "muted"
    assert workstation.bar.client_one._dot.isHidden()
    assert "未联网" in workstation.bar.client_two._label.text()
    assert workstation.bar.client_two.property("state") == "bad"


def test_wsl_indicator_follows_updated_user_settings(workstation):
    server = QTcpServer()
    assert server.listen(QHostAddress.LocalHost, 0)
    endpoint = "http://127.0.0.1:{}".format(server.serverPort())
    workstation.controller.settings = replace(
        workstation.controller.settings, wsl_service_url=endpoint
    )
    try:
        workstation.binding.initialize()
        _wait_for_state(workstation.bar.client_one, "good")
        workstation.controller.settings = replace(
            workstation.controller.settings, wsl_service_url=""
        )
        workstation.binding._refresh_network_status()
        assert "未配置" in workstation.bar.client_one._label.text()
        assert workstation.bar.client_one.property("state") == "muted"
    finally:
        server.close()
