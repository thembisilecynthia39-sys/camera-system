"""Focused behavior tests for the reconstruction evaluation viewer."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QToolButton, QSizePolicy, QWidget

from camera_system_app.ui.pages import EvaluationPage, ResultViewerPage
from camera_system_app.ui.theme import application_stylesheet
from camera_system_app.ui.widgets import EvaluationDialog


def _write_png(path: Path, color: str) -> None:
    image = QImage(8, 6, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path), "PNG")


def _evaluation_dir(root: Path) -> Path:
    directory = root / "evaluation"
    (directory / "gt").mkdir(parents=True)
    (directory / "renders").mkdir()
    for index in range(8):
        _write_png(directory / "gt" / "{:05d}.png".format(index), "#224466")
        _write_png(directory / "renders" / "{:05d}.png".format(index), "#bb8844")
    _write_png(directory / "metrics_bar.png", "#556677")
    (directory / "results.json").write_text(
        '{"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118}',
        encoding="utf-8",
    )
    return directory


def test_evaluation_dialog_shows_metrics_and_switches_view_pair(qapp, tmp_path):
    directory = _evaluation_dir(tmp_path)
    dialog = EvaluationDialog(
        directory,
        {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
        "capture-001",
    )

    assert dialog.view_selector.count() == 8
    assert "24.125" in dialog.psnr_card.value_text()
    assert "0.9123" in dialog.ssim_card.value_text()
    assert "0.1180" in dialog.lpips_card.value_text()
    assert dialog.chart_label.property("sourcePath").endswith("metrics_bar.png")

    dialog.set_view_index(3)
    assert dialog.view_selector.currentIndex() == 3
    assert dialog.gt_image.property("sourcePath").endswith("gt/00003.png")
    assert dialog.render_image.property("sourcePath").endswith("renders/00003.png")

    dialog.show()
    qapp.processEvents()
    QTest.keyClick(dialog, Qt.Key_Escape)
    assert not dialog.isVisible()


def test_evaluation_dialog_reports_missing_artifact_without_crashing(qapp, tmp_path):
    directory = tmp_path / "missing-evaluation"
    directory.mkdir()
    dialog = EvaluationDialog(directory, {}, "capture-002")

    assert not dialog.is_ready
    assert not dialog.status_banner.isHidden()
    assert not dialog.view_selector.isEnabled()


def test_evaluation_view_keeps_labeled_regions_visible_until_context_is_ready(qapp):
    page = EvaluationPage()
    page.show()
    qapp.processEvents()

    view = page._evaluation_view
    assert view.status_banner.isVisible()
    assert (
        view.status_banner.sizePolicy().verticalPolicy()
        == QSizePolicy.Policy.Fixed
    )
    assert view.status_banner.height() <= view.status_banner.sizeHint().height() + 4
    assert view.metrics_title.isVisible()
    assert view.metrics_frame.isVisible()
    assert view.psnr_card.isVisible()
    assert view.ssim_card.isVisible()
    assert view.lpips_card.isVisible()
    assert view.chart_title.isVisible()
    assert view.chart_scroll.isVisible()
    assert view.selector_frame.isVisible()
    assert view.comparison_frame.isVisible()
    assert view._gt_panel.isVisible()
    assert view._render_panel.isVisible()
    assert "等待评估图表" in view.chart_label.text()
    assert "暂无 GT 图像" in view.gt_image.text()
    assert "暂无 Render 图像" in view.render_image.text()
    page.close()


def test_result_page_keeps_evaluation_entirely_in_menu_four(qapp, tmp_path):
    page = ResultViewerPage(str(tmp_path / "results"), str(tmp_path / "viewer"))
    page.show()
    qapp.processEvents()

    assert page.findChild(QWidget, "evaluationSummaryPanel") is None
    assert page.findChild(QWidget, "evaluationSummaryButton") is None
    assert all(
        button.text() != "评估"
        for button in page._toolbar.findChildren(QToolButton)
    )
    assert not hasattr(page, "set_evaluation")


def test_standalone_evaluation_page_displays_complete_result(qapp, tmp_path):
    directory = _evaluation_dir(tmp_path)
    page = EvaluationPage()
    page.show()
    qapp.processEvents()

    page.set_evaluation(
        directory,
        {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
        "capture-006",
    )
    qapp.processEvents()

    assert page._evaluation_view.is_ready
    assert "24.125" in page._evaluation_view.psnr_card.value_text()
    assert page._evaluation_view.chart_label.property("sourcePath").endswith(
        "metrics_bar.png"
    )
    page._evaluation_view.set_view_index(7)
    assert page._evaluation_view.gt_image.property("sourcePath").endswith(
        "gt/00007.png"
    )
    assert page._evaluation_view.render_image.property("sourcePath").endswith(
        "renders/00007.png"
    )
    page.close()


def test_evaluation_view_labels_metrics_and_image_comparison_regions(
    qapp, tmp_path
):
    directory = _evaluation_dir(tmp_path)
    page = EvaluationPage()
    page.set_evaluation(
        directory,
        {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
        "capture-labels",
    )
    page.show()
    qapp.processEvents()

    view = page._evaluation_view
    assert view.metrics_title.text() == "本次平均质量指标"
    assert view.chart_title.text() == "PSNR / SSIM / LPIPS 平均值柱状图"
    assert view.comparison_title.text() == "GT / Render 对比"
    assert view.selector_label.text() == "视角"
    assert view.selector_label.toolTip() == "选择对比视角"
    assert (
        view.psnr_card.findChild(QLabel, "metricLabel").text()
        == "PSNR"
    )
    assert "峰值信噪比" in view.psnr_card.toolTip()
    assert (
        view._gt_panel.findChild(QLabel, "evaluationImageDescription").text()
        == "真实图像"
    )
    assert (
        view._render_panel.findChild(QLabel, "evaluationImageDescription").text()
        == "重建渲染图像"
    )
    page.close()


def test_evaluation_compact_layout_balances_chart_and_comparison_regions(
    qapp, tmp_path
):
    directory = _evaluation_dir(tmp_path)
    page = EvaluationPage()
    page.resize(776, 680)
    page.set_evaluation(
        directory,
        {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
        "capture-layout",
    )
    page.show()
    qapp.processEvents()

    view = page._evaluation_view
    ratio = view.chart_scroll.width() / view.comparison_frame.width()
    assert 0.85 <= ratio <= 1.15
    assert view.comparison_frame.y() > view.chart_scroll.y()
    assert view.view_selector.itemText(0) == "01 · 00000"
    assert view.view_selector.itemText(7) == "08 · 00007"
    assert view._gt_panel.property("role") == "gt"
    assert view._render_panel.property("role") == "render"
    assert view._gt_panel.property("role") != view._render_panel.property("role")
    page.close()


def test_evaluation_compact_layout_uses_large_viewport_without_blank_gaps(
    qapp, tmp_path
):
    directory = _evaluation_dir(tmp_path)
    page = EvaluationPage()
    page.resize(1600, 900)
    page.set_evaluation(
        directory,
        {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
        "capture-large-layout",
    )
    page.show()
    qapp.processEvents()

    view = page._evaluation_view
    assert view.chart_scroll.width() >= view.width() * 0.95
    assert view.chart_label.pixmap().width() >= 1000
    assert view.comparison_frame.y() > view.chart_scroll.geometry().bottom()
    assert view.comparison_frame.height() > 250
    assert view.chart_scroll.geometry().top() - view.chart_title.geometry().bottom() <= 16
    assert (
        view.comparison_frame.geometry().top()
        - view.selector_frame.geometry().bottom()
        <= 16
    )
    page.close()


def test_evaluation_view_rejects_corrupt_gt_or_render_image(qapp, tmp_path):
    directory = _evaluation_dir(tmp_path)
    (directory / "gt" / "00003.png").write_bytes(b"not a png")
    page = EvaluationPage()
    page.set_evaluation(
        directory,
        {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
        "capture-008",
    )

    view = page._evaluation_view
    assert not view.is_ready
    assert not view.view_selector.isEnabled()
    assert "00003.png" in view.status_banner._text.text()
    page.close()


def test_evaluation_page_uses_menu_four_workflow_label(qapp):
    page = EvaluationPage()

    assert page._page_header.eyebrow_text() == "工作流 04 · 质量评估"
    page.close()


def test_standalone_evaluation_page_keeps_chart_and_comparison_balanced(
    qapp, tmp_path
):
    directory = _evaluation_dir(tmp_path)
    page = EvaluationPage()
    page.resize(776, 680)
    page.set_evaluation(
        directory,
        {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
        "capture-007",
    )
    page.show()
    qapp.processEvents()

    assert page._evaluation_view.chart_scroll.minimumHeight() >= 200
    assert page._evaluation_view.comparison_frame.minimumHeight() >= 190
    assert page._evaluation_view.width() <= page._scroll.viewport().width()
    assert (
        page._evaluation_view.chart_scroll.geometry().top()
        - page._evaluation_view.chart_title.geometry().bottom()
        <= 16
    )
    assert (
        page._evaluation_view.comparison_frame.geometry().top()
        - page._evaluation_view.selector_frame.geometry().bottom()
        <= 16
    )
    page.close()


def test_evaluation_labels_keep_horizontal_fit_when_content_scrolls(
    qapp, tmp_path
):
    previous_stylesheet = qapp.styleSheet()
    try:
        qapp.setStyle("Fusion")
        qapp.setStyleSheet(application_stylesheet())
        directory = _evaluation_dir(tmp_path)
        page = EvaluationPage()
        page.resize(776, 654)
        page.set_evaluation(
            directory,
            {"SSIM": 0.9123, "PSNR": 24.125, "LPIPS": 0.118},
            "capture-styled-labels",
        )
        page.show()
        qapp.processEvents()

        assert page._evaluation_view.width() <= page._scroll.viewport().width()
        assert not page._scroll.horizontalScrollBar().isVisible()
    finally:
        page.close()
        qapp.setStyleSheet(previous_stylesheet)
