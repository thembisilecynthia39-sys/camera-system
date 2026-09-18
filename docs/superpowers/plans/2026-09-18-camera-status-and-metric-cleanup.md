# Camera Status and Metric Cleanup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the Qt camera tiles and camera count reflect real active camera connections, and remove the S/B/F display chips without changing backend quality evaluation.

**Architecture:** Keep connection state separate from source-tile existence and quality state. `SourceTile` owns its visual connection state, `GridView` owns the set used for camera-count aggregation, and `CaptureCoordinator` synchronizes that set from active session paths and source errors after startup and hotplug refreshes. Quality calculation remains unchanged; only its three compact display chips and parsing helpers are removed.

**Tech Stack:** Python 3.8-compatible source, PySide6-compatible Qt shim, Qt Widgets, pytest, offscreen Qt tests.

## Global Constraints

- Do not modify V4L2 device discovery, USB topology logic, capture threads, recording, or quality algorithms.
- Do not change the backend quality-summary data format.
- Keep the existing camera-tile and global status-bar visual style.
- Use Qt offscreen tests for UI behavior.
- Preserve all unrelated existing worktree modifications.

---

### Task 1: Add failing tests for connection state and metric removal

**Files:**
- Modify: `multiwebcam/tests/ui/test_imports.py` near the existing `SourceTile` and `GridView` tests

**Interfaces:**
- Consumes: current `SourceTile`, `GridView`, `QLabel`, `QPixmap`, and the existing `qapp` fixture.
- Produces: executable expectations for `SourceTile.set_connected(bool)` and `GridView.set_source_connected(source_id, connected)`.

- [ ] **Step 1: Add the failing tile-state test**

Add a test next to `test_source_tile_construction`:

```python
def test_source_tile_starts_unconnected_and_quality_does_not_fake_online(qapp):
    tile = SourceTile(source_id=0, label="Test Camera")

    assert tile._state_chip.text() == "未连接"
    tile.update_quality("GOOD | sharp 80 | exp 90 | feat 100", "good")
    assert tile._state_chip.text() == "未连接"

    tile.set_connected(True)
    assert tile._state_chip.text() == "在线"
    tile.set_connected(False)
    assert tile._state_chip.text() == "未连接"
```

- [ ] **Step 2: Add the failing S/B/F removal test**

Add a test next to the tile-state test:

```python
def test_source_tile_does_not_render_sbf_parameter_chips(qapp):
    tile = SourceTile(source_id=0, label="Test Camera")

    assert not tile.findChildren(QLabel, "parameterChip")
    assert not hasattr(tile, "_sharp_chip")
    assert not hasattr(tile, "_exposure_chip")
    assert not hasattr(tile, "_feature_chip")
```

- [ ] **Step 3: Update the camera-count test to require explicit connection**

Replace the assumptions in `test_grid_view_refreshes_camera_count_when_source_recovers` so the test first marks the four sources connected, then checks disconnect/recovery:

```python
    for source_id in range(4):
        view.add_source(source_id, f"Camera {source_id}")
        view.set_source_connected(source_id, True)

    assert view._system_status.cameras._label.text() == "4 路摄像头"
    view.set_source_error(3, "Disconnected")
    assert view._system_status.cameras._label.text() == "3 路摄像头"

    view.clear_source_error(3)
    assert view._system_status.cameras._label.text() == "4 路摄像头"
```

- [ ] **Step 4: Add the failing no-camera-count assertion**

Add a test after the recovery test:

```python
def test_grid_view_does_not_count_tiles_as_connected_cameras(qapp):
    view = GridView()
    view.add_source(0, "Camera 0")

    assert view._tiles[0]._state_chip.text() == "未连接"
    assert view._system_status.cameras._label.text() == "0 路摄像头"

    view.display_frames({0: QPixmap(16, 16)})
    assert view._tiles[0]._state_chip.text() == "在线"
    assert view._system_status.cameras._label.text() == "1 路摄像头"
```

- [ ] **Step 5: Run the focused tests and verify they fail for the intended reasons**

Run from `multiwebcam/`:

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src ../.venv-jetson/bin/python -m pytest -q tests/ui/test_imports.py -k 'source_tile or grid_view_refreshes_camera_count or grid_view_does_not_count_tiles'
```

Expected: failures show the current default “在线”, missing connection-state methods, and the old tile-count behavior. Do not modify production code before observing these failures.

- [ ] **Step 6: Commit only the test changes**

```bash
git add multiwebcam/tests/ui/test_imports.py
git commit -m "test: define camera connection and metric display behavior"
```

### Task 2: Make `SourceTile` connection state explicit and remove S/B/F widgets

**Files:**
- Modify: `multiwebcam/src/multiwebcam/ui/views/source_tile.py:37-365`

**Interfaces:**
- Consumes: existing tile construction, ignore state, frame display, quality update, and error APIs.
- Produces: `SourceTile.set_connected(connected: bool) -> None`; a tile that starts as “未连接”, cannot be made online by quality-only updates, and contains no S/B/F chip widgets.

- [ ] **Step 1: Add explicit connection state storage and visual helper**

Initialize `self._connected = False`, make the initial dot muted, and make the initial chip text/status `未连接`/`muted`. Add:

```python
def set_connected(self, connected: bool) -> None:
    """Update the tile's connection state without changing quality data."""
    self._connected = connected
    if self._ignored:
        return
    self._state_chip.setText("在线" if connected else "未连接")
    self._state_chip.setProperty("status", "online" if connected else "muted")
    self._state_dot.setProperty("status", "good" if connected else "muted")
    self._repolish(self._state_chip)
    self._repolish(self._state_dot)
```

- [ ] **Step 2: Remove the S/B/F widgets and compact-mode handling**

Delete `_sharp_chip`, `_exposure_chip`, and `_feature_chip` creation and layout insertion. Remove their loop from `set_compact()` while retaining the existing FPS, jitter, quality, queue, ignore, and focus controls.

- [ ] **Step 3: Keep quality updates subordinate to connection state**

Keep the main quality label and tooltip updates. Remove `_quality_parts(summary)` and the loop that updates the three chips. Only apply the existing `在线`/`警告`/`严重` connection-row visual changes when `self._connected` is true and the tile is not ignored; a quality signal must not turn a disconnected tile online.

- [ ] **Step 4: Route frame, error, and ignore transitions through the explicit state**

Make `display_frame()` call `set_connected(True)` before displaying a non-ignored frame. Make `set_error()` set `self._connected = False` before showing “离线”. In `_apply_ignored_state(False)`, restore either “在线” or “未连接” according to `self._connected`, instead of always restoring “在线”. Preserve “忽略” while ignored.

- [ ] **Step 5: Delete the now-unused compact quality parsing helpers**

Remove `_compact_quality_summary`, `_quality_parts`, and `_zh_quality_level` if no remaining references exist in the file. Keep `_friendly_label` and all capture-quality behavior outside this display-only formatting.

- [ ] **Step 6: Run the focused tile tests and verify they pass**

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src ../.venv-jetson/bin/python -m pytest -q tests/ui/test_imports.py -k 'source_tile'
```

Expected: all selected tile construction, label, connection-state, and S/B/F removal tests pass.

- [ ] **Step 7: Commit the tile implementation**

```bash
git add multiwebcam/src/multiwebcam/ui/views/source_tile.py
git commit -m "fix: keep camera tile connection state explicit"
```

### Task 3: Track real connected cameras in `GridView`

**Files:**
- Modify: `multiwebcam/src/multiwebcam/ui/views/grid_view.py:80-85,1154-1177,1267-1272,1518-1533`

**Interfaces:**
- Consumes: `SourceTile.set_connected()` and the existing error/recovery methods.
- Produces: `GridView.set_source_connected(source_id: int, connected: bool) -> None`; camera counts based only on `_connected_source_ids`; frame delivery that marks a source connected.

- [ ] **Step 1: Add the connected-source set**

Initialize `self._connected_source_ids: set[int] = set()` beside `_errored_source_ids`. When a new source is added, discard its ID from both transient sets before refreshing the status.

- [ ] **Step 2: Add `set_source_connected()` and update aggregation**

Implement:

```python
def set_source_connected(self, source_id: int, connected: bool) -> None:
    """Synchronize one tile and the global camera count with connection state."""
    tile = self._tiles.get(source_id)
    if tile is None:
        return
    if connected:
        self._connected_source_ids.add(source_id)
        self._errored_source_ids.discard(source_id)
        tile.set_focus_enabled(True)
    else:
        self._connected_source_ids.discard(source_id)
    tile.set_connected(connected)
    self._refresh_camera_status()
```

Change `_refresh_camera_status()` to use `len(self._connected_source_ids)` rather than `len(self._tiles) - len(self._errored_source_ids)`.

- [ ] **Step 3: Make errors remove connection state and recovery restore it**

In `set_source_error()`, discard the source ID from `_connected_source_ids` before adding it to `_errored_source_ids`. In `clear_source_error()`, remove the error marker and call `set_source_connected(source_id, True)` so the visual tile and count recover together.

- [ ] **Step 4: Mark sources connected when frames arrive**

In `display_frames()`, after `display_frame(pixmap)` for a known source, call `set_source_connected(source_id, True)`. This also clears a stale error marker if a source has demonstrably resumed producing frames.

- [ ] **Step 5: Run all GridView-focused tests**

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src ../.venv-jetson/bin/python -m pytest -q tests/ui/test_imports.py -k 'grid_view'
```

Expected: construction, camera count, disconnected alert, layout, and frame-update tests pass.

- [ ] **Step 6: Commit the GridView implementation**

```bash
git add multiwebcam/src/multiwebcam/ui/views/grid_view.py
git commit -m "fix: count only connected cameras in grid status"
```

### Task 4: Synchronize coordinator state after startup and hotplug refresh

**Files:**
- Modify: `multiwebcam/src/multiwebcam/ui/coordinator.py:2003-2013,2180-2203`

**Interfaces:**
- Consumes: `CaptureSession.active_device_paths`, `SourceInfo.device_path`, `SourceInfo.error`, `GridView.set_source_connected()`, and existing `set_source_error()`.
- Produces: startup, camera-load, and hotplug paths that never leave a tile falsely online.

- [ ] **Step 1: Sync runtime state after camera-load worker completion**

After `_sync_grid_source_tiles()` in `_on_camera_load_completed()`, call `_sync_grid_runtime_state()` before refreshing presenter lookup. This covers the asynchronous initial scan/start path, where tiles are created before producers are started.

- [ ] **Step 2: Use active session paths for successful connection state**

In `_sync_grid_runtime_state()`, retain the existing error branch. Replace the success branch's `clear_source_error()` call with:

```python
is_active = bool(info.device_path and info.device_path in active_paths)
self._grid_view.set_source_connected(source_id, is_active)
```

Keep the existing resolution and ignore-control synchronization unchanged.

- [ ] **Step 3: Run coordinator and UI regression tests**

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src ../.venv-jetson/bin/python -m pytest -q tests/ui/test_imports.py tests/ui/test_preview_workers.py
```

Expected: all selected tests pass, including camera startup/error and UI import coverage.

- [ ] **Step 4: Commit the coordinator implementation**

```bash
git add multiwebcam/src/multiwebcam/ui/coordinator.py
git commit -m "fix: synchronize camera tiles with active session paths"
```

### Task 5: Verify backend quality behavior, source cleanup, and final appearance

**Files:**
- Inspect: `multiwebcam/src/multiwebcam/ui/views/source_tile.py`
- Inspect: `multiwebcam/src/multiwebcam/ui/views/grid_view.py`
- Inspect: `multiwebcam/src/multiwebcam/ui/coordinator.py`
- Inspect: `multiwebcam/tests/ui/test_imports.py`

**Interfaces:**
- Consumes: completed implementation and existing test environment.
- Produces: verified test results and a post-fix screenshot for the camera tile.

- [ ] **Step 1: Run the complete focused regression set**

```bash
QT_QPA_PLATFORM=offscreen PYTHONPATH=src ../.venv-jetson/bin/python -m pytest -q tests/ui tests/quality/test_metrics.py
```

Expected: all tests pass without modifying test expectations at runtime.

- [ ] **Step 2: Check that only display S/B/F code was removed**

```bash
rg -n 'S--|B--|F--|_sharp_chip|_exposure_chip|_feature_chip|_quality_parts|_compact_quality_summary' src tests
```

Expected: no matches in production or test code. Quality modules and backend summary fields remain intact.

- [ ] **Step 3: Check formatting and the targeted diff**

```bash
git diff --check HEAD~4..HEAD
git diff --stat HEAD~4..HEAD
```

Expected: no whitespace errors; only the approved design/plan and four targeted implementation/test files are represented by the task commits. Existing unrelated worktree changes remain untouched.

- [ ] **Step 4: Capture the post-fix tile screenshot**

Run the offscreen tile capture with the updated code and save `/tmp/source-tile-after.png`; inspect it with the image viewer. The header must not show green “在线” before `set_connected(True)`, and the footer must not contain S/B/F chips.

- [ ] **Step 5: Commit any verification-only correction**

If the focused tests expose an implementation-only mismatch, fix it with a new focused test first, rerun the failing test and the full focused regression set, then commit only the corrected targeted files:

```bash
git add multiwebcam/src/multiwebcam/ui/views/source_tile.py multiwebcam/src/multiwebcam/ui/views/grid_view.py multiwebcam/src/multiwebcam/ui/coordinator.py multiwebcam/tests/ui/test_imports.py
git commit -m "fix: complete camera status verification"
```

