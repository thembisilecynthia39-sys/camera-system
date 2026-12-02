"""Settings expose live local addresses without changing task configuration."""

from types import SimpleNamespace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import socket
import threading
import time

import pytest

from PySide6.QtWidgets import QLabel, QPushButton
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest

from camera_system_app.config.settings import SettingsManager
from camera_system_app.infrastructure.paths import AppPaths
from camera_system_app.ui.pages import settings as settings_module


def _label(page, name):
    matches = [item for item in page.findChildren(QLabel) if item.accessibleName() == name]
    assert matches, "Missing settings information: " + name
    return matches[0]


def _refresh_button(page):
    buttons = [
        item for item in page.findChildren(QPushButton)
        if item.accessibleName() == "刷新 Jetson 地址"
    ]
    assert buttons, "Settings must allow refreshing current addresses"
    return buttons[0]


@pytest.fixture
def make_page(tmp_path, monkeypatch, qapp):
    pages = []

    def create(addresses):
        monkeypatch.setattr(
            settings_module, "local_ipv4_addresses", lambda: list(addresses), raising=False
        )
        paths = AppPaths.discover(project_root=str(tmp_path))
        settings = SettingsManager(paths).defaults()
        page = settings_module.SettingsPage(settings, str(paths.config_file))
        pages.append(page)
        page.show()
        qapp.processEvents()
        return page

    yield create
    for page in pages:
        page.close()
        page.deleteLater()
    qapp.processEvents()


def test_settings_show_running_client_and_current_interface(make_page):
    page = make_page([("wlan0", "192.168.31.176")])

    assert "已开启" in _label(page, "TX 客户端状态").text()
    assert "192.168.31.176" in _label(page, "Jetson 当前 IPv4 地址").text()
    assert "wlan0" in _label(page, "Jetson 当前 IPv4 地址").text()


def test_refresh_replaces_stale_addresses_and_preserves_unsaved_settings(make_page):
    addresses = [("wlan0", "192.168.31.176")]
    page = make_page(addresses)
    page._service_url.setText("http://192.168.31.50:8000")
    before = page.values()
    addresses[:] = [("eth0", "192.168.31.177"), ("wlan0", "192.168.31.178")]

    _refresh_button(page).click()

    shown = _label(page, "Jetson 当前 IPv4 地址").text()
    assert "192.168.31.176" not in shown
    assert "eth0" in shown and "192.168.31.177" in shown
    assert "wlan0" in shown and "192.168.31.178" in shown
    assert page.values() == before


def test_disconnected_client_stays_running_with_no_address(make_page):
    page = make_page([])

    assert "已开启" in _label(page, "TX 客户端状态").text()
    assert "未检测到" in _label(page, "Jetson 当前 IPv4 地址").text()
    assert page._save_button.isEnabled()


def test_address_read_failure_removes_stale_address(make_page, monkeypatch):
    page = make_page([("wlan0", "192.168.31.176")])

    def unavailable():
        raise OSError("network enumeration unavailable")

    monkeypatch.setattr(settings_module, "local_ipv4_addresses", unavailable)
    _refresh_button(page).click()

    shown = _label(page, "Jetson 当前 IPv4 地址").text()
    assert "读取失败" in shown
    assert "192.168.31.176" not in shown
    assert "已开启" in _label(page, "TX 客户端状态").text()


def test_reopening_settings_refreshes_addresses(make_page, qapp):
    addresses = [("wlan0", "192.168.31.176")]
    page = make_page(addresses)
    page.hide()
    addresses[:] = [("wlan0", "192.168.31.199")]

    page.show()
    qapp.processEvents()

    assert "192.168.31.199" in _label(page, "Jetson 当前 IPv4 地址").text()
    assert "192.168.31.176" not in _label(page, "Jetson 当前 IPv4 地址").text()


def test_address_reader_filters_inactive_non_ipv4_and_non_unicast_addresses(monkeypatch):
    from PySide6.QtNetwork import QNetworkInterface
    from camera_system_app.infrastructure.network import local_ipv4_addresses

    flags = QNetworkInterface.InterfaceFlag
    up = flags.IsUp | flags.IsRunning

    def interface(name, state, addresses):
        return SimpleNamespace(
            name=lambda: name,
            flags=lambda: state,
            addressEntries=lambda: [
                SimpleNamespace(ip=lambda text=text: SimpleNamespace(toString=lambda: text))
                for text in addresses
            ],
        )

    monkeypatch.setattr(QNetworkInterface, "allInterfaces", lambda: [
        interface("eth0", flags.IsUp, ["192.168.31.200"]),
        interface("lo", up | flags.IsLoopBack, ["127.0.0.1"]),
        interface("wlan0", up, [
            "192.168.31.176", "fe80::1", "192.168.31.176", "192.168.31.177",
            "169.254.1.2", "0.0.0.0", "224.0.0.1", "127.0.0.2",
        ]),
    ])

    assert local_ipv4_addresses() == [
        ("wlan0", "192.168.31.176"), ("wlan0", "192.168.31.177")
    ]


@pytest.fixture
def rx_service():
    state = SimpleNamespace(status=200, body=b'{"status":"ok"}', paused=False, paths=[])
    release = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state.paths.append(self.path)
            if state.paused:
                release.wait(5)
            self.send_response(state.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(state.body)))
            self.end_headers()
            try:
                self.wfile.write(state.body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(
        target=lambda: server.serve_forever(poll_interval=0.01), daemon=True
    )
    thread.start()
    try:
        yield state, "http://127.0.0.1:{}".format(server.server_port), release
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _connection_button(page, name):
    matches = [item for item in page.findChildren(QPushButton) if item.text() == name]
    assert matches, "Missing connection verification button: " + name
    return matches[0]


def _wait_for_check(page, button):
    deadline = time.monotonic() + 4
    while not button.isEnabled() and time.monotonic() < deadline:
        QTest.qWait(10)
    assert button.isEnabled(), "Connection verification did not finish within its deadline"
    return page._connection_result


@pytest.mark.parametrize("button_name, expected", [
    ("验证 RX 端口", "TCP 已连通"),
    ("验证 TX ↔ RX 通信", "TX ↔ RX 通信正常"),
])
def test_connection_buttons_verify_the_unsaved_endpoint(
    make_page, rx_service, button_name, expected
):
    state, endpoint, _ = rx_service
    page = make_page([("wlan0", "192.168.31.176")])
    page._service_url.setText(endpoint)
    before = page.values()
    button = _connection_button(page, button_name)

    button.click()
    result = _wait_for_check(page, button)

    assert result.property("status") == "success"
    assert expected in result.accessibleName()
    assert page.values() == before
    if "通信" in button_name:
        assert state.paths == ["/health"]
        assert "HTTP 200" in result.accessibleName()
        assert "status=ok" in result.accessibleName()
    else:
        assert state.paths == []
        assert "TX" in result.accessibleName() and "RX" in result.accessibleName()


@pytest.mark.parametrize("status, body, detail", [
    (503, b'{"status":"ok"}', "HTTP 503"),
    (200, b'not json', "JSON"),
    (200, b'{"status":"error"}', "status=ok"),
    (200, b'[]', "status=ok"),
])
def test_http_checks_reject_non_rx_or_unhealthy_responses(
    make_page, rx_service, status, body, detail
):
    state, endpoint, _ = rx_service
    state.status, state.body = status, body
    page = make_page([])
    page._service_url.setText(endpoint)
    button = _connection_button(page, "验证 TX ↔ RX 通信")

    button.click()
    result = _wait_for_check(page, button)

    assert result.property("status") == "danger"
    assert detail in result.accessibleName()
    assert page._service_url.isEnabled()


def test_port_check_reports_connection_refusal(make_page):
    page = make_page([])
    with socket.socket() as closed_port:
        closed_port.bind(("127.0.0.1", 0))
        page._service_url.setText(
            "http://127.0.0.1:{}".format(closed_port.getsockname()[1])
        )
        button = _connection_button(page, "验证 RX 端口")
        button.click()
        result = _wait_for_check(page, button)

    assert result.property("status") == "danger"
    assert "失败" in result.accessibleName()


def test_health_verification_keeps_the_ui_responsive(make_page, rx_service):
    state, endpoint, release = rx_service
    state.paused = True
    page = make_page([])
    page._service_url.setText(endpoint)
    button = _connection_button(page, "验证 TX ↔ RX 通信")
    heartbeats = []

    button.click()
    QTimer.singleShot(0, lambda: heartbeats.append(True))
    QTest.qWait(30)

    assert heartbeats
    assert not button.isEnabled()
    assert not _connection_button(page, "验证 RX 端口").isEnabled()
    release.set()
    assert _wait_for_check(page, button).property("status") == "success"


def test_unresponsive_rx_times_out_and_restores_controls(make_page, rx_service):
    state, endpoint, _ = rx_service
    state.paused = True
    page = make_page([])
    page._service_url.setText(endpoint)
    button = _connection_button(page, "验证 TX ↔ RX 通信")

    button.click()
    page._connection_probe._timer.start(50)
    result = _wait_for_check(page, button)

    assert result.property("status") == "danger"
    assert "超时" in result.accessibleName()
    assert page._service_url.isEnabled()
    assert _connection_button(page, "验证 RX 端口").isEnabled()


def test_editing_the_address_clears_an_old_success(make_page, rx_service):
    _, endpoint, _ = rx_service
    page = make_page([])
    page._service_url.setText(endpoint)
    button = _connection_button(page, "验证 TX ↔ RX 通信")
    button.click()
    assert _wait_for_check(page, button).property("status") == "success"

    page._service_url.setText("http://192.0.2.1:8000")

    assert page._connection_result.property("status") == "info"
    assert "重新验证" in page._connection_result.accessibleName()


@pytest.mark.parametrize("endpoint", ["", "invalid", "http://host:bad", "http://host:70000"])
def test_invalid_connection_addresses_fail_without_blocking(make_page, endpoint):
    page = make_page([])
    page._service_url.setText(endpoint)
    button = _connection_button(page, "验证 RX 端口")

    button.click()
    result = _wait_for_check(page, button)

    assert result.property("status") == "danger"
    assert "地址" in result.accessibleName()
    assert page._service_url.isEnabled()
