# Reconstruction Quality Improvement Implementation Plan

> **Execution:** Inline in this session. The user approved the improvement order with “按照你说的进行改进” and requested the stop-that-shit skill. Continue without another design approval.

**Goal:** Improve the latest book reconstruction using measured resolution comparisons, foreground evaluation and views excluded from training.

**Architecture:** Keep training in the existing WSL GaussianObject installation and retain the original eight-image result as the baseline. Analyze its exported image pairs locally with NumPy and Pillow. Change one training variable at a time and select results using both detail crops and independent views.

**Tech Stack:** Existing GaussianObject/3DGS trainer, Python 3.8, NumPy, Pillow, pytest, existing HTTP result transfer.

## Constraints and current evidence

- Preserve pre-existing worktree changes, original inputs, model and RX evaluation artifacts.
- Latest completed job: `manual-20261103T015319Z-b581f293`; input JPEGs are 1279×1706, exported GT/render pairs are 320×426.
- Full-image RX metrics: PSNR 40.439957, SSIM 0.997903, LPIPS 0.007667. These are input-view measurements, not evidence of independent-view quality.
- SH3 contains nonzero trained coefficients. Keep SH3 fixed for the first resolution comparison.
- Training resolution, actual iteration count, learning-rate schedule, densification schedule and checkpoint provenance require the actual WSL run/configuration; the HTTP status reports `0/0` and no log summary.
- HTTP access works. SSH access as `yp@10.150.14.62:22` with the existing key is rejected. A request for the working login/port is pending.
- No new capture is available yet. Extra photographs and an expansion beyond the existing eight-image protocol are conditional on independent-view evidence, not an initial implementation task.

## Task 1: Make foreground comparisons usable

**Files:** Create `scripts/reconstruction/quality_report.py`, `tests/reconstruction/test_quality_report.py`, and `docs/development/RECONSTRUCTION_QUALITY.md`.

**Interface:** `analyze_pair(gt, render, mask=None, threshold=8)` measures full-image and foreground pixel errors. `build_report(evaluation_dir, output_dir, masks_dir=None, threshold=8)` reads `gt/*.png` and matching `renders/*.png`, writes `quality.json`, `report.md`, and a crop comparison image. CLI accepts those paths and an optional reference mask directory.

- [x] Write mathematical behavior tests: foreground error is invariant to black padding; masks are reference-based and support dark foreground; mismatched/missing pairs are rejected; CLI produces a report without changing server artifacts.
- [x] Run the tests and confirm failure because the analyzer is absent (7 failures).
- [x] Implement the analyzer with existing NumPy/Pillow dependencies. Use reference-mask pixels for PSNR/MAE and pixel-weighted pooled errors. A non-black GT mask is explicitly an estimate; never label it as the original segmentation mask.
- [x] Run the tests (7 passed) and generate reports for the October 28 and November 3 results under `runtime/reconstruction-quality/20261103/`.
- [x] Inspect the comparison crops and document the measured weakest views for the training experiment. View 00005: approximate foreground PSNR 30.614 dB, 93.83% of foreground squared error in the inner one-pixel silhouette band. View 00007: 34.586 dB, 91.08%. See `docs/development/RECONSTRUCTION_QUALITY.md`.

## Task 2: Execute the resolution comparison on WSL

**Files:** Inspect the actual WSL `baseline`, trainer arguments, current task logs, masks, cameras and checkpoint configuration before determining edits. Keep each experiment in a separate output directory.

- [ ] Restore authorized SSH access and read any applicable `AGENTS.md` on WSL.
- [ ] Record the actual completed iteration count, training resolution, SH activation schedule, learning rates, densification and seed/initialization.
- [ ] Inspect reference masks and camera reprojection/pose diagnostics, especially the weakest image pairs. Fix confirmed defects before comparing resolutions.
- [ ] With the same inputs, initialization, SH3 and iteration/schedule settings, compare the baseline against half-resolution training; compare full resolution if the half-resolution trial improves useful detail and GPU resources permit.
- [ ] Render every candidate at the same comparison resolution. Compare foreground error, detail crops, runtime and model size; do not compare scores measured at different output resolutions as though they were equivalent.

## Task 3: Validate rotation quality and retain the measured improvement

- [ ] Use newly available held-out photographs, or an explicit leave-one-out training/evaluation split using the current photographs. Exclude held-out views from optimization and document whether camera/geometry preprocessing used them.
- [ ] If error is still caused by geometry/floaters, adjust the responsible mask, pose, densification or pruning behavior and repeat the affected comparison.
- [ ] Compare the current training length with a longer run only after recording the actual schedule; do not infer training length from a PLY header or SH coefficient values.
- [ ] If missing view coverage remains the limiting factor, report the required capture positions and extend the capture/transfer protocol only with the corresponding usable images and server support.
- [ ] Keep the candidate whose measured detail and independent-view quality improve, record its configuration and comparison artifacts, and verify it can be loaded through the existing result viewer.

The goal remains incomplete until the training comparison and independent-view verification have actually run; a local analysis tool alone does not complete the requested improvement.
