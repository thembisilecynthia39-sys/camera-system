# USB Camera Lifecycle Fixes Implementation Plan

**Goal:** Fix review findings 2–5 for four cameras: three USB2 cameras and one USB3 camera.

**Architecture:** Keep CaptureCoordinator responsible for modes and runtime capture configuration, and CaptureSession responsible for replacing and restoring device readers. Reuse the existing USB topology planner and one-time 640x480 fallback. Execute the four fixes sequentially in this session, with a failing regression test before each implementation.

**Tech Stack:** Python 3.8, OpenCV/V4L2, Qt compatibility layer, pytest.

## Global Constraints

- Preserve the maximum of four active cameras.
- Leave finding 1 (persistent identity rebinding) unchanged.
- Preserve existing worktree changes and saved camera profiles.
- Do not change USB drivers, power management, dependencies, or capture backends.
- Keep camera open/warm-up work outside the Qt event thread except the existing explicit configuration action.
- Use physical-device doubles for regression tests; hardware availability does not determine unit-test outcomes.

## Finding 2: Preserve modes after discovery

**Files:** `multiwebcam/src/multiwebcam/ui/coordinator.py`, `multiwebcam/tests/ui/test_camera_lifecycle.py`.

**Interfaces:** `_on_camera_load_completed(result)` restores grid, focus, or pause according to the current presenter state and explicit manual-load intent. `set_model_mode(active)` defers GPU handoff until pending camera work ends; `_poll_hotplug()` defers device opens while the viewer owns resources.

1. Add regressions exercising real CapturePresenter modes for focus and paused refreshes, manual resume, and model-view deferral.
2. Run `pytest -q multiwebcam/tests/ui/test_camera_lifecycle.py` and confirm refresh changes focus/paused to grid before the fix.
3. Restore focus using the current source ID/path and runtime config; return to the grid if that source has disappeared. Resume paused capture only for an explicit manual load. Preserve the pending model request until the camera worker completes.
4. Run the new regressions and existing UI tests.

## Finding 3: Restore the previous source after replacement failure

**Files:** `multiwebcam/src/multiwebcam/pipeline/session.py`, `multiwebcam/src/multiwebcam/ui/coordinator.py`, `multiwebcam/tests/pipeline/test_source_replacement.py`.

**Interfaces:** `replace_source(device_path, new_config)` still raises when the requested configuration fails, but restarts the previous source and reader first. If restoration also fails, remove the stopped source from active membership and expose both errors for UI diagnostics and later retry.

1. Add regressions with synthetic VideoCapture handles for failed new configuration, successful rollback, failed rollback, and a healthy peer.
2. Run `pytest -q multiwebcam/tests/pipeline/test_source_replacement.py` and confirm the previous reader stops producing after failed replacement.
3. Restart the previous source/producer on failure, preserve pause state, and keep a double failure visible without an inactive reader counted as active.
4. Run source replacement, startup, producer, and recording lifecycle tests.

## Finding 4: Synchronize configuration and snapshot metadata

**Files:** `multiwebcam/src/multiwebcam/ui/coordinator.py`, `multiwebcam/tests/ui/test_camera_lifecycle.py`.

**Interfaces:** Successful `_on_apply_config(view)` updates `_runtime_configs[source_id]` along with the saved profile; `create_focus_view(source_id)` displays that runtime configuration.

1. Add regressions for changing 640x480@30 to 1280x720@15 and reopening focus on a runtime-degraded source.
2. Run `pytest -q multiwebcam/tests/ui/test_camera_lifecycle.py -k config` and confirm snapshot metadata retains 640x480@30 before the fix.
3. Synchronize runtime config only after replacement succeeds, and use runtime config when entering focus.
4. Run the configuration regressions and snapshot tests.

## Finding 5: Apply bandwidth planning when reactivating cameras

**Files:** `multiwebcam/src/multiwebcam/ui/coordinator.py`, `multiwebcam/tests/ui/test_camera_lifecycle.py`.

**Interfaces:** `_activation_config(info)` uses the existing shared-Hub policy over active cameras plus the target camera. `_activate_source_blocking(source_id, cancel_check=None)` retries a failed 1280x720 source once at 640x480, preserving FPS, format, backend, cancellation, and the saved profile.

1. Add a four-camera fixture with USB3 at 5000 Mbps and three sibling USB2 cameras at 480 Mbps. Check 640x480 for a rejoining USB2 camera and 1280x720 for USB3.
2. Add activation failure, fallback failure, and cancellation regressions; run them before implementation.
3. Reuse the shared-Hub grouping and bounded fallback during activation. When a third USB2 camera joins, bring existing high-resolution siblings into the same 640x480 plan before opening it; do not reset unrelated cameras or persist fallback resolutions.
4. Run the focused tests, then the existing capture/source/pipeline/recording/profile/UI/adapter suite with `LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0`.

## Completed Validation

Findings 2–5 are implemented. The 22 added regression cases were run against the original behavior before their corresponding fixes, alongside companion checks preserving working behavior.

```bash
LD_PRELOAD=/lib/aarch64-linux-gnu/libGLdispatch.so.0 .venv-jetson/bin/python -m pytest -c pyproject.toml -q multiwebcam/tests/sources multiwebcam/tests/pipeline multiwebcam/tests/recording multiwebcam/tests/profiles multiwebcam/tests/ui multiwebcam/tests/test_snapshot.py multiwebcam/tests/scripts tests/app_shell/test_capture_service.py tests/app_shell/test_stability_features.py tests/protocol/test_multiwebcam_adapter.py
```

Result: **216 passed in 5.17s**. Syntax checks and `git diff --check` passed. Four-camera topology coverage uses synthetic devices; this change does not establish a four-camera physical endurance-test result.
