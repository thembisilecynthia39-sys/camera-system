"""Unified settings editor with grouped, scrollable sections."""

from __future__ import annotations

from typing import Any, Dict

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from camera_system_app.config.settings import AppSettings
from camera_system_app.infrastructure.network import ConnectionProbe, local_ipv4_addresses
from camera_system_app.ui.pages.base import BasePage
from camera_system_app.ui.widgets import (
    SafeDoubleSpinBox,
    SafeSpinBox,
    StatusBanner,
)


class SettingsPage(BasePage):
    save_requested = Signal(object)
    update_service_url_requested = Signal(str)

    def __init__(self, settings: AppSettings, config_file: str, parent=None) -> None:
        super().__init__(
            "设置",
            "统一管理服务连接、数据目录、任务超时和日志级别。",
            parent,
            eyebrow="系统 · 工作站配置",
        )
        self._status = StatusBanner(
            "配置来源：" + config_file,
            "info",
        )
        self.layout.addWidget(self._status)

        self._create_fields(settings)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setAccessibleName("设置分组")
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(14)

        runtime = self._section(
            content_layout,
            "TX 运行状态",
            "查看本机客户端状态与网卡地址；本页显示期间每 5 秒更新地址。",
        )
        runtime_form = QFormLayout()
        runtime_form.setSpacing(12)
        self._tx_status = QLabel("已开启 · TX 客户端正在运行")
        self._tx_status.setAccessibleName("TX 客户端状态")
        self._tx_status.setWordWrap(True)
        self._jetson_addresses = QLabel("打开设置时读取本机地址")
        self._jetson_addresses.setAccessibleName("Jetson 当前 IPv4 地址")
        self._jetson_addresses.setWordWrap(True)
        self._jetson_addresses.setTextInteractionFlags(
            Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard
        )
        runtime_form.addRow("TX 客户端", self._tx_status)
        runtime_form.addRow("Jetson 当前 IPv4", self._jetson_addresses)
        runtime.addLayout(runtime_form)
        self._refresh_network_button = QPushButton("刷新本机地址")
        self._refresh_network_button.setAccessibleName("刷新 Jetson 地址")
        self._refresh_network_button.clicked.connect(self._refresh_network_status)
        runtime.addWidget(self._refresh_network_button)
        self._address_refresh_timer = QTimer(self)
        self._address_refresh_timer.setInterval(5000)
        self._address_refresh_timer.timeout.connect(self._refresh_network_status)

        connection = self._section(
            content_layout,
            "服务连接",
            "填写 Jetson 能访问的 WSL 或 Linux 重建服务地址。",
        )
        connection_form = QFormLayout()
        connection_form.setSpacing(12)
        address_row = QHBoxLayout()
        self._update_service_url_button = QPushButton("更新传输与重建地址")
        self._update_service_url_button.setAccessibleName("更新传输与重建地址")
        self._update_service_url_button.setToolTip(
            "仅保存原有 RX 地址；有线地址和其他选项请使用下方“保存设置”。"
        )
        self._update_service_url_button.clicked.connect(
            lambda: self.update_service_url_requested.emit(self._service_url.text())
        )
        address_row.addWidget(self._service_url, 1)
        address_row.addWidget(self._update_service_url_button)
        connection_form.addRow("Wi-Fi RX 地址和端口", address_row)
        connection_form.addRow("有线 RX 地址和端口", self._wired_service_url)
        connection_form.addRow("RX 探测路径", self._health_path)
        connection_form.addRow("照片上传路径", self._upload_path)
        connection_form.addRow("上传去重", self._upload_deduplication_confirmed)
        connection.addLayout(connection_form)
        connection_actions = QHBoxLayout()
        connection_actions.setSpacing(12)
        self._port_check_button = QPushButton("验证 RX 端口")
        self._port_check_button.setAccessibleName("验证 RX 端口")
        self._communication_check_button = QPushButton("验证 TX ↔ RX 通信")
        self._communication_check_button.setAccessibleName("验证 TX 与 RX 通信")
        connection_actions.addWidget(self._port_check_button, 1)
        connection_actions.addWidget(self._communication_check_button, 1)
        self._wired_check_button = QPushButton("验证有线 RX 通信")
        self._wired_check_button.setAccessibleName("验证有线 RX 通信")
        connection_actions.addWidget(self._wired_check_button, 1)
        connection.addLayout(connection_actions)
        connection_hint = QLabel(
            "两条线路同时可用；在传输页面为每个任务选择 Wi-Fi 或网线。选定后不会自动换线。"
        )
        connection_hint.setObjectName("mutedText")
        connection_hint.setWordWrap(True)
        connection.addWidget(connection_hint)
        self._connection_result = StatusBanner("尚未验证当前 RX 地址。", "info")
        connection.addWidget(self._connection_result)
        self._connection_probe = ConnectionProbe(self)
        self._connection_probe.finished.connect(self._on_connection_checked)
        self._port_check_button.clicked.connect(lambda: self._start_connection_check(True))
        self._communication_check_button.clicked.connect(
            lambda: self._start_connection_check(False)
        )
        self._wired_check_button.clicked.connect(
            lambda: self._start_connection_check(False, wired=True)
        )
        self._service_url.textChanged.connect(self._reset_connection_result)
        self._wired_service_url.textChanged.connect(self._reset_connection_result)
        self._health_path.textChanged.connect(self._reset_connection_result)

        storage = self._section(
            content_layout,
            "数据目录",
            "相对路径按项目根目录解析；保存设置不会立即访问目录。",
        )
        storage_form = QFormLayout()
        storage_form.setSpacing(12)
        storage_form.addRow("采集目录", self._capture_root)
        storage_form.addRow("传输暂存目录", self._staging_root)
        storage_form.addRow("结果目录", self._result_root)
        storage_form.addRow("查看器目录", self._viewer_root)
        storage.addLayout(storage_form)

        timeouts = self._section(
            content_layout,
            "网络与任务超时",
            "超时是底层阻塞调用和网络请求的最终退出边界。",
        )
        timeout_form = QFormLayout()
        timeout_form.setSpacing(12)
        timeout_form.addRow("上传超时（秒）", self._upload_timeout)
        timeout_form.addRow("请求超时（秒）", self._request_timeout)
        timeout_form.addRow("状态轮询间隔", self._poll_interval)
        timeout_form.addRow("重建总超时（秒）", self._reconstruction_timeout)
        timeout_form.addRow("下载超时（秒）", self._download_timeout)
        timeouts.addLayout(timeout_form)

        logging_section = self._section(
            content_layout,
            "日志",
            "INFO 适合日常运行；排查问题时可临时使用 DEBUG。",
        )
        logging_form = QFormLayout()
        logging_form.setSpacing(12)
        logging_form.addRow("日志级别", self._log_level)
        logging_section.addLayout(logging_form)
        content_layout.addStretch(1)
        self._scroll.setWidget(content)
        self.layout.addWidget(self._scroll, 1)

        note = QLabel(
            "保存只更新配置，不会在 Qt 主线程中启动采集、压缩、上传或下载。"
        )
        note.setObjectName("mutedText")
        note.setWordWrap(True)
        self._save_button = QPushButton("保存设置")
        self._save_button.setObjectName("primaryButton")
        self._save_button.setAccessibleName("保存工作站设置")
        self._save_button.clicked.connect(self._emit_save)
        self.layout.addWidget(note)
        self.layout.addWidget(self._save_button)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_network_status()
        self._address_refresh_timer.start()

    def hideEvent(self, event) -> None:
        self._address_refresh_timer.stop()
        super().hideEvent(event)

    def _refresh_network_status(self) -> None:
        try:
            addresses = local_ipv4_addresses()
        except (OSError, RuntimeError) as exc:
            self._jetson_addresses.setText("地址读取失败：{}".format(exc))
            return
        self._jetson_addresses.setText(
            "\n".join("{} · {}".format(name, address) for name, address in addresses)
            if addresses
            else "未检测到可用 IPv4 地址，请检查网络连接。"
        )

    def _start_connection_check(self, port_only: bool, wired: bool = False) -> None:
        self._port_check_button.setEnabled(False)
        self._communication_check_button.setEnabled(False)
        self._service_url.setEnabled(False)
        self._wired_service_url.setEnabled(False)
        self._wired_check_button.setEnabled(False)
        self._connection_result.set_status(
            "正在验证 {}，最多等待 3 秒……".format(
                "RX 端口" if port_only else "TX ↔ RX 通信"
            ),
            "info",
        )
        endpoint = self._wired_service_url.text() if wired else self._service_url.text()
        self._connection_probe.start(endpoint, port_only=port_only,
                                     health_path=self._health_path.text().strip())

    def _on_connection_checked(self, successful: bool, message: str) -> None:
        self._port_check_button.setEnabled(True)
        self._communication_check_button.setEnabled(True)
        self._service_url.setEnabled(True)
        self._wired_service_url.setEnabled(True)
        self._wired_check_button.setEnabled(True)
        self._connection_result.set_status(message, "success" if successful else "danger")

    def _reset_connection_result(self) -> None:
        self._connection_result.set_status("地址已更改，请重新验证连接。", "info")

    def _create_fields(self, settings: AppSettings) -> None:
        self._service_url = QLineEdit(settings.wsl_service_url)
        self._service_url.setPlaceholderText("例如：http://WSL-IP:8000")
        self._wired_service_url = QLineEdit(settings.wired_service_url)
        self._wired_service_url.setAccessibleName("有线 RX 地址和端口")
        self._wired_service_url.setPlaceholderText("留空保留原传输方式；填写 RX 确认的有线地址")
        self._health_path = QLineEdit(settings.health_path)
        self._health_path.setPlaceholderText("RX 没有探测接口时留空")
        self._upload_path = QLineEdit(settings.upload_path)
        self._upload_deduplication_confirmed = QCheckBox("RX 已确认按 checksum 去重并复用 task_id")
        self._upload_deduplication_confirmed.setChecked(settings.upload_deduplication_confirmed)
        self._upload_deduplication_confirmed.setToolTip(
            "仅在两个地址指向同一 RX，且 RX 已实现持久化、并发安全的上传去重后启用。"
        )
        self._capture_root = QLineEdit(settings.capture_root)
        self._staging_root = QLineEdit(settings.transfer_staging_root)
        self._result_root = QLineEdit(settings.result_root)
        self._viewer_root = QLineEdit(settings.viewer_root)
        self._log_level = QComboBox()
        self._log_level.addItems(["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"])
        self._log_level.setCurrentText(settings.log_level)
        self._max_ply_size_bytes = settings.max_ply_size_bytes
        self._max_evaluation_size_bytes = settings.max_evaluation_size_bytes
        self._start_maximized = settings.start_maximized
        self._upload_timeout = SafeSpinBox()
        self._upload_timeout.setRange(1, 86400)
        self._upload_timeout.setValue(settings.upload_timeout_seconds)
        self._request_timeout = SafeSpinBox()
        self._request_timeout.setRange(1, 86400)
        self._request_timeout.setValue(settings.request_timeout_seconds)
        self._poll_interval = SafeDoubleSpinBox()
        self._poll_interval.setRange(0.1, 3600.0)
        self._poll_interval.setValue(settings.status_poll_interval_seconds)
        self._poll_interval.setSuffix(" 秒")
        self._reconstruction_timeout = SafeSpinBox()
        self._reconstruction_timeout.setRange(1, 604800)
        self._reconstruction_timeout.setValue(
            settings.reconstruction_timeout_seconds
        )
        self._download_timeout = SafeSpinBox()
        self._download_timeout.setRange(1, 86400)
        self._download_timeout.setValue(settings.download_timeout_seconds)

    @staticmethod
    def _section(parent_layout, title: str, description: str) -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("contentCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(10)
        title_label = QLabel(title)
        title_label.setObjectName("sectionTitle")
        description_label = QLabel(description)
        description_label.setObjectName("sectionDescription")
        description_label.setWordWrap(True)
        layout.addWidget(title_label)
        layout.addWidget(description_label)
        parent_layout.addWidget(card)
        return layout

    def _emit_save(self) -> None:
        self.save_requested.emit(self.values())

    def values(self) -> Dict[str, Any]:
        return {
            "schema_version": 1,
            "language": "zh_CN",
            "log_level": self._log_level.currentText(),
            "wsl_service_url": self._service_url.text(),
            "wired_service_url": self._wired_service_url.text(),
            "health_path": self._health_path.text(),
            "upload_path": self._upload_path.text(),
            "upload_deduplication_confirmed": self._upload_deduplication_confirmed.isChecked(),
            "capture_root": self._capture_root.text(),
            "transfer_staging_root": self._staging_root.text(),
            "result_root": self._result_root.text(),
            "viewer_root": self._viewer_root.text(),
            "upload_timeout_seconds": self._upload_timeout.value(),
            "request_timeout_seconds": self._request_timeout.value(),
            "status_poll_interval_seconds": self._poll_interval.value(),
            "reconstruction_timeout_seconds": self._reconstruction_timeout.value(),
            "download_timeout_seconds": self._download_timeout.value(),
            "max_ply_size_bytes": self._max_ply_size_bytes,
            "max_evaluation_size_bytes": self._max_evaluation_size_bytes,
            "start_maximized": self._start_maximized,
        }

    def show_save_result(self, message: str, successful: bool) -> None:
        self._status.set_status(
            message,
            "success" if successful else "danger",
        )
