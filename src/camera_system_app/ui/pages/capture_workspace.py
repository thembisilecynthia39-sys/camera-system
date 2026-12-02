"""Host page for the existing multiwebcam GridView and FocusView."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QLabel, QStackedWidget, QVBoxLayout, QWidget

from camera_system_app.ui.design_tokens import SEMANTIC_DARK


class CaptureWorkspacePage(QWidget):
    """Presentation-only container for views supplied by CaptureAdapter."""

    open_diagnostics_requested = Signal()

    def __init__(self, capture_root: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("capturePageSurface")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._capture_root = capture_root
        layout = QVBoxLayout(self)
        # The embedded capture console is one connected operational surface.
        # Outer gutters belong on light document pages, not around a video wall.
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._host = QStackedWidget()
        self._host.setObjectName("captureHost")
        self._empty_state = QLabel(
            "<h2>◎ 等待摄像头画面</h2>"
            "<p>采集服务正在发现设备。若长时间没有画面，请检查 USB 连接。</p>"
            '<p><a href="diagnostics" style="color: {};">'
            "打开环境诊断</a></p>".format(SEMANTIC_DARK["interactive"])
        )
        self._empty_state.setObjectName("captureEmptyState")
        self._empty_state.setAlignment(Qt.AlignCenter)
        self._empty_state.setWordWrap(True)
        self._empty_state.setTextInteractionFlags(
            Qt.LinksAccessibleByKeyboard | Qt.LinksAccessibleByMouse
        )
        self._empty_state.setFocusPolicy(Qt.StrongFocus)
        self._empty_state.setOpenExternalLinks(False)
        self._empty_state.setAccessibleName(
            "等待摄像头画面。打开环境诊断"
        )
        palette = self._empty_state.palette()
        palette.setColor(
            QPalette.Link,
            QColor(SEMANTIC_DARK["interactive"]),
        )
        self._empty_state.setPalette(palette)
        self._empty_state.linkActivated.connect(
            lambda _link: self.open_diagnostics_requested.emit()
        )
        self._placeholder = self._empty_state
        self._host.addWidget(self._placeholder)
        layout.addWidget(self._host, 1)

    def set_capture_widget(self, widget) -> None:
        current = self._host.currentWidget()
        if current is not None and current is not self._placeholder:
            self._host.removeWidget(current)
        if widget is None:
            self._host.setCurrentWidget(self._placeholder)
            return
        if self._host.indexOf(widget) < 0:
            self._host.addWidget(widget)
        self._host.setCurrentWidget(widget)
