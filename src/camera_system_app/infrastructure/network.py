"""Local interface discovery and explicit, asynchronous RX connection checks."""

from ipaddress import IPv4Address
import json
import time
from typing import List, Tuple

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkInterface,
    QNetworkProxy,
    QNetworkReply,
    QNetworkRequest,
    QTcpSocket,
)


def local_ipv4_addresses() -> List[Tuple[str, str]]:
    """Return interface names and usable IPv4 addresses of active links."""

    addresses = set()
    flags = QNetworkInterface.InterfaceFlag
    for interface in QNetworkInterface.allInterfaces():
        state = interface.flags()
        if (
            not state & flags.IsUp
            or not state & flags.IsRunning
            or state & flags.IsLoopBack
        ):
            continue
        for entry in interface.addressEntries():
            try:
                address = IPv4Address(entry.ip().toString())
            except ValueError:
                continue
            if (
                address.is_loopback
                or address.is_link_local
                or address.is_unspecified
                or address.is_multicast
            ):
                continue
            addresses.add((interface.name(), str(address)))
    return sorted(addresses)


class ConnectionProbe(QObject):
    """Check TCP or RX health without blocking the Qt event loop."""

    finished = Signal(bool, str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._manager = QNetworkAccessManager(self)
        self._manager.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(3000)
        self._timer.timeout.connect(self._on_timeout)
        self._active = False
        self._socket = None
        self._reply = None

    def start(self, endpoint: str, port_only: bool = False, health_path: str = "/health") -> None:
        if self._active:
            return
        self._active = True
        self._endpoint = endpoint.strip()
        self._started = time.monotonic()
        url = QUrl(self._endpoint)
        port = url.port(443 if url.scheme() == "https" else 80)
        if (
            not url.isValid()
            or url.scheme() not in {"http", "https"}
            or not url.host()
            or port < 1
            or url.hasQuery()
            or url.hasFragment()
        ):
            self._finish(False, "服务地址无效，请填写如 http://192.168.31.50:8000 的地址。")
            return

        if not port_only and not health_path:
            self._finish(False, "RX 未配置探测接口，请通过实际上传验证服务。")
            return
        self._timer.start()
        if port_only:
            self._socket = QTcpSocket(self)
            self._socket.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
            self._socket.connected.connect(self._on_port_connected)
            error_signal = getattr(self._socket, "errorOccurred", None)
            if error_signal is None:
                error_signal = self._socket.error
            error_signal.connect(self._on_port_error)
            self._socket.connectToHost(url.host(), port)
        else:
            self._health_path = health_path
            url.setPath(url.path().rstrip("/") + health_path)
            request = QNetworkRequest(url)
            request.setRawHeader(b"Accept", b"application/json")
            self._reply = self._manager.get(request)
            self._reply.finished.connect(self._on_health_finished)

    def _on_port_connected(self) -> None:
        connection = self._socket
        if connection is not None:
            self._finish(
                True,
                "TCP 已连通：TX {}:{} → RX {}:{}".format(
                    connection.localAddress().toString(),
                    connection.localPort(),
                    connection.peerAddress().toString(),
                    connection.peerPort(),
                ),
            )

    def _on_port_error(self, _error) -> None:
        if self._socket is not None:
            self._finish(False, "RX 端口连接失败：" + self._socket.errorString())

    def _on_health_finished(self) -> None:
        reply = self._reply
        if reply is None:
            return
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if status != 200:
            self._finish(
                False,
                "RX 健康检查失败：HTTP {}".format(status)
                if status is not None
                else "TX ↔ RX 通信失败：" + reply.errorString(),
            )
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._finish(False, "TX ↔ RX 通信失败：" + reply.errorString())
            return
        try:
            payload = json.loads(bytes(reply.readAll()))
        except ValueError:
            self._finish(False, "HTTP 200，但 RX 探测应答不是有效 JSON。")
            return
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            self._finish(False, "HTTP 200，但 RX 未报告 status=ok。")
            return
        self._finish(True, "TX ↔ RX 通信正常：GET {} → HTTP 200，status=ok".format(self._health_path))

    def _on_timeout(self) -> None:
        self._finish(False, "连接验证超时，请检查 RX 是否运行以及地址、端口和防火墙设置。")

    def _finish(self, successful: bool, message: str) -> None:
        if not self._active:
            return
        self._active = False
        self._timer.stop()
        connection, self._socket = self._socket, None
        reply, self._reply = self._reply, None
        for resource in (connection, reply):
            if resource is not None:
                resource.abort()
                resource.deleteLater()
        elapsed = int((time.monotonic() - self._started) * 1000)
        self.finished.emit(
            successful,
            "{}\n目标：{} · 耗时 {} ms".format(message, self._endpoint, elapsed),
        )
