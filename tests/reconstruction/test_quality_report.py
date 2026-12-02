"""Quality measurements must expose foreground errors hidden by background."""

import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image
import pytest


ANALYZER = Path(__file__).resolve().parents[2] / "scripts/reconstruction/quality_report.py"


def load_analyzer():
    assert ANALYZER.is_file(), "The reconstruction quality analyzer is not implemented"
    spec = importlib.util.spec_from_file_location("quality_report", ANALYZER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def save_pair(root, name, gt, render):
    for directory, pixels in (("gt", gt), ("renders", render)):
        parent = root / directory
        parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(pixels).save(parent / name)


def test_foreground_error_is_invariant_to_black_padding():
    analyzer = load_analyzer()
    gt = np.full((2, 2, 3), 200, dtype=np.uint8)
    render = np.full_like(gt, 190)
    tight = analyzer.analyze_pair(gt, render)
    padded = analyzer.analyze_pair(
        np.pad(gt, ((10, 10), (10, 10), (0, 0))),
        np.pad(render, ((10, 10), (10, 10), (0, 0))),
    )

    assert tight["foreground"]["mse"] == padded["foreground"]["mse"] == 100
    assert padded["foreground"]["psnr_db"] == pytest.approx(20 * math.log10(255 / 10))
    assert padded["full_image"]["psnr_db"] > padded["foreground"]["psnr_db"] + 20
    assert padded["foreground"]["pixel_count"] == 4
    assert padded["mask_source"] == "gt_nonblack_proxy"


def test_explicit_reference_mask_includes_dark_foreground_and_excludes_floaters():
    analyzer = load_analyzer()
    gt = np.zeros((4, 4, 3), dtype=np.uint8)
    render = gt.copy()
    render[0, 0] = 30
    render[3, 3] = 255
    mask = np.zeros((4, 4), dtype=bool)
    mask[0, 0] = True

    result = analyzer.analyze_pair(gt, render, mask=mask)

    assert result["mask_source"] == "provided"
    assert result["foreground"]["mse"] == 900
    assert result["foreground"]["mae"] == 30
    assert result["full_image"]["mse"] == pytest.approx((900 + 255**2) / 16)
    assert result["foreground"]["pixel_count"] == 1


def test_pooled_metrics_weight_foreground_pixels_and_preserve_per_view_errors(tmp_path):
    analyzer = load_analyzer()
    gt = np.zeros((4, 4, 3), dtype=np.uint8)
    gt[0, 0] = 100
    render = gt.copy()
    render[0, 0] = 90
    save_pair(tmp_path / "evaluation", "00000.png", gt, render)
    gt2 = np.full_like(gt, 100)
    save_pair(tmp_path / "evaluation", "00001.png", gt2, gt2 - 20)

    report = analyzer.build_report(tmp_path / "evaluation", tmp_path / "report")

    expected_mse = (100 + 16 * 400) / 17
    assert report["pooled"]["foreground"]["mse"] == pytest.approx(expected_mse)
    assert report["pooled"]["foreground"]["pixel_count"] == 17
    assert len(report["views"]) == 2
    assert report["views"][0]["foreground"]["mse"] == 100
    assert report["views"][1]["foreground"]["mse"] == 400


@pytest.mark.parametrize("problem", ["missing_render", "different_size", "empty_foreground"])
def test_invalid_pairs_do_not_produce_a_successful_report(tmp_path, problem):
    analyzer = load_analyzer()
    gt = np.full((4, 4, 3), 100, dtype=np.uint8)
    render = gt.copy()
    if problem == "different_size":
        render = render[:2]
    elif problem == "empty_foreground":
        gt[:] = 0
        render[:] = 0
    save_pair(tmp_path / "evaluation", "00000.png", gt, render)
    if problem == "missing_render":
        (tmp_path / "evaluation/renders/00000.png").unlink()

    with pytest.raises(ValueError):
        analyzer.build_report(tmp_path / "evaluation", tmp_path / "report")
    assert not (tmp_path / "report/quality.json").exists()


def test_cli_writes_crops_and_standard_json_without_changing_rx_artifacts(tmp_path):
    load_analyzer()
    evaluation = tmp_path / "evaluation"
    gt = np.full((8, 6, 3), 120, dtype=np.uint8)
    save_pair(evaluation, "00000.png", gt, gt)
    (evaluation / "results.json").write_text('{"PSNR": 40.44}\n')
    before = {
        p.relative_to(evaluation): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in evaluation.rglob("*") if p.is_file()
    }

    result = subprocess.run(
        [sys.executable, str(ANALYZER), str(evaluation), "--output", str(tmp_path / "report")],
        capture_output=True, text=True,
    )

    assert result.returncode == 0, result.stderr
    payload = (tmp_path / "report/quality.json").read_text()
    assert "Infinity" not in payload and "NaN" not in payload
    report = json.loads(payload)
    assert report["pooled"]["foreground"]["mse"] == 0
    assert report["pooled"]["foreground"]["psnr_db"] is None
    assert report["views"][0]["size"] == [6, 8]
    assert "proxy" in (tmp_path / "report/report.md").read_text()
    with Image.open(tmp_path / "report/comparison.png") as comparison:
        assert comparison.width > 0 and comparison.height > 0
    after = {
        p.relative_to(evaluation): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in evaluation.rglob("*") if p.is_file()
    }
    assert before == after
