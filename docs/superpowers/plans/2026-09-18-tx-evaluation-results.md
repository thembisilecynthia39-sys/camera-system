# TX Evaluation Results Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the Jetson TX client and PySide6 result viewer to download, validate, persist, acknowledge, and display RX evaluation artifacts containing GT images, Render images, `results.json`, and `metrics_bar.png`.

**Architecture:** Keep PLY transfer unchanged as the core artifact. Add a focused evaluation client that reuses the existing Range transfer contract, atomically publishes `evaluation.zip` and its validated extraction, and returns a typed result. Persist optional evaluation fields on `ReconstructionJob`; after PLY ACK, evaluation is best-effort and never invalidates a valid PLY. Add an evaluation button to the existing viewer toolbar and a modal `EvaluationDialog` for the chart, metric cards, and per-view GT/Render comparison.

**Tech Stack:** Python 3, Pydantic v2, `requests`, standard-library `zipfile`/`hashlib`/`tempfile`, PySide6 Widgets, pytest, existing QSS design tokens.

## Global Constraints

- Preserve the existing PLY metadata, Range download, SHA-256 validation, ACK, and task recovery behavior.
- RX evaluation is optional: HTTP 404/409 or invalid evaluation data must preserve a valid local PLY and complete the task with `evaluation_error`.
- The evaluation archive must contain exactly `gt/00000.png`–`gt/00007.png`, `renders/00000.png`–`renders/00007.png`, `results.json`, and `metrics_bar.png` at its root.
- TX must not calculate PSNR, SSIM, or LPIPS and must not generate `metrics_bar.png`.
- All network, hashing, ZIP extraction, and file validation must stay off the Qt main thread.
- All new final files must be published atomically; incomplete downloads remain `.part` files or temporary directories.
- Reuse existing PySide6 Widgets, QSS, semantic tokens, `MetricCard`, `StatusBanner`, and Chinese UI copy.
- Do not add a new top-level navigation page or a new runtime dependency for chart rendering.
- Every production behavior change starts with a failing test and ends with the focused test plus the relevant regression suite passing.

---

## File Map

Create or modify only the following scoped files unless a test exposes a required adjacent export:

- Modify `Tx_Rx/tx_rx/protocol/models.py` and `Tx_Rx/tx_rx/protocol/__init__.py` for evaluation protocol types.
- Create `Tx_Rx/tx_rx/jetson_client/evaluation.py` for metadata, Range download, ZIP validation, atomic extraction, and evaluation ACK.
- Modify `Tx_Rx/tx_rx/jetson_client/transfer.py` only to extract a shared Range-download helper without changing PLY behavior.
- Modify `Tx_Rx/tx_rx/jetson_client/__init__.py` to export the evaluation client API.
- Modify `Tx_Rx/tx_rx/config.py`, `Tx_Rx/config.example.yaml`, `src/camera_system_app/config/settings.py`, and `src/camera_system_app/ui/pages/settings.py` for the evaluation size limit and settings round-trip.
- Modify `src/camera_system_app/domain/reconstruction.py` for optional evaluation persistence and result events.
- Modify `src/camera_system_app/application/reconstruction_service.py` to run the optional evaluation phase and write `result_manifest.json`.
- Create `src/camera_system_app/ui/widgets/evaluation_dialog.py` for the evaluation viewer.
- Modify `src/camera_system_app/ui/widgets/viewer_toolbar.py`, `src/camera_system_app/ui/widgets/__init__.py`, `src/camera_system_app/ui/pages/result_viewer.py`, and `src/camera_system_app/ui/reconstruction_bindings.py` for the Qt entry point and bindings.
- Add or modify `Tx_Rx/tests/test_models.py`, `Tx_Rx/tests/test_evaluation.py`, `Tx_Rx/tests/test_http_protocol.py`, `tests/app_shell/test_reconstruction_workflow.py`, `tests/app_shell/test_evaluation_dialog.py`, `tests/app_shell/test_ui_design_system.py`, and `tests/app_shell/test_viewer_project_integration.py`.

## Task 1: Add the protocol models and configuration contract

**Files:**
- Modify: `Tx_Rx/tx_rx/protocol/models.py`
- Modify: `Tx_Rx/tx_rx/protocol/__init__.py`
- Modify: `Tx_Rx/tx_rx/jetson_client/__init__.py`
- Modify: `Tx_Rx/tx_rx/config.py`
- Modify: `Tx_Rx/config.example.yaml`
- Modify: `src/camera_system_app/config/settings.py`
- Modify: `src/camera_system_app/ui/pages/settings.py`
- Test: `Tx_Rx/tests/test_models.py`
- Test: `Tx_Rx/tests/test_config.py`

**Interfaces:**
- Produces `EvaluationMetrics`, `EvaluationMetadata`, `EvaluationAck`, and `TxRxConfig.max_evaluation_size_bytes`.
- `EvaluationMetadata` accepts future server fields with the existing `extra="ignore"` policy but validates all fields needed by the client.

- [ ] **Step 1: Write failing model tests.** Add tests that build valid metadata with `message_type="evaluation_result"`, `filename="evaluation.zip"`, 8 GT/Render files, and the three metric values; assert invalid SHA-256, zero sizes, invalid counts, and wrong filenames fail.

- [ ] **Step 2: Run the focused model tests.**

Run: `pytest -q Tx_Rx/tests/test_models.py -k evaluation`

Expected: FAIL because the evaluation models and exports do not exist.

- [ ] **Step 3: Implement the models and exports.** Add strict metric fields named `SSIM`, `PSNR`, and `LPIPS`; add metadata and ACK models following current Pydantic conventions; export them from both protocol `__init__.py` files.

- [ ] **Step 4: Add the configuration field and migration-safe settings round-trip.** Default `max_evaluation_size_bytes` to `2147483648`, accept missing legacy values by using the default, include it in `AppSettings.as_dict()`, and preserve the current settings page layout without adding a visible control.

- [ ] **Step 5: Run the focused tests.**

Run: `pytest -q Tx_Rx/tests/test_models.py Tx_Rx/tests/test_config.py`

Expected: PASS, including all existing tests.

## Task 2: Extract shared Range transfer behavior without changing PLY behavior

**Files:**
- Modify: `Tx_Rx/tx_rx/jetson_client/transfer.py`
- Test: `Tx_Rx/tests/test_http_protocol.py`

**Interfaces:**
- Produces an internal shared ranged-file helper used by both `download_ply()` and the new evaluation downloader.
- `download_ply()` keeps its current public signature and output paths.

- [ ] **Step 1: Add a PLY regression assertion before refactoring.** Extend the existing HTTP test to assert that every PLY request still sends the expected `Range`, `If-Range`, `Content-Range`, chunk index, chunk count, file size, and whole-file SHA-256.

- [ ] **Step 2: Run the regression test.**

Run: `pytest -q Tx_Rx/tests/test_http_protocol.py -k 'real_http_status_metadata_multirange_and_ack or capture_flat_result or single_range_download'`

Expected: PASS before the helper refactor.

- [ ] **Step 3: Extract the helper.** Move only the common loop that requests each range, validates response headers, counts received bytes, hashes each chunk, fsyncs the `.part` file, verifies the whole file, and atomically renames it. Keep PLY-specific metadata constants and error wording compatible with current tests.

- [ ] **Step 4: Run all existing transfer tests.**

Run: `pytest -q Tx_Rx/tests/test_http_protocol.py Tx_Rx/tests/test_transfer_cancellation.py`

Expected: PASS with no changed PLY behavior.

## Task 3: Implement evaluation metadata, secure ZIP validation, download, and ACK

**Files:**
- Create: `Tx_Rx/tx_rx/jetson_client/evaluation.py`
- Modify: `Tx_Rx/tx_rx/jetson_client/__init__.py`
- Test: `Tx_Rx/tests/test_evaluation.py`
- Test: `Tx_Rx/tests/test_http_protocol.py`

**Interfaces:**
- `get_evaluation_metadata(task_id, capture_id, config, session=None, cancel_check=None) -> Optional[EvaluationMetadata]`.
- `download_evaluation(metadata, config, session=None, cancel_check=None, progress_callback=None) -> EvaluationDownloadResult`.
- `acknowledge_evaluation(metadata, result, config, session=None, cancel_check=None) -> EvaluationAck`.
- `EvaluationDownloadResult` contains `archive_path`, `evaluation_dir`, `metrics`, `file_size`, and `sha256`.

- [ ] **Step 1: Build a test HTTP receiver fixture.** Extend the existing simulated receiver or add a fixture in `test_evaluation.py` that serves evaluation metadata, Range responses with the same `X-GO-*` headers as PLY, and an evaluation ACK endpoint. The fixture must support toggling unavailable metadata, bad chunk hash, bad whole-file hash, and invalid archive content.

- [ ] **Step 2: Write failing tests for the public client API.** Cover a successful multi-range download and ACK; 404/409 returning `None`; task/capture identity mismatch; wrong message constants; size limit rejection; bad chunk hash; bad whole-file hash; cancellation; and repeated valid download reuse.

- [ ] **Step 3: Write failing archive-validation tests.** Create ZIP fixtures for the valid four-part layout, missing `metrics_bar.png`, missing metric field, non-finite metric, wrong image count, wrong image name, absolute path, `../` path, symlink entry, and non-PNG chart bytes.

- [ ] **Step 4: Implement metadata and Range download.** Validate identity and constants, return `None` only for HTTP 404/409, enforce `max_evaluation_size_bytes`, reuse the shared Range helper, save `evaluation.zip.part`, and atomically publish `evaluation.zip`.

- [ ] **Step 5: Implement secure extraction.** Accept exactly the 18 expected PNG members plus `results.json` and `metrics_bar.png` (8 GT + 8 Render + 2 files), reject unsafe members and symlinks, validate non-empty PNG signatures and exact names, parse finite `PSNR`/`SSIM`/`LPIPS`, extract into a sibling temporary directory, and atomically publish `evaluation/`.

- [ ] **Step 6: Implement evaluation ACK.** POST the task identity, `evaluation.zip`, size, and SHA-256 to `/result/<task_id>/evaluation/ack`; validate the response identity and `message_type="evaluation_acknowledged"`.

- [ ] **Step 7: Run the focused evaluation suite.**

Run: `pytest -q Tx_Rx/tests/test_evaluation.py Tx_Rx/tests/test_http_protocol.py -k 'evaluation or ply'`

Expected: PASS, including the existing PLY tests.

## Task 4: Persist evaluation results and integrate the reconstruction workflow

**Files:**
- Modify: `src/camera_system_app/domain/reconstruction.py`
- Modify: `src/camera_system_app/application/reconstruction_service.py`
- Modify: `src/camera_system_app/infrastructure/reconstruction_repository.py` only if an atomic manifest helper is needed
- Test: `tests/app_shell/test_reconstruction_workflow.py`

**Interfaces:**
- `ReconstructionJob` persists optional evaluation archive path, extracted path, size, SHA-256, metric mapping, error, and ACK timestamp.
- `ResultAvailableEvent` exposes optional `evaluation_path` and `evaluation_metrics` while preserving its existing four-argument construction.
- The workflow keeps PLY as the core completion criterion.

- [ ] **Step 1: Add failing domain persistence tests.** Construct a job with evaluation fields, serialize and restore it, and assert legacy payloads without those fields still load with empty defaults. Construct a result event with and without evaluation fields.

- [ ] **Step 2: Run the domain/workflow tests.**

Run: `pytest -q tests/app_shell/test_reconstruction_workflow.py -k 'persist or completed'`

Expected: FAIL because the domain fields are absent.

- [ ] **Step 3: Implement optional domain fields.** Append defaulted fields to the dataclass so existing callers remain valid; resolve new paths in `__post_init__`; include them automatically in `to_dict()` and `from_dict()`.

- [ ] **Step 4: Add failing end-to-end workflow tests.** Add mock-server scenarios for: PLY plus evaluation success; evaluation metadata unavailable with PLY success; invalid evaluation ZIP with PLY success; persisted manifest; and completed-job restore.

- [ ] **Step 5: Integrate the optional evaluation phase.** After PLY publication and PLY ACK, call the evaluation client. On successful evaluation, persist all fields and send evaluation ACK. On non-cancellation evaluation errors, keep `COMPLETED`, retain the PLY, and persist a readable `evaluation_error`; re-raise cancellation so shutdown semantics remain unchanged.

- [ ] **Step 6: Write `result_manifest.json` atomically.** Place it beside the PLY and evaluation archive with PLY metadata and either the complete evaluation metadata or `{ "available": false, "error": ... }`. Do not expose remote filesystem paths.

- [ ] **Step 7: Update completed-job fast return and result event.** Validate the PLY as before, reuse valid evaluation files when present, and return optional evaluation context without making an old PLY-only task fail.

- [ ] **Step 8: Run the workflow suite.**

Run: `pytest -q tests/app_shell/test_reconstruction_workflow.py Tx_Rx/tests/test_http_protocol.py`

Expected: PASS for old PLY-only servers and new evaluation-capable servers.

## Task 5: Add the Qt evaluation dialog and result-page entry point

**Files:**
- Create: `src/camera_system_app/ui/widgets/evaluation_dialog.py`
- Modify: `src/camera_system_app/ui/widgets/viewer_toolbar.py`
- Modify: `src/camera_system_app/ui/widgets/__init__.py`
- Modify: `src/camera_system_app/ui/pages/result_viewer.py`
- Test: `tests/app_shell/test_evaluation_dialog.py`
- Test: `tests/app_shell/test_ui_design_system.py`

**Interfaces:**
- `EvaluationDialog(evaluation_dir: Path, metrics: Mapping[str, float], task_label: str, parent=None)`.
- `EvaluationDialog.set_view_index(index: int)` updates the GT and Render labels.
- `ViewerToolbar.evaluation_requested` emits when the new “评估” tool button is activated.
- `ResultViewerPage.set_evaluation(evaluation_path, metrics, task_label)` enables the button only when the directory and required files are valid.

- [ ] **Step 1: Write failing dialog tests.** Create a temporary evaluation directory with a valid chart, `results.json`, and 8 tiny PNG pairs. Assert that the dialog shows the three metric values, has a 0–7 selector, updates both image paths when the selector changes, and closes on Escape.

- [ ] **Step 2: Run the focused UI tests.**

Run: `pytest -q tests/app_shell/test_evaluation_dialog.py -v`

Expected: FAIL because the dialog and toolbar signal do not exist.

- [ ] **Step 3: Implement `EvaluationDialog`.** Use a scrollable chart label, existing `MetricCard`, a `QComboBox`, two aspect-preserving image labels, an explicit close button, accessible names, and a clear missing-file state. Keep the dialog usable at the current minimum window size.

- [ ] **Step 4: Add the toolbar button and page state.** Add the button in the secondary toolbar row, connect the signal through `ResultViewerPage`, default it disabled, and expose a `show_evaluation()` method that opens the dialog without affecting the PLY viewer.

- [ ] **Step 5: Run focused UI and design-system tests.**

Run: `pytest -q tests/app_shell/test_evaluation_dialog.py tests/app_shell/test_ui_design_system.py -k 'evaluation or viewer or metric'`

Expected: PASS with existing style and accessibility tests unchanged.

## Task 6: Bind restored and newly completed jobs to the evaluation UI

**Files:**
- Modify: `src/camera_system_app/ui/reconstruction_bindings.py`
- Modify: `src/camera_system_app/ui/viewer_bindings.py`
- Modify: `src/camera_system_app/ui/pages/history.py` only if a signal change is required; prefer keeping the current path signal compatible
- Test: `tests/app_shell/test_reconstruction_workflow.py`
- Test: `tests/app_shell/test_viewer_project_integration.py`

**Interfaces:**
- Newly completed events and restored jobs both call `ResultViewerPage.set_evaluation(...)`.
- The binding resolves a history result path back to its persisted job before opening the dialog, preserving the current `open_result_requested(str)` signal.

- [ ] **Step 1: Write failing binding tests.** Assert that initialization with a completed job enables evaluation, a newly completed event passes evaluation context, and opening a historical PLY restores the matching evaluation directory and metric mapping.

- [ ] **Step 2: Implement binding synchronization.** Add one helper that applies PLY and optional evaluation context to the result page. Call it from initialization, result completion, and historical result opening. Show a non-blocking status message when the PLY exists but evaluation is unavailable.

- [ ] **Step 3: Run binding tests.**

Run: `pytest -q tests/app_shell/test_reconstruction_workflow.py tests/app_shell/test_viewer_project_integration.py -k 'result or evaluation or completed'`

Expected: PASS.

## Task 7: Full regression, documentation, and handoff

**Files:**
- Modify: `Tx_Rx/README.md` with the TX evaluation artifact layout and endpoint call order.
- Modify: `Tx_Rx/config.example.yaml` if the earlier task did not include the new limit.
- Modify: the relevant tests only if a regression exposes a real contract mismatch.

- [ ] **Step 1: Run the complete focused suites.**

Run: `pytest -q Tx_Rx/tests tests/app_shell`

Expected: PASS with no unexpected warnings or errors.

- [ ] **Step 2: Run compile checks.**

Run: `python3 -m compileall -q Tx_Rx src`

Expected: exit code 0.

- [ ] **Step 3: Review the working tree.** Confirm only the scoped feature files and the approved design/plan documents changed; do not stage or overwrite existing unrelated user edits.

- [ ] **Step 4: Document the final behavior.** State the local directory layout, optional-RX fallback, evaluation ACK sequence, and Qt entry point in `Tx_Rx/README.md`.

- [ ] **Step 5: Report verification.** Include the exact test commands, counts, any environment-dependent skips, and the final list of changed files.

### Task 8: Expose evaluation as navigation item 07

**Files:**
- Create: `src/camera_system_app/ui/pages/evaluation.py`
- Modify: `src/camera_system_app/ui/widgets/evaluation_dialog.py`
- Modify: `src/camera_system_app/ui/widgets/__init__.py`
- Modify: `src/camera_system_app/ui/pages/__init__.py`
- Modify: `src/camera_system_app/ui/main_window.py`
- Modify: `src/camera_system_app/ui/reconstruction_bindings.py`
- Modify: `src/camera_system_app/ui/theme.py`
- Modify: `tests/app_shell/test_evaluation_dialog.py`
- Modify: `tests/app_shell/test_ui_design_system.py`

**Interfaces:**
- Produces a fourth top-level navigation item, `04  评估结果`, backed by `EvaluationPage`.
- `EvaluationPage.set_evaluation(evaluation_path, metrics, task_label)` updates a reusable full evaluation view.
- The result page and menu 04 receive the same persisted evaluation context; the PLY viewer remains independent.

- [x] **Step 1: Add failing navigation and page tests.** Assert that the main window exposes seven entries, item 06 remains the diagnostics page, item 07 selects `evaluation_page`, and a complete evaluation directory renders the chart plus the selected GT/Render pair.

- [x] **Step 2: Extract the reusable evaluation view.** Move the chart, metric cards, selector, image pair, validation, and pixmap refresh logic into a `QWidget` that can be embedded by both the page and the existing dialog; preserve the dialog's public test-facing attributes and Escape/close behavior.

- [x] **Step 3: Add `EvaluationPage`.** Use the existing page shell and design tokens, show a persistent unavailable state until a valid evaluation context is supplied, and display the complete evaluation view without a modal close button.

- [x] **Step 4: Add menu 04 and binding synchronization.** Place the page immediately after the result page, renumber the following navigation labels, and update completed-job, history-result, and manually opened-result paths to set or clear the page context.

- [x] **Step 5: Run the focused UI and workflow tests.**

Run: `env QT_QPA_PLATFORM=offscreen PYTHONPATH=.:src:multiwebcam/src:Tx_Rx pytest -q tests/app_shell/test_evaluation_dialog.py tests/app_shell/test_ui_design_system.py tests/app_shell/test_reconstruction_workflow.py tests/app_shell/test_viewer_project_integration.py`

Expected: PASS, with the new page available at navigation row 6 and existing result/PLY behavior unchanged.
