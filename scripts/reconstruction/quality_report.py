#!/usr/bin/env python3
"""Inspect exported GT/render pairs without replacing RX evaluation artifacts."""

import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _metrics(difference):
    mse = float(np.mean(difference ** 2))
    return {
        "pixel_count": int(difference.size // 3),
        "mse": mse,
        "mae": float(np.mean(np.abs(difference))),
        "psnr_db": None if mse == 0 else 10 * math.log10(255 ** 2 / mse),
    }


def analyze_pair(gt, render, mask=None, threshold=8):
    """Measure RGB uint8 images; a supplied mask includes all nonzero pixels.

    Without a mask, GT pixels with any channel > threshold form an explicitly
    approximate foreground mask. Black object regions need a supplied mask.
    PSNR is None for an exact match (MSE=0), so reports remain standard JSON.
    """
    if gt.shape != render.shape or gt.ndim != 3 or gt.shape[2] != 3:
        raise ValueError("GT and render must have the same height, width and three RGB channels")
    if gt.dtype != np.uint8 or render.dtype != np.uint8:
        raise ValueError("GT and render must be uint8 images")
    if not 0 <= threshold <= 254:
        raise ValueError("Foreground threshold must be between 0 and 254")
    source = "gt_nonblack_proxy" if mask is None else "provided"
    foreground = np.any(gt > threshold, axis=2) if mask is None else np.asarray(mask) != 0
    if foreground.shape != gt.shape[:2] or not np.any(foreground):
        raise ValueError("Reference foreground mask must match the image and contain foreground pixels")
    difference = gt.astype(np.float64) - render.astype(np.float64)
    y, x = np.nonzero(foreground)
    return {
        "size": [int(gt.shape[1]), int(gt.shape[0])],
        "mask_source": source,
        "foreground_fraction": float(foreground.mean()),
        "foreground_bbox": [int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1],
        "full_image": _metrics(difference),
        "foreground": _metrics(difference[foreground]),
    }


def _pool(views, region):
    count = sum(view[region]["pixel_count"] for view in views)
    mse = sum(view[region]["mse"] * view[region]["pixel_count"] for view in views) / count
    mae = sum(view[region]["mae"] * view[region]["pixel_count"] for view in views) / count
    return {
        "pixel_count": count,
        "mse": mse,
        "mae": mae,
        "psnr_db": None if mse == 0 else 10 * math.log10(255 ** 2 / mse),
    }


def _read_rgb(path):
    with Image.open(path) as image:
        return np.array(image.convert("RGB"))


def _comparison_row(gt, render, view):
    row = Image.new("RGB", (1260, 340), (24, 26, 30))
    draw = ImageDraw.Draw(row)
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    font = ImageFont.truetype(str(font_path), 15) if font_path.is_file() else ImageFont.load_default()
    x0, y0, x1, y1 = view["foreground_bbox"]
    box = (max(0, x0 - 8), max(0, y0 - 8), min(gt.shape[1], x1 + 8), min(gt.shape[0], y1 + 8))
    error = np.clip(np.abs(gt.astype(np.int16) - render.astype(np.int16)) * 8, 0, 255).astype(np.uint8)
    for index, (label, pixels) in enumerate((("GT", gt), ("Render", render), ("Absolute RGB error x8", error))):
        draw.text((index * 420 + 10, 8), label, font=font, fill="white")
        crop = Image.fromarray(pixels).crop(box)
        scale = min(400 / crop.width, 270 / crop.height)
        resample = Image.Resampling.NEAREST if scale >= 1 else Image.Resampling.LANCZOS
        crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))), resample)
        row.paste(crop, (index * 420 + (420 - crop.width) // 2, 32 + (270 - crop.height) // 2))
    psnr = _score(view["foreground"]["psnr_db"])
    draw.text((10, 315), "{} | foreground PSNR {} dB | MAE {:.3f} | GT area {:.1%}".format(
        view["name"], psnr, view["foreground"]["mae"], view["foreground_fraction"],
    ), font=font, fill="white")
    return row


def _score(value):
    return "inf (exact match)" if value is None else "{:.3f}".format(value)


def _markdown(report):
    lines = [
        "# Reconstruction quality comparison",
        "",
        "Source: `{}`".format(report["evaluation_dir"]),
        "",
        "These measurements describe the supplied image pairs. They do not establish held-out-view quality.",
        "RX results.json and all input images are preserved. PSNR/MAE use 0–255 RGB values; no SSIM or LPIPS is recomputed.",
        "Pooled scores weight pixel errors across all views; they are not the arithmetic mean PSNR reported by RX.",
        "A null PSNR in quality.json means an exact match (MSE=0).",
        "",
    ]
    if report["mask_source"] == "gt_nonblack_proxy":
        lines += [
            "Mask: **GT non-black proxy**, any GT channel > {}. This is an estimate, not the original segmentation mask; dark object pixels can be excluded. Supply --masks for exact reference masks.".format(report["threshold"]),
            "",
        ]
    else:
        lines += ["Mask: supplied reference segmentation masks (nonzero pixels).", ""]
    lines += [
        "Full-image errors retain background artifacts excluded by foreground-only scores.",
        "Compare training candidates using the same reference views, mask and evaluation resolution.",
        "",
        "| View | Size | Foreground area | Full PSNR dB | Foreground PSNR dB | Foreground MAE |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for view in report["views"]:
        lines.append("| {} | {}×{} | {:.1%} | {} | {} | {:.3f} |".format(
            view["name"], *view["size"], view["foreground_fraction"],
            _score(view["full_image"]["psnr_db"]), _score(view["foreground"]["psnr_db"]),
            view["foreground"]["mae"],
        ))
    lines += [
        "",
        "Pooled foreground PSNR: **{} dB**; MAE: **{:.3f}**.".format(
            _score(report["pooled"]["foreground"]["psnr_db"]), report["pooled"]["foreground"]["mae"],
        ),
        "",
        "Weakest foreground views first: {}.".format(", ".join(report["weakest_views_first"])),
        "",
        "![GT / render / amplified RGB difference](comparison.png)",
        "",
        "Crops are resized for display. Metrics use native-size images. RGB difference is amplified 8× for inspection.",
        "",
    ]
    return "\n".join(lines)


def build_report(evaluation_dir, output_dir, masks_dir=None, threshold=8):
    evaluation_dir, output_dir = Path(evaluation_dir), Path(output_dir)
    gt_files = {path.name: path for path in (evaluation_dir / "gt").glob("*.png")}
    render_files = {path.name: path for path in (evaluation_dir / "renders").glob("*.png")}
    if not gt_files or gt_files.keys() != render_files.keys():
        raise ValueError("GT and render PNG filenames must match exactly and contain at least one pair")
    views, rows = [], []
    for name, path in sorted(gt_files.items()):
        gt, render = _read_rgb(path), _read_rgb(render_files[name])
        mask = None
        if masks_dir is not None:
            mask_path = Path(masks_dir) / name
            if not mask_path.is_file():
                raise ValueError("Missing reference mask: {}".format(mask_path))
            with Image.open(mask_path) as reference:
                mask = np.array(reference.convert("L")) != 0
        view = analyze_pair(gt, render, mask=mask, threshold=threshold)
        view["name"] = name
        views.append(view)
        rows.append(_comparison_row(gt, render, view))
    report = {
        "evaluation_dir": str(evaluation_dir.resolve()),
        "mask_source": "gt_nonblack_proxy" if masks_dir is None else "provided",
        "masks_dir": None if masks_dir is None else str(Path(masks_dir).resolve()),
        "threshold": threshold if masks_dir is None else None,
        "views": views,
        "pooled": {region: _pool(views, region) for region in ("full_image", "foreground")},
        "weakest_views_first": [view["name"] for view in sorted(views, key=lambda view: view["foreground"]["mse"], reverse=True)],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    comparison = Image.new("RGB", (1260, 340 * len(rows)))
    for index, row in enumerate(rows):
        comparison.paste(row, (0, index * 340))
    comparison.save(output_dir / "comparison.png")
    (output_dir / "quality.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    (output_dir / "report.md").write_text(_markdown(report), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evaluation_dir", type=Path, help="Directory containing gt/ and renders/ PNG pairs")
    parser.add_argument("--output", required=True, type=Path, help="Destination for quality.json, report.md and comparison.png")
    parser.add_argument("--masks", type=Path, help="Reference masks with matching PNG filenames and nonzero foreground pixels")
    parser.add_argument("--threshold", type=int, default=8, help="GT non-black proxy threshold when --masks is absent (default: 8)")
    args = parser.parse_args()
    try:
        report = build_report(args.evaluation_dir, args.output, args.masks, args.threshold)
    except (ValueError, OSError) as error:
        parser.exit(1, "Quality analysis failed: {}\n".format(error))
    print("{} views; pooled foreground PSNR {} dB; report: {}".format(
        len(report["views"]), _score(report["pooled"]["foreground"]["psnr_db"]), args.output / "report.md",
    ))


if __name__ == "__main__":
    main()
