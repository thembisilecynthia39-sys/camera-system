# Qt Application Test Audit and Bug-Fix Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Test the complete Qt application across unit, integration, UI, startup, and hardware-gated paths, then fix every reproducible application defect with a regression test.

**Architecture:** Treat the Qt application as four testable boundaries: the Python application shell and navigation, the reconstruction/evaluation data boundary, the viewer/Qt interaction layer, and the process-level startup/shutdown path. Run deterministic offscreen tests first, then run the neighboring Tx/Rx and multiwebcam suites, and keep GPU/X11-only behavior explicitly gated.

**Tech Stack:** Python 3.8-compatible application code, PySide6-compatible Qt shim/PyQt5, Qt Widgets, pytest, pytest-qt-style Qt fixtures already used by the repository, offscreen Qt, q3dviewer OpenGL, and optional pytest-cov.

## Global Constraints

- Preserve all pre-existing dirty worktree changes; edit only files required by a failing test or test infrastructure gap.
- Use Arrange/Act/Assert tests with isolated fixtures and no dependency on real cameras, network services, or a GPU for offscreen coverage.
- For every defect, reproduce it first, add the smallest failing regression test, make one root-cause fix, and rerun focused plus full regression tests.
- Hardware OpenGL tests remain opt-in or skipped when the Jetson X11/OpenGL session is unavailable; this is an environment limitation, not an application failure.
- Do not install dependencies or change external services during the audit.
- Do not commit changes unless explicitly requested by the user.

---

### Task 1: Establish the reproducible test baseline

**Files:**
- Inspect: `pyproject.toml`, `pytest.ini`, `tests/conftest.py`, `README.md`
- Create: no source files unless the baseline reveals a missing test fixture
- Test: existing `tests/`, `Tx_Rx/tests/`, and `multiwebcam/tests/`

**Interfaces:**
- Consumes: repository test configuration and the root `.venv-jetson` interpreter.
- Produces: a recorded test inventory, collection result, failure list, and environment limitations that drive later tasks.

- [ ] **Step 1: Inspect project test configuration and test inventory**

  Run:

  ```bash
  sed -n '1,220p' pyproject.toml
  sed -n '1,220p' pytest.ini 2>/dev/null || true
  find tests Tx_Rx/tests multiwebcam/tests -type f -name 'test_*.py' -o -name '*_test.py' | sort
  ```

  Expected: identify all configured test roots, Qt environment fixtures, and project-specific import paths before running tests.

- [ ] **Step 2: Collect the complete root suite without executing it**

  Run:

  ```bash
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest --collect-only -q
  ```

  Expected: collection completes without import errors; any collection error is recorded with its full traceback and treated as the first defect to investigate.

- [ ] **Step 3: Run the deterministic application-shell baseline**

  Run:

  ```bash
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell
  ```

  Expected: all available application-shell tests pass; the known Jetson X11/OpenGL test may be skipped with an explicit reason.

- [ ] **Step 4: Measure coverage when the installed environment supports it**

  Run:

  ```bash
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell --cov=src/camera_system_app --cov-report=term-missing
  ```

  Expected: obtain a coverage report if `pytest-cov` is installed; if the plugin is unavailable, record that limitation without installing packages.

### Task 2: Verify the Qt shell and navigation contract

**Files:**
- Inspect: `src/camera_system_app/ui/main_window.py`, `src/camera_system_app/ui/theme.py`, `src/camera_system_app/ui/pages/`
- Modify only if a failing test proves a defect: the specific UI source file
- Test: `tests/app_shell/test_main_window.py`, `tests/app_shell/test_evaluation_dialog.py`, and a new focused test only when an uncovered contract is reproducibly broken

**Interfaces:**
- Consumes: the application window, navigation model, page registry, and offscreen Qt fixture.
- Produces: verified menu ordering (`01` through `07`), page ownership (evaluation only in `04`), page visibility, and layout behavior at representative sizes.

- [ ] **Step 1: Run the existing shell and evaluation UI tests**

  Run:

  ```bash
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell/test_main_window.py tests/app_shell/test_evaluation_dialog.py
  ```

  Expected: navigation, empty-state, metric-card, chart, GT/Render, selector, and responsive-layout assertions pass.

- [ ] **Step 2: Exercise the shell at small and large sizes**

  Run the existing screenshot/smoke helpers if present, then inspect generated images with the image viewer. The representative checks are `1024x680` and `1600x900`; the evaluation page must retain visible metric cards, a balanced chart/comparison area, and distinct GT/Render regions without a large unused gap.

  Expected: no exception, zero-size child, clipped navigation item, or inaccessible `04 评估结果` page.

- [ ] **Step 3: If a shell defect is reproducible, write its failing test before editing code**

  Add one test named after the behavior, for example:

  ```python
  def test_evaluation_page_is_owned_by_navigation_item_04(qtbot):
      window = build_window_without_hardware()
      qtbot.addWidget(window)

      window.navigate_to("evaluation")

      assert window.current_page_key == "evaluation"
      assert window.navigation.current_key == "04"
  ```

  Run the focused test and verify it fails for the observed reason before making the minimal fix.

- [ ] **Step 4: Run the focused test, then the complete shell suite after each fix**

  Run:

  ```bash
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell/test_<changed_area>.py
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell
  ```

  Expected: the regression passes and no unrelated shell test changes from passing to failing.

### Task 3: Verify reconstruction-to-evaluation data flow

**Files:**
- Inspect: `src/camera_system_app/ui/reconstruction_bindings.py`, `src/camera_system_app/ui/pages/evaluation.py`, `src/camera_system_app/ui/widgets/evaluation_dialog.py`, `src/camera_system_app/models/`
- Modify only if a failing test proves a defect: the specific binding/model/widget file
- Test: `tests/app_shell/test_reconstruction_workflow.py`, `tests/app_shell/test_evaluation_dialog.py`, plus a focused regression test for each defect

**Interfaces:**
- Consumes: reconstruction status/results and evaluation artifacts (`results.json`, metric chart, GT, and Render image paths).
- Produces: deterministic UI state for valid data, empty state for missing data, and safe error handling for malformed or partial data.

- [ ] **Step 1: Run reconstruction workflow tests with evaluation tests together**

  Run:

  ```bash
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell/test_reconstruction_workflow.py tests/app_shell/test_evaluation_dialog.py
  ```

  Expected: valid result propagation, no stale evaluation controls in `03`, and stable empty/partial states.

- [ ] **Step 2: Exercise boundary cases through tests**

  Verify all of the following with isolated temporary data: valid three-metric results, missing `results.json`, malformed JSON, missing chart, missing GT, missing Render, mismatched GT/Render counts, and an unknown selected view. The UI must remain usable and must never silently display a valid-looking image for a missing counterpart.

- [ ] **Step 3: For every failure, trace the value from result path to widget state**

  Record the input payload, binding callback, model/page setter, and final widget property. Add temporary diagnostic assertions or logging only where needed to identify the first incorrect boundary; remove temporary instrumentation after the regression test is in place.

- [ ] **Step 4: Add failing regression test, implement one root-cause fix, and verify**

  Run the smallest failing test first, apply one minimal source change, then run the two-file focused command and the entire `tests/app_shell` suite. Do not combine data parsing, layout, and lifecycle changes in one fix.

### Task 4: Verify viewer and Qt interaction behavior

**Files:**
- Inspect: `src/camera_system_app/ui/viewer_bindings.py`, `src/camera_system_app/ui/pages/result_viewer.py`, `src/camera_system_app/ui/widgets/viewer_toolbar.py`, `src/camera_system_app/ui/lifecycle.py`
- Modify only if a failing test proves a defect: the specific viewer/lifecycle file
- Test: relevant `tests/app_shell/test_viewer*.py`, `tests/app_shell/test_q3dviewer*.py`, and focused regressions

**Interfaces:**
- Consumes: viewer page state, PLY load requests, toolbar actions, keyboard/mouse-safe signals, and lifecycle shutdown callbacks.
- Produces: verified signal routing, no evaluation controls in `03`, safe no-hardware behavior, and idempotent close/shutdown.

- [ ] **Step 1: Inventory and run viewer-related tests**

  Run:

  ```bash
  find tests/app_shell -maxdepth 1 -type f \( -iname '*viewer*' -o -iname '*lifecycle*' -o -iname '*main*' \) -print | sort
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell -k 'viewer or lifecycle or main_window'
  ```

  Expected: viewer interactions pass offscreen; hardware-only tests are explicitly skipped when their prerequisite session is absent.

- [ ] **Step 2: Test process-safe behavior with no hardware**

  Confirm that constructing the window with `--no-hardware` does not instantiate camera/GPU resources and that closing the window disconnects or tolerates repeated shutdown calls.

- [ ] **Step 3: For a failure, reproduce with a minimal Qt test before changing lifecycle/viewer code**

  The regression must assert the externally observable contract (signal, page state, or process exit), not private implementation details. Run the new test once to confirm failure, then fix only the first incorrect owner of the state.

- [ ] **Step 4: Run focused viewer tests and the shell regression suite**

  Run the changed test module, then `tests/app_shell`; retain any known hardware skip reason in the final report.

### Task 5: Run process-level startup/shutdown and neighboring subsystem suites

**Files:**
- Inspect: `src/camera_system_app/__main__.py`, `src/camera_system_app/bootstrap.py`, `src/camera_system_app/lifecycle.py`, `Tx_Rx/`, `multiwebcam/`
- Modify only if a reproducible process-level or cross-module test failure identifies an application defect.
- Test: startup smoke command, root tests, `Tx_Rx/tests`, and `multiwebcam/tests`

**Interfaces:**
- Consumes: command-line startup, no-hardware mode, Qt event loop, RX/TX protocol boundaries, and camera subsystem test fixtures.
- Produces: evidence about application exit behavior and cross-module compatibility without requiring real camera capture.

- [ ] **Step 1: Reproduce the no-hardware application smoke test with a bounded timeout**

  Run:

  ```bash
  timeout 20s env QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m camera_system_app --no-hardware --windowed --smoke-test-ms 1000
  ```

  Expected: the process exits zero after closing the window. If it times out, preserve the complete log, process state, and exact command as the first startup defect; do not guess at a fix.

- [ ] **Step 2: Trace any smoke timeout through the event-loop shutdown path**

  Compare the timer callback, window close event, lifecycle stop sequence, worker thread joins, and `QApplication` exit condition. Add a failing process/integration test or a deterministic unit reproduction before changing lifecycle code.

- [ ] **Step 3: Run the Tx/Rx protocol and reconstruction suites**

  Run:

  ```bash
  .venv-jetson/bin/python -m pytest -q Tx_Rx/tests
  ```

  Expected: all protocol/server tests pass without changing the application worktree.

- [ ] **Step 4: Run multiwebcam tests in two tiers**

  Run the deterministic tier first:

  ```bash
  .venv-jetson/bin/python -m pytest -q multiwebcam/tests --ignore=multiwebcam/tests/ui
  ```

  Then run the UI tier with `QT_QPA_PLATFORM=offscreen`. If the loader fails with the known `libGLdispatch.so.0: cannot allocate memory in static TLS block`, capture the loader error and environment; do not mask it as a passing test.

### Task 6: Final verification and handoff

**Files:**
- Inspect: all files changed during the audit
- Test: complete applicable matrix and `git diff --check`

**Interfaces:**
- Consumes: regression tests and fixes from Tasks 1–5.
- Produces: final pass/skip/fail matrix, remaining environment limitations, and links to changed files/tests.

- [ ] **Step 1: Run final application-shell and root verification**

  Run:

  ```bash
  git diff --check
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m compileall -q src/camera_system_app/ui
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q tests/app_shell
  QT_QPA_PLATFORM=offscreen PYTHONPATH=src:multiwebcam/src:Tx_Rx .venv-jetson/bin/python -m pytest -q
  ```

  Expected: no syntax or whitespace errors; all deterministic tests pass; any skip/failure is explained by a concrete environment or dependency condition.

- [ ] **Step 2: Review changed-file scope and test evidence**

  Run:

  ```bash
  git status --short
  git diff --stat
  git diff --check
  ```

  Expected: no accidental generated files, debug prints, broad resets, or unrelated rewrites.

- [ ] **Step 3: Report the result**

  The handoff must state the exact commands and counts for pass/fail/skip, each fixed defect with its regression test, and any remaining hardware-only limitation. Do not claim GPU/X11 coverage when it was skipped.

## Execution evidence — 2026-09-19

- Root collection: 304 tests collected successfully.
- Qt application shell: `274 passed, 1 skipped`; the skip is the explicit Jetson X11/OpenGL hardware test.
- Root suite: `303 passed, 1 skipped`.
- No-hardware process smoke: exited with status `0` using `--smoke-test-ms 1000` and `QT_QPA_PLATFORM=offscreen`.
- RX/TX suite: `77 passed`.
- multiwebcam deterministic suite: `95 passed`.
- multiwebcam UI suite: `94 passed` with `LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0`; without the preload, collection is blocked by the platform loader's static TLS limit.
- multiwebcam combined suite: `189 passed` with the same loader workaround.
- Qt application source compilation: passed with `compileall`.
- `git diff --check`: passed.
- Coverage was not collected because `pytest-cov` is not installed in the available Python 3.8 environment.
- No reproducible Qt application defect was found, so no source-code fix was made during this audit.
