"""Reusable Qt views for RX-rendered reconstruction evaluation artifacts."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Mapping, Optional

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from camera_system_app.ui.widgets.metric_card import MetricCard
from camera_system_app.ui.widgets.status_banner import StatusBanner

_EVALUATION_METRIC_KEYS = ("PSNR", "SSIM", "LPIPS")


def evaluation_validation_error(
    evaluation_dir: Optional[Path],
    metrics: Optional[Mapping[str, float]],
) -> Optional[str]:
    """Return a user-facing validation error for a local evaluation package."""

    if evaluation_dir is None or not Path(evaluation_dir).is_dir():
        return "评估图像目录不存在"
    directory = Path(evaluation_dir)
    required = [directory / "results.json", directory / "metrics_bar.png"]
    required.extend(
        directory / folder / "{:05d}.png".format(index)
        for folder in ("gt", "renders")
        for index in range(8)
    )
    missing = next((path for path in required if not path.is_file()), None)
    if missing is not None:
        return "评估图像不完整，缺少：{}".format(missing.name)

    try:
        payload = json.loads(
            (directory / "results.json").read_text(encoding="utf-8")
        )
        if not isinstance(payload, dict):
            return "results.json 格式无效"
        displayed = {
            key: float((metrics or {})[key]) for key in _EVALUATION_METRIC_KEYS
        }
        stored = {key: float(payload[key]) for key in _EVALUATION_METRIC_KEYS}
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return "评估指标不完整，无法显示评估结果"
    if not all(
        math.isfinite(value)
        for value in (*displayed.values(), *stored.values())
    ):
        return "评估指标包含无效数值，无法显示评估结果"
    if any(abs(displayed[key] - stored[key]) > 1e-6 for key in _EVALUATION_METRIC_KEYS):
        return "评估指标与 results.json 不一致"

    for path in required:
        if path.suffix.lower() == ".png" and QPixmap(str(path)).isNull():
            return "{} 不是可读取的 PNG 图像".format(path.name)
    return None


class EvaluationView(QWidget):
    """Show average metrics, the RX chart, and one GT/Render pair."""

    close_requested = Signal()

    def __init__(
        self,
        evaluation_dir: Optional[Path] = None,
        metrics: Optional[Mapping[str, float]] = None,
        task_label: str = "",
        show_heading: bool = True,
        show_close_button: bool = False,
        compact: bool = False,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("evaluationView")
        self._show_close_button = bool(show_close_button)
        self._compact = bool(compact)
        self.evaluation_dir: Optional[Path] = None
        self.metrics = {}
        self.task_label = ""
        self._view_index = 0
        self._chart_pixmap = QPixmap()
        self._gt_pixmap = QPixmap()
        self._render_pixmap = QPixmap()
        self._ready = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        if show_heading:
            title = QLabel("本次重建评估")
            title.setObjectName("sectionTitle")
            root.addWidget(title)
        self._task_label = QLabel()
        self._task_label.setObjectName("mutedText")
        self._task_label.setWordWrap(True)
        self._task_label.setVisible(False)
        root.addWidget(self._task_label)

        self.status_banner = StatusBanner("正在检查评估图像…", "info")
        self.status_banner.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self.status_banner.setVisible(False)
        root.addWidget(self.status_banner)

        self.metrics_title = QLabel("本次平均质量指标")
        self.metrics_title.setObjectName("sectionTitle")
        if not self._compact:
            root.addWidget(self.metrics_title)

        self.metrics_frame = QFrame()
        self.metrics_frame.setObjectName("evaluationMetrics")
        metrics_row = QHBoxLayout(self.metrics_frame)
        metrics_row.setContentsMargins(8, 8, 8, 8)
        metrics_row.setSpacing(10)
        self.psnr_card = MetricCard("PSNR", "—", "success")
        self.ssim_card = MetricCard("SSIM", "—", "success")
        self.lpips_card = MetricCard("LPIPS", "—", "success")
        self.psnr_card.setToolTip("PSNR · 峰值信噪比（越高越好）")
        self.ssim_card.setToolTip("SSIM · 结构相似性（越高越好）")
        self.lpips_card.setToolTip("LPIPS · 感知距离（越低越好）")
        for card in (self.psnr_card, self.ssim_card, self.lpips_card):
            card.layout().setContentsMargins(12, 8, 12, 8)
            card.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Preferred,
            )
            metrics_row.addWidget(card)
        if not self._compact:
            root.addWidget(self.metrics_frame)

        self.chart_title = QLabel("PSNR / SSIM / LPIPS 平均值柱状图")
        self.chart_title.setObjectName("sectionTitle")
        self.chart_title.setWordWrap(True)
        self.chart_scroll = QScrollArea()
        self.chart_scroll.setObjectName("evaluationChartScroll")
        self.chart_scroll.setWidgetResizable(True)
        self.chart_scroll.setMinimumHeight(210 if self._compact else 190)
        if self._compact:
            self.chart_scroll.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Expanding,
            )
        self.chart_label = QLabel()
        self.chart_label.setObjectName("evaluationChart")
        self.chart_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.chart_label.setMinimumSize(240 if self._compact else 320, 190)
        self.chart_scroll.setWidget(self.chart_label)
        if self._compact:
            self.chart_label.setMinimumSize(1012, 100)
            self.chart_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
            self.chart_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            self.chart_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.comparison_title = QLabel("GT / Render 对比")
        self.comparison_title.setObjectName("sectionTitle")

        self.selector_frame = QFrame()
        self.selector_frame.setObjectName("evaluationSelectorBar")
        selector_row = QHBoxLayout(self.selector_frame)
        selector_margin = 4 if self._compact else 8
        selector_row.setContentsMargins(10, selector_margin, 10, selector_margin)
        selector_row.addWidget(self.comparison_title)
        selector_row.addStretch(1)
        self.selector_label = QLabel("视角")
        self.selector_label.setObjectName("viewerToolbarLabel")
        self.selector_label.setToolTip("选择对比视角")
        self.selector_label.setAccessibleName("选择对比视角")
        selector_row.addWidget(self.selector_label)
        self.view_selector = QComboBox()
        self.view_selector.setObjectName("evaluationViewSelector")
        self.view_selector.setAccessibleName("GT 与 Render 对比视图")
        self.view_selector.setToolTip(
            "选择对比视角（对应 gt/00000.png 与 renders/00000.png）"
        )
        if self._compact:
            self.view_selector.setMinimumWidth(132)
            self.view_selector.setMaximumWidth(150)
            self.view_selector.setMaximumHeight(40)
        for index in range(8):
            self.view_selector.addItem(
                "{:02d} · {:05d}".format(index + 1, index), index
            )
        self.view_selector.currentIndexChanged.connect(self.set_view_index)
        selector_row.addWidget(self.view_selector)
        if not self._compact:
            selector_row.addStretch(1)

        self.comparison_frame = QFrame()
        self.comparison_frame.setObjectName("evaluationComparison")
        comparison = QHBoxLayout(self.comparison_frame)
        comparison.setSpacing(12)
        self._gt_panel, self.gt_image = self._image_panel(
            "GT", "真实图像", "evaluationGtImage"
        )
        self._render_panel, self.render_image = self._image_panel(
            "Render", "重建渲染图像", "evaluationRenderImage"
        )
        comparison.addWidget(self._gt_panel, 1)
        comparison.addWidget(self._render_panel, 1)
        if self._compact:
            self.comparison_frame.setMinimumHeight(200)
            self.comparison_frame.setSizePolicy(
                QSizePolicy.Policy.Expanding,
                QSizePolicy.Policy.Expanding,
            )
        if self._compact:
            root.addWidget(self.metrics_title)
            root.addWidget(self.metrics_frame)
            root.addSpacing(12)
            root.addWidget(self.chart_title)
            root.addWidget(self.chart_scroll)
            root.addSpacing(12)
            root.addWidget(self.selector_frame)
            root.addWidget(self.comparison_frame, 1)
        else:
            root.addWidget(self.chart_title)
            root.addWidget(self.chart_scroll, 1)
            root.addWidget(self.selector_frame)
            root.addWidget(self.comparison_frame, 1)

        if self._show_close_button:
            buttons = QHBoxLayout()
            buttons.addStretch(1)
            close_button = QPushButton("关闭")
            close_button.setObjectName("secondaryButton")
            close_button.setAccessibleName("关闭重建评估结果")
            close_button.clicked.connect(self.close_requested.emit)
            buttons.addWidget(close_button)
            root.addLayout(buttons)

        self.set_evaluation(evaluation_dir, metrics, task_label)

    @property
    def is_ready(self) -> bool:
        return self._ready

    def set_evaluation(
        self,
        evaluation_dir: Optional[Path],
        metrics: Optional[Mapping[str, float]] = None,
        task_label: str = "",
    ) -> None:
        """Replace the displayed evaluation context without recreating the page."""

        self.evaluation_dir = (
            Path(evaluation_dir).resolve() if evaluation_dir else None
        )
        self.metrics = dict(metrics or {})
        self.task_label = str(task_label or "")
        self._task_label.setText("任务：{}".format(self.task_label))
        self._task_label.setVisible(bool(self.task_label))
        self._view_index = 0
        self._ready = False
        self._chart_pixmap = QPixmap()
        self._gt_pixmap = QPixmap()
        self._render_pixmap = QPixmap()
        self.chart_label.clear()
        self.gt_image.clear()
        self.render_image.clear()
        self.chart_label.setProperty("sourcePath", "")
        self.gt_image.setProperty("sourcePath", "")
        self.render_image.setProperty("sourcePath", "")
        self.psnr_card.set_value("—")
        self.ssim_card.set_value("—")
        self.lpips_card.set_value("—")
        blocker = QSignalBlocker(self.view_selector)
        self.view_selector.setCurrentIndex(0)
        del blocker
        self.view_selector.setEnabled(False)
        self._set_media_visible(False)
        self.status_banner.setVisible(False)
        if self.evaluation_dir is None:
            self._set_unavailable("等待可用的评估结果。")
            return
        self._load_evaluation()

    def _image_panel(self, title: str, description: str, object_name: str):
        panel = QFrame()
        panel.setObjectName("evaluationImagePanel")
        panel.setProperty("role", "gt" if title == "GT" else "render")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        description_label = QLabel(description)
        description_label.setObjectName("evaluationImageDescription")
        description_label.setProperty("displayTitle", description)
        layout.addWidget(description_label)
        image = QLabel()
        image.setObjectName(object_name)
        image.setProperty("role", "gt" if title == "GT" else "render")
        image.setProperty("displayTitle", "{} · {}".format(title, description))
        image.setAccessibleName("{}：{}".format(title, description))
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image.setWordWrap(True)
        image.setMinimumSize(96 if self._compact else 260, 96 if self._compact else 150)
        image.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Ignored,
        )
        layout.addWidget(image, 1)
        return panel, image

    def _load_evaluation(self) -> None:
        validation_error = evaluation_validation_error(
            self.evaluation_dir,
            self.metrics,
        )
        if validation_error is not None:
            self._set_unavailable(validation_error)
            return
        try:
            values = {
                key: float(self.metrics[key]) for key in _EVALUATION_METRIC_KEYS
            }
        except (KeyError, TypeError, ValueError):
            self._set_unavailable("评估指标不完整，无法显示评估结果。")
            return
        if not all(math.isfinite(value) for value in values.values()):
            self._set_unavailable("评估指标包含无效数值，无法显示评估结果。")
            return

        self.psnr_card.set_value("{:.3f} dB".format(values["PSNR"]))
        self.ssim_card.set_value("{:.4f}".format(values["SSIM"]))
        self.lpips_card.set_value("{:.4f}".format(values["LPIPS"]))
        self._chart_pixmap = self._read_pixmap(self.evaluation_dir / "metrics_bar.png")
        self._ready = True
        self.status_banner.setVisible(False)
        self._set_media_visible(True)
        self.view_selector.setEnabled(True)
        self._set_pixmap_source(
            self.chart_label, self.evaluation_dir / "metrics_bar.png"
        )
        self.set_view_index(0)

    def _set_unavailable(self, message: str) -> None:
        self._ready = False
        self.view_selector.setEnabled(False)
        self._set_media_visible(True)
        self.chart_label.setPixmap(QPixmap())
        self.chart_label.setText("等待评估图表\n完成重建并接收 RX 评估结果后显示")
        self.gt_image.setPixmap(QPixmap())
        self.gt_image.setText("暂无 GT 图像")
        self.render_image.setPixmap(QPixmap())
        self.render_image.setText("暂无 Render 图像")
        self.status_banner.set_status(message, "warning")
        self.status_banner.setVisible(True)

    def _set_media_visible(self, visible: bool) -> None:
        visible = bool(visible)
        self.metrics_title.setVisible(visible)
        self.metrics_frame.setVisible(visible)
        self.chart_title.setVisible(visible)
        self.comparison_title.setVisible(visible)
        self.chart_scroll.setVisible(visible)
        self.selector_frame.setVisible(visible)
        self.comparison_frame.setVisible(visible)

    @staticmethod
    def _read_pixmap(path: Path) -> QPixmap:
        return QPixmap(str(path))

    @staticmethod
    def _set_pixmap_source(label: QLabel, path: Path) -> None:
        label.setProperty("sourcePath", str(path.resolve()))
        title = label.property("displayTitle") or label.accessibleName()
        label.setAccessibleName("{}：{}".format(title, path.name))

    def set_view_index(self, index: int) -> None:
        if not self._ready:
            return
        index = max(0, min(7, int(index)))
        if self.view_selector.currentIndex() != index:
            blocker = QSignalBlocker(self.view_selector)
            self.view_selector.setCurrentIndex(index)
            del blocker
        self._view_index = index
        gt_path = self.evaluation_dir / "gt" / "{:05d}.png".format(index)
        render_path = self.evaluation_dir / "renders" / "{:05d}.png".format(index)
        self._gt_pixmap = self._read_pixmap(gt_path)
        self._render_pixmap = self._read_pixmap(render_path)
        self._set_pixmap_source(self.gt_image, gt_path)
        self._set_pixmap_source(self.render_image, render_path)
        self._refresh_pixmaps()

    def _refresh_pixmaps(self) -> None:
        if self._compact:
            self.comparison_frame.setMinimumHeight(max(480, min(760, int(self.width() * 0.55))))
            chart_ratio = (
                self._chart_pixmap.height() / self._chart_pixmap.width()
                if not self._chart_pixmap.isNull() else 0.36
            )
            self.chart_scroll.setFixedHeight(
                max(240, int(max(1000, self.chart_scroll.width() - 14) * chart_ratio) + 34)
            )
        if not self._ready:
            return
        self.chart_label.setPixmap(
            self._chart_pixmap.scaled(
                max(1000 if self._compact else 1, self.chart_scroll.viewport().width() - 12),
                max(1, self.chart_scroll.viewport().height() - 12),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        )
        for label, pixmap in (
            (self.gt_image, self._gt_pixmap),
            (self.render_image, self._render_pixmap),
        ):
            label.setPixmap(
                pixmap.scaled(
                    max(1, label.width() - 12),
                    max(1, label.height() - 12),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._refresh_pixmaps()
        QTimer.singleShot(0, self._refresh_pixmaps)


class EvaluationDialog(QDialog):
    """Modal wrapper kept for compatibility with standalone callers."""

    def __init__(
        self,
        evaluation_dir: Path,
        metrics: Mapping[str, float],
        task_label: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("evaluationDialog")
        self.setWindowTitle("重建评估结果")
        self.setModal(True)
        self.setMinimumSize(720, 620)
        self.resize(900, 760)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(0)
        self._view = EvaluationView(
            evaluation_dir,
            metrics,
            task_label,
            show_heading=True,
            show_close_button=True,
            parent=self,
        )
        self._view.close_requested.connect(self.accept)
        root.addWidget(self._view)

        for name in (
            "status_banner",
            "psnr_card",
            "ssim_card",
            "lpips_card",
            "chart_scroll",
            "chart_label",
            "view_selector",
            "gt_image",
            "render_image",
        ):
            setattr(self, name, getattr(self._view, name))

    @property
    def evaluation_dir(self) -> Optional[Path]:
        return self._view.evaluation_dir

    @property
    def metrics(self):
        return dict(self._view.metrics)

    @property
    def task_label(self) -> str:
        return self._view.task_label

    @property
    def is_ready(self) -> bool:
        return self._view.is_ready

    def set_view_index(self, index: int) -> None:
        self._view.set_view_index(index)


__all__ = ["EvaluationDialog", "EvaluationView", "evaluation_validation_error"]
