# USB2 Hub Adaptive Capture Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Jetson capture application reliably open one USB3 camera plus three USB2 cameras on the current shared USB2 Hub by choosing safe runtime resolutions and retrying failed high-resolution sources at 640x480.

**Architecture:** V4L2 discovery will expose the USB link speed and a pure bus-path helper will identify cameras sharing a downstream Hub. `CaptureCoordinator` will calculate runtime-only low-resolution assignments for USB2 Hub groups and retry any remaining high-resolution startup failure once at 640x480. Persistent `multiwebcam.toml` profiles remain unchanged; the existing `CaptureSession` continues to own source lifetimes.

**Tech Stack:** Python 3.8-compatible dataclasses, V4L2/sysfs, OpenCV V4L2, PySide6 compatibility layer, pytest, existing multiwebcam `CaptureSession` and diagnostic scripts.

## Global Constraints

- Preserve the four-camera active pool limit.
- Use MJPEG at the configured FPS; only change runtime resolution for the fallback.
- USB3 cameras retain their configured 1280x720 runtime resolution.
- Three USB2 cameras sharing one downstream Hub use runtime 640x480.
- Do not persist runtime fallback resolution or rewrite camera profiles.
- Do not change uvcvideo parameters, USB power settings, or the thread ownership model.
- A failed camera must not stop healthy cameras from continuing.
- Follow TDD: each behavior gets a failing test before production code.

---

### Task 1: Expose USB speed and shared-Hub identity

**Files:**
- Modify: `multiwebcam/src/multiwebcam/sources/discovery.py:29-76,199-234`
- Test: `multiwebcam/tests/sources/test_discovery.py`

**Interfaces:**
- Produces `usb_shared_hub_bus(bus_info: str) -> str`, which removes the final USB port segment while preserving the controller and parent Hub path.
- Extends `FrameSourceOptions` with `link_speed_mbps: int | None = None`.
- `get_frame_source_options()` populates `link_speed_mbps` from the resolved `/sys/class/video4linux/<node>/device` ancestor that contains a `speed` file; unavailable or malformed values remain `None`.

- [x] **Step 1: Write the failing tests**

Add tests for:

```python
def test_usb_shared_hub_bus_removes_only_terminal_port():
    assert usb_shared_hub_bus("usb-3610000.xhci-2.2.1") == "usb-3610000.xhci-2.2"
    assert usb_shared_hub_bus("usb-3610000.xhci-2.2.3") == "usb-3610000.xhci-2.2"
    assert usb_shared_hub_bus("platform-camera") == "platform-camera"


def test_frame_source_options_can_record_link_speed():
    options = FrameSourceOptions(
        path="/dev/video1",
        model="USB Camera",
        driver="uvcvideo",
        bus_info="usb-3610000.xhci-2.2.1",
        modes=(),
        link_speed_mbps=480,
    )
    assert options.link_speed_mbps == 480
```

Also test the sysfs speed parser with a temporary directory containing a resolved-device-like ancestor and `speed` file; assert malformed/missing speed returns `None`.

- [x] **Step 2: Run the focused tests and verify RED**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/sources/test_discovery.py
```

Expected: FAIL because `usb_shared_hub_bus` and `link_speed_mbps` do not exist yet.

- [x] **Step 3: Implement the minimal discovery changes**

Implement the helper with the existing USB path convention, add the optional dataclass field after the non-default fields, and read speed by walking from the resolved V4L2 interface toward its parents. Keep the existing `v4l2-ctl` parsing and metadata-node filtering unchanged. Populate the new field only after a valid capture node has been identified.

- [x] **Step 4: Run the focused tests and verify GREEN**

Run the same command. Expected: all discovery tests pass.

- [x] **Step 5: Run the existing discovery tests again after cleanup**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/sources
```

Expected: PASS with no unrelated changes.

---

### Task 2: Plan shared USB2 Hub resolutions in the coordinator

**Files:**
- Modify: `multiwebcam/src/multiwebcam/ui/coordinator.py:22-66,631-674`
- Test: `multiwebcam/tests/ui/test_imports.py`

**Interfaces:**
- `_initial_low_resolution_source_ids()` continues returning `set[int]`.
- The new rule groups only matched active sources with `link_speed_mbps is not None and <= 480` by `usb_shared_hub_bus(options.bus_info)`.
- A group with at least three active USB2 sources marks all of its source IDs for `_LOW_RESOLUTION`; existing root-controller overflow behavior remains the fallback for other layouts.

- [x] **Step 1: Write the failing coordinator tests**

Add a coordinator initialization test using fake `FrameSourceOptions` and the existing fake `CaptureSession` pattern:

```python
def test_capture_coordinator_lowers_three_usb2_sources_on_shared_hub(tmp_path, monkeypatch):
    # USB3 remains 720p; all three 480 Mbps children of xhci-2.2 become 480p.
    import multiwebcam.ui.coordinator as coordinator_module

    repo = ProfileRepository(tmp_path)
    buses = [
        "usb-3610000.xhci-1.3",
        "usb-3610000.xhci-2.2.1",
        "usb-3610000.xhci-2.2.2",
        "usb-3610000.xhci-2.2.3",
    ]
    for source_id, bus in enumerate(buses):
        repo.save(SourceProfile.with_defaults(source_id, bus).with_resolution((1280, 720)))

    discovered = [
        FrameSourceOptions(
            path=f"/dev/video{source_id}",
            model="Camera",
            driver="uvcvideo",
            bus_info=bus,
            modes=(VideoMode("MJPG", 1280, 720, 30.0),),
            link_speed_mbps=5000 if source_id == 0 else 480,
        )
        for source_id, bus in enumerate(buses)
    ]

    class _FakeSession:
        def __init__(self, frame_sources, recording_settings=None):
            self.active_device_paths = [source.device_path for source in frame_sources]

    monkeypatch.setattr(coordinator_module, "CaptureSession", _FakeSession)
    coordinator = CaptureCoordinator(tmp_path)
    coordinator.initialize(discovered=discovered)
    runtime = {
        source_id: config.resolution
        for source_id, config in coordinator._runtime_configs.items()
    }
    assert runtime == {
        0: (1280, 720),
        1: (640, 480),
        2: (640, 480),
        3: (640, 480),
    }
```

Add a second test with two USB2 sources sharing a Hub and one USB3 source; assert the two USB2 sources retain their configured 720p because the three-camera shared-Hub threshold is not met.

Add a topology-rebind test proving that, when link speeds are known, a saved
640x480 profile remains on a USB2 option even if V4L2 discovery order changes.

- [x] **Step 2: Run only the new tests and verify RED**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/ui/test_imports.py -k 'shared_hub'
```

Expected: FAIL because the coordinator currently knows only the root-controller limit.

- [x] **Step 3: Implement the minimal topology-aware planner**

Import `usb_shared_hub_bus`, collect active USB2 source IDs by shared-Hub key, merge those IDs into `low_resolution_source_ids`, and leave the existing root overflow calculation intact. Use `options.link_speed_mbps` to prevent USB3 sources from entering the USB2 group. Keep `_runtime_configs` as the only place where the downgrade is recorded.

- [x] **Step 4: Run the focused coordinator tests and verify GREEN**

Run the same `-k shared_hub` command. Expected: PASS.

- [x] **Step 5: Run all coordinator import/UI tests**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/ui/test_imports.py
```

Expected: PASS, including the pre-existing root-controller resolution tests.

---

### Task 3: Retry a failed high-resolution source at 640x480

**Files:**
- Modify: `multiwebcam/src/multiwebcam/ui/coordinator.py:790-798`
- Modify: `multiwebcam/src/multiwebcam/pipeline/session.py:337-386`
- Test: `multiwebcam/tests/ui/test_imports.py`
- Test: `multiwebcam/tests/pipeline/test_session_startup.py`

**Interfaces:**
- Adds `CaptureCoordinator._retry_failed_sources_at_low_resolution() -> None`.
- `CaptureSession.add_source()` removes a path from `_startup_errors` after a successful add, so a recovered camera is no longer reported as failed.

- [x] **Step 1: Write the failing retry tests**

Add a coordinator test with a fake session whose `startup_errors` contains one high-resolution path. Replace `FrameSource` with a test double and assert `add_source()` receives 640x480, the runtime config is updated, and the matching `SourceInfo.error` is cleared.

Add a session test that seeds `_startup_errors`, successfully adds a source through a fake `FrameSource`, and asserts `startup_errors == {}` afterward.

- [x] **Step 2: Run the new retry tests and verify RED**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/ui/test_imports.py -k retry_failed
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/pipeline/test_session_startup.py -k startup_error
```

Expected: FAIL because no retry method exists and `add_source()` does not clear the stored failure.

- [x] **Step 3: Implement the minimal retry path**

Call `_record_session_startup_errors()` immediately after `CaptureSession.start()`, then call the retry helper before pausing ignored producers. For each failed non-ignored source whose effective runtime resolution is 1280x720, create a copy with 640x480 and call `session.add_source()`. On success update `_runtime_configs`, clear `info.error`, and log a warning containing the path and fallback resolution. Catch the fallback exception per source so healthy sources remain active.

- [x] **Step 4: Run the focused retry tests and verify GREEN**

Run both commands from Step 2. Expected: PASS.

- [x] **Step 5: Run the full capture-session and coordinator tests**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/pipeline multiwebcam/tests/ui/test_imports.py
```

Expected: PASS.

---

### Task 4: Fix the diagnostic probe command paths

**Files:**
- Modify: `multiwebcam/scripts/diagnostics/diagnose_usb_cameras.py:103-120`
- Modify: `multiwebcam/scripts/diagnostics/probe_pyav_four_cameras.py`
- Test: `multiwebcam/tests/scripts/test_diagnose_usb_cameras.py`
- Test: `multiwebcam/tests/scripts/test_probe_pyav_four_cameras.py`

**Interfaces:**
- `build_probe_command()` returns commands using `scripts/diagnostics/<script>` because `run_command()` executes with `PROJECT_ROOT=multiwebcam` as its working directory.

- [x] **Step 1: Write the failing path test**

Create the script test module and assert:

```python
def test_probe_commands_resolve_from_multiwebcam_project_root():
    command = build_probe_command("probe_four_camera_pipeline.py", ["/dev/video1"], 640, 480, 30, 1.0)
    assert command[1] == "scripts/diagnostics/probe_four_camera_pipeline.py"
```

- [x] **Step 2: Run the test and verify RED**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/scripts/test_diagnose_usb_cameras.py
```

Expected: FAIL because the current command is `scripts/<script>`.

- [x] **Step 3: Implement the path correction**

Change only the relative path component; keep device discovery, fixed project working directory, timeouts, and report formatting unchanged. Replace the
Python 3.10-only `zip(..., strict=True)` call in the PyAV probe with a helper
that preserves strict-length validation on the Jetson's Python 3.8 runtime.

- [x] **Step 4: Run the script test and the diagnostics-related tests**

Run the focused test and:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests/scripts multiwebcam/tests/sources
```

Expected: PASS.

---

### Task 5: Verify end-to-end behavior and document the runtime fallback

**Files:**
- Modify: `multiwebcam/README.md` in the Jetson and diagnostics sections
- Modify: `docs/superpowers/specs/2026-08-11-usb2-hub-adaptive-capture-design.md` only if implementation details require clarification

- [x] **Step 1: Run the complete multiwebcam test suite**

Run:

```bash
PYTHONPATH=multiwebcam/src pytest -q multiwebcam/tests
```

Expected: PASS.

- [x] **Step 2: Run static checks for changed Python files**

Run:

```bash
ruff check multiwebcam/src/multiwebcam/sources/discovery.py multiwebcam/src/multiwebcam/ui/coordinator.py multiwebcam/src/multiwebcam/pipeline/session.py multiwebcam/scripts/diagnostics/diagnose_usb_cameras.py multiwebcam/tests
```

Expected: PASS.

- [x] **Step 3: Run the corrected hardware diagnostic after cameras are re-enumerated**

Run on the Jetson with direct device access:

```bash
cd /home/jetson/3DGS/camera_system/multiwebcam
PYTHONPATH=src ../.venv-jetson/bin/python scripts/diagnostics/diagnose_usb_cameras.py --max-devices 4 --width 640 --height 480 --fps 30 --duration 3
```

Expected: the report runs all three sub-probes instead of reporting “can't open file”; it should show current `bus_info`, USB speeds/topology, and four-camera frame results.

- [ ] **Step 4: Run the application-path configured smoke test**

Start the main application and confirm the capture page reports four active cameras with the USB3 tile at 1280x720 and the three shared-Hub USB2 tiles at 640x480. If a camera is already stuck after a failed V4L2 STREAMON, disconnect/reconnect the Hub once before this validation; this is an external device-state reset, not an application change.

- [x] **Step 5: Update user-facing documentation**

Add a concise troubleshooting note: the supported four-camera combination is topology-dependent; on a shared USB2 Hub the application automatically uses 640x480 for the USB2 group, while preserving 720p on USB3. Explain that all-720p USB2 requires separate USB2 controller/Hub bandwidth.
