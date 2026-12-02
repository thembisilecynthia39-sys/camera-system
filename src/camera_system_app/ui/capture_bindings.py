"""Bind the multiwebcam adapter to the capture page and application layer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from camera_system_app.application.controller import ApplicationController
from camera_system_app.domain import CaptureRuntimeStatus
from camera_system_app.infrastructure.network import ConnectionProbe, local_ipv4_addresses
from camera_system_app.ui.main_window import MainWindow

if TYPE_CHECKING:
    from camera_system_app.infrastructure.adapters import MultiWebcamCaptureAdapter


class CaptureBindings(QObject):
    def __init__(
        self,
        window: MainWindow,
        controller: ApplicationController,
        adapter: MultiWebcamCaptureAdapter,
        capture_completed_callback=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.window = window
        self.controller = controller
        self.adapter = adapter
        self.capture_completed_callback = capture_completed_callback
        self._shutdown = False
        self._last_camera_count = 0
        self._jetson_addresses = local_ipv4_addresses()
        self._network_endpoints = ["", ""]
        self._network_results = [None, None]
        self._network_messages = ["", ""]
        self._network_busy = [False, False]
        self._probe_targets = ["", ""]
        self._network_probes = [ConnectionProbe(self), ConnectionProbe(self)]
        for index, probe in enumerate(self._network_probes):
            probe.finished.connect(
                lambda online, message, index=index:
                self._on_network_probe_finished(index, online, message)
            )
        self._network_timer = QTimer(self)
        self._network_timer.setInterval(5000)
        self._network_timer.timeout.connect(self._refresh_network_status)

        adapter.view_changed.connect(self._on_view_changed)
        adapter.state_changed.connect(self._on_state_changed)
        adapter.capture_completed.connect(self._on_capture_completed)
        window.navigation.currentRowChanged.connect(self._on_page_changed)

    def initialize(self) -> None:
        self.adapter.initialize_view()
        self._on_page_changed(self.window.navigation.currentRow())
        QTimer.singleShot(0, self.adapter.start)
        self._network_timer.start()
        QTimer.singleShot(0, self._refresh_network_status)

    def shutdown(self) -> bool:
        if self._shutdown:
            return True
        stopped = self.adapter.stop()
        self._shutdown = stopped is not False
        if self._shutdown:
            self._network_timer.stop()
            for probe in self._network_probes:
                probe.deleteLater()
        return self._shutdown

    def _on_view_changed(self, view) -> None:
        self.window.capture_page.set_capture_widget(view)
        self._show_network_status()

    def _refresh_network_status(self) -> None:
        if self._shutdown:
            return
        self._jetson_addresses = local_ipv4_addresses()
        settings = self.controller.settings
        endpoints = (settings.wsl_service_url, settings.wired_service_url)
        for index, endpoint in enumerate(endpoints):
            endpoint = endpoint.strip()
            if endpoint != self._network_endpoints[index]:
                self._network_endpoints[index] = endpoint
                self._network_results[index] = None
                self._network_messages[index] = ""
            if endpoint and not self._network_busy[index]:
                self._network_busy[index] = True
                self._probe_targets[index] = endpoint
                self._network_probes[index].start(endpoint, port_only=True)
        self._show_network_status()

    def _on_network_probe_finished(self, index, online, message) -> None:
        self._network_busy[index] = False
        if self._shutdown:
            return
        if self._probe_targets[index] != self._network_endpoints[index]:
            self._refresh_network_status()
            return
        self._network_results[index] = online
        self._network_messages[index] = message
        self._show_network_status()

    def _show_network_status(self) -> None:
        update = getattr(self.adapter.current_view, "update_network_status", None)
        if not callable(update):
            return
        configured = [index for index, endpoint in enumerate(self._network_endpoints) if endpoint]
        if any(self._network_results[index] is True for index in configured):
            text, level = "已连接", "good"
        elif any(self._network_results[index] is None for index in configured):
            text, level = "检测中", "muted"
        elif configured:
            text, level = "未连接", "bad"
        else:
            text, level = "未配置", "muted"
        details = "\n\n".join(
            self._network_messages[index] or self._network_endpoints[index]
            for index in configured
        ) or "请在设置中填写 WSL 服务地址。"
        update(text, level, self._jetson_addresses, details)

    def _on_state_changed(self, state) -> None:
        disconnected = (
            self._last_camera_count > 0
            and state.camera_count < self._last_camera_count
        )
        self._last_camera_count = state.camera_count
        self.controller.on_capture_state_changed(state)
        if disconnected:
            message = "摄像头连接已变化：当前 {} 路，请检查 USB 连接后继续。".format(
                state.camera_count
            )
            self.window.statusBar().showMessage("● " + message)
        elif state.status in (
            CaptureRuntimeStatus.UNAVAILABLE,
            CaptureRuntimeStatus.ERROR,
        ):
            self.window.statusBar().showMessage("● " + state.message)

    def _on_capture_completed(self, event) -> None:
        self.controller.on_capture_completed(event)
        self.window.statusBar().showMessage(
            "✓ 八个固定视角采集完成：{}".format(event.capture_dir)
        )
        if self.capture_completed_callback:
            self.capture_completed_callback(event)

    def _on_page_changed(self, index: int) -> None:
        active_page = (
            self.window.pages[index]
            if 0 <= index < len(self.window.pages)
            else None
        )
        transferred = self.adapter.set_result_review_active(
            active_page is self.window.result_page
        )
        if not transferred and active_page is self.window.result_page:
            self.window.statusBar().showMessage(
                "● 正在录制，无法将 GPU 完全切换到结果查看。请先停止录制。"
            )
