"""Standalone evaluation results page for the fourth shell menu."""

from pathlib import Path
from typing import Mapping, Optional

from camera_system_app.ui.pages.base import BasePage
from camera_system_app.ui.widgets.evaluation_dialog import EvaluationView


class EvaluationPage(BasePage):
    """Display the complete evaluation artifact outside the 3D viewer."""

    def __init__(self, parent=None) -> None:
        super().__init__(
            "评估结果",
            "查看本次重建的平均指标、RX 生成的柱状图以及 GT / Render 对比。",
            parent,
            eyebrow="工作流 04 · 质量评估",
            scrollable=True,
        )
        self.setObjectName("evaluationPageSurface")
        self._evaluation_view = EvaluationView(
            show_heading=False,
            show_close_button=False,
            compact=True,
            parent=self,
        )
        self.layout.addWidget(self._evaluation_view, 1)

    @property
    def evaluation_path(self) -> Optional[Path]:
        return self._evaluation_view.evaluation_dir

    @property
    def evaluation_metrics(self):
        return dict(self._evaluation_view.metrics)

    def set_evaluation(
        self,
        evaluation_path: Optional[Path],
        metrics: Optional[Mapping[str, float]] = None,
        task_label: str = "",
    ) -> None:
        self._evaluation_view.set_evaluation(
            evaluation_path,
            metrics,
            task_label,
        )


__all__ = ["EvaluationPage"]
