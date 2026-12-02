# Windows 11 Qt Shell Port Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the existing Camera System Qt application launch and close cleanly on Windows 11 x64 without requiring Jetson camera or GPU services.

**Architecture:** Reuse the current application source and add a `windows_port/` launch profile. A new `--no-hardware` composition mode prevents camera-only imports and services from being created, while platform-aware paths and diagnostics keep the shell native to Windows. Linux/Jetson startup remains the default and retains its current behavior.

**Tech Stack:** Python 3.11 x64, PySide6 6.7.3, Qt Widgets, pytest, PowerShell, platformdirs, existing setuptools packages.

## Global Constraints

- Target Windows 11 x64/AMD64; do not target 32-bit `win32`.
- The first milestone only starts and closes the six-page Qt window.
- No camera, V4L2, GStreamer, CUDA, TensorRT, or reconstruction service may be required.
- Preserve Linux/Jetson behavior and do not modify the user’s existing unrelated worktree changes.
- Use the installed Windows PySide6 package; never use the bundled Jetson PyQt5 compatibility shim on Windows.
- Production behavior must have a failing test before its implementation is written.
- The Windows launcher must work from any current directory by resolving the repository root from the script location.

---

### Task 1: Add failing tests for the Windows shell contract

**Files:**
- Create: `tests/app_shell/test_windows_port.py`
- Modify: none

**Interfaces:**
- Consumes: `camera_system_app.main.build_parser`, `camera_system_app.bootstrap.build_context`, `camera_system_app.application.diagnostics.DiagnosticService`, and the filesystem.
- Produces: executable regression tests for `--no-hardware`, Windows path selection, Windows diagnostics, and the Windows launch assets.

- [ ] **Step 1: Write the failing tests**

Create tests with these behaviors:

```python
from pathlib import Path
from types import SimpleNamespace

from camera_system_app.application import diagnostics as diagnostics_module
from camera_system_app.application.diagnostics import DiagnosticService
from camera_system_app.domain.diagnostics import DiagnosticStatus
from camera_system_app.infrastructure.paths import AppPaths
from camera_system_app.main import build_parser


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_parser_exposes_no_hardware_mode():
    args = build_parser().parse_args(["--no-hardware"])
    assert args.no_hardware is True


def test_windows_paths_use_native_user_directories(tmp_path):
    paths = AppPaths.discover(
        project_root=str(PROJECT_ROOT),
        environment={
            "OS": "Windows_NT",
            "APPDATA": str(tmp_path / "roaming"),
            "LOCALAPPDATA": str(tmp_path / "local"),
            "USERPROFILE": str(tmp_path / "profile"),
        },
    )

    assert paths.config_dir == tmp_path / "roaming" / "camera-system"
    assert paths.data_dir == tmp_path / "local" / "camera-system"
    assert paths.state_dir == tmp_path / "local" / "camera-system"
    assert paths.cache_dir == tmp_path / "local" / "camera-system" / "cache"


def test_windows_graphics_diagnostic_checks_opengl32(monkeypatch):
    service = DiagnosticService(SimpleNamespace(), SimpleNamespace())
    monkeypatch.setattr(
        diagnostics_module.ctypes.util,
        "find_library",
        lambda name: "opengl32" if name == "opengl32" else None,
    )

    check = service._graphics_check(platform_name="Windows")
    assert check.status is DiagnosticStatus.PASS
    assert "opengl32" in check.detail
    assert "EGL" not in check.detail


def test_windows_camera_diagnostic_does_not_scan_dev(monkeypatch):
    service = DiagnosticService(SimpleNamespace(), SimpleNamespace())
    monkeypatch.setattr(
        diagnostics_module,
        "Path",
        lambda value: (_ for _ in ()).throw(AssertionError(value)),
    )

    check = service._camera_check(platform_name="Windows")
    assert check.status is DiagnosticStatus.WARNING
    assert "Windows" in check.summary


def test_windows_port_contains_required_launch_files():
    windows_port = PROJECT_ROOT / "windows_port"
    assert (windows_port / "README.md").is_file()
    assert (windows_port / "requirements.txt").is_file()
    assert (windows_port / "install.ps1").is_file()
    assert (windows_port / "run.ps1").is_file()
    assert (windows_port / "smoke_test.ps1").is_file()
```

The test calls use explicit `platform_name` arguments so platform behavior is deterministic on the Linux development host and does not require monkeypatching the global operating system.

- [ ] **Step 2: Run the focused tests to verify they fail**

Run:

```bash
pytest tests/app_shell/test_windows_port.py -q
```

Expected: FAIL because `build_parser` has no `--no-hardware`, diagnostics do not accept `platform_name`, Windows path selection is absent, and `windows_port/` does not exist.

- [ ] **Step 3: Commit the failing tests**

```bash
git add tests/app_shell/test_windows_port.py
git commit -m "test: define Windows Qt shell contract"
```

---

### Task 2: Add the no-hardware Qt composition mode

**Files:**
- Modify: `src/camera_system_app/main.py`
- Modify: `src/camera_system_app/bootstrap.py`
- Modify: `src/camera_system_app/ui/capture_bindings.py`
- Test: `tests/app_shell/test_windows_port.py`
- Test: `tests/app_shell/test_no_hardware_startup.py`

**Interfaces:**
- Consumes: `--no-hardware` from the parser and the existing `run_gui` composition root.
- Produces: `run_gui(..., initialize_hardware: bool = True)` and a normal command-line mode that leaves the capture page unavailable without constructing the capture adapter.

- [ ] **Step 1: Add a focused failing composition test**

Add a subprocess test to `tests/app_shell/test_windows_port.py` that runs the existing offscreen shell with `--no-hardware` and `--smoke-test-ms 100`, using temporary HOME/XDG directories and `PYTHONPATH` set to `str(PROJECT_ROOT / "src")`. Assert exit code 0 and assert the output does not contain a camera-startup failure.

- [ ] **Step 2: Run the focused test to verify it fails**

Run:

```bash
pytest tests/app_shell/test_windows_port.py::test_no_hardware_shell_starts -q
```

Expected: FAIL because `main()` rejects `--no-hardware`.

- [ ] **Step 3: Implement the parser and composition gate**

In `main.py`, add a visible boolean `--no-hardware` argument and pass `initialize_hardware=not args.no_hardware` to `run_gui`.

In `bootstrap.py`:

1. Add `initialize_hardware: bool = True` to `run_gui`.
2. Resolve the real installed PySide6 first on Windows and return without adding the Jetson compatibility-shim path.
3. Remove the top-level runtime imports of `CaptureBindings` and `MultiWebcamCaptureAdapter`; import them only inside the hardware-enabled branch.
4. When hardware is disabled, set the capture page to `CaptureRuntimeStatus.UNAVAILABLE` with a message stating that Windows shell mode intentionally skipped camera initialization.
5. Keep `--smoke-test-ms` behavior unchanged and make it skip hardware regardless of the new flag.

In `capture_bindings.py`, replace the runtime adapter import used only for annotations with a `TYPE_CHECKING` import and an annotation that does not require importing the adapter at module load time.

- [ ] **Step 4: Run focused and existing shell tests**

Run:

```bash
pytest tests/app_shell/test_windows_port.py::test_no_hardware_shell_starts tests/app_shell/test_no_hardware_startup.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit the working composition mode**

```bash
git add src/camera_system_app/main.py src/camera_system_app/bootstrap.py src/camera_system_app/ui/capture_bindings.py tests/app_shell/test_windows_port.py tests/app_shell/test_no_hardware_startup.py
git commit -m "feat: add no-hardware Qt shell mode"
```

---

### Task 3: Make paths and diagnostics platform-aware

**Files:**
- Modify: `src/camera_system_app/infrastructure/paths.py`
- Modify: `src/camera_system_app/application/diagnostics.py`
- Test: `tests/app_shell/test_windows_port.py`
- Test: `tests/app_shell/test_app_shell.py`
- Test: `tests/app_shell/test_diagnostics.py`

**Interfaces:**
- Consumes: existing `AppPaths.discover(environment=...)` test seam and `DiagnosticService`.
- Produces: Windows-native per-user directories and platform-selectable `_graphics_check(platform_name=None)` / `_camera_check(platform_name=None)` behavior without changing Linux defaults.

- [ ] **Step 1: Confirm the path and diagnostic tests are red**

Run:

```bash
pytest tests/app_shell/test_windows_port.py::test_windows_paths_use_native_user_directories tests/app_shell/test_windows_port.py::test_windows_graphics_diagnostic_checks_opengl32 tests/app_shell/test_windows_port.py::test_windows_camera_diagnostic_does_not_scan_dev -q
```

Expected: FAIL because the methods use XDG/Linux paths, search for GL/EGL, and scan `/dev`.

- [ ] **Step 2: Implement Windows path selection**

In `paths.py`, add a small internal helper that receives the already-normalized environment and returns the four user directories. Treat `os.name == "nt"` or `environment["OS"] == "Windows_NT"` as Windows.

Use:

- `APPDATA\\camera-system` for config;
- `LOCALAPPDATA\\camera-system` for data and state;
- `LOCALAPPDATA\\camera-system\\cache` for cache.

If a Windows variable is missing, fall back to `Path.home()`-based directories. Preserve all explicit config/project-root overrides and the existing Linux XDG logic.

- [ ] **Step 3: Implement platform-aware diagnostics**

In `diagnostics.py`:

1. Add an optional `platform_name` parameter to `_graphics_check` and `_camera_check`; default it to `platform.system()`.
2. On Windows, check `ctypes.util.find_library("opengl32")` and report no EGL requirement.
3. On Windows, return a warning explaining that camera initialization is intentionally disabled for the first milestone without inspecting `/dev`.
4. Keep Linux checks exactly as the current behavior.
5. Make the Qt diagnostic accept the installed PySide6 path on Windows and never report the bundled PyQt5 shim as the Windows runtime.
6. Keep the report usable when optional hardware is absent.

- [ ] **Step 4: Run path, diagnostic, and regression tests**

Run:

```bash
pytest tests/app_shell/test_windows_port.py tests/app_shell/test_app_shell.py tests/app_shell/test_diagnostics.py tests/app_shell/test_stability_features.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit the platform-aware shell support**

```bash
git add src/camera_system_app/infrastructure/paths.py src/camera_system_app/application/diagnostics.py tests/app_shell
git commit -m "feat: make Qt shell diagnostics Windows-aware"
```

---

### Task 4: Create the Windows launch profile

**Files:**
- Create: `windows_port/README.md`
- Create: `windows_port/requirements.txt`
- Create: `windows_port/install.ps1`
- Create: `windows_port/run.ps1`
- Create: `windows_port/smoke_test.ps1`
- Test: `tests/app_shell/test_windows_port.py`

**Interfaces:**
- Consumes: the `--no-hardware` command-line contract and the repository root.
- Produces: a self-contained PowerShell setup and launch path for Windows 11 x64.

- [ ] **Step 1: Add failing asset-content assertions**

Extend `test_windows_port_contains_required_launch_files` to assert:

```python
requirements = (windows_port / "requirements.txt").read_text(encoding="utf-8")
assert "PySide6==6.7.3" in requirements
assert "opencv-contrib-python" in requirements
assert "requirements/jetson.txt" not in requirements

run_script = (windows_port / "run.ps1").read_text(encoding="utf-8")
assert "--no-hardware" in run_script
assert "camera_system_app" in run_script
assert "Scripts\\\\python.exe" in run_script
```

- [ ] **Step 2: Run the asset tests to verify they fail**

Run:

```bash
pytest tests/app_shell/test_windows_port.py::test_windows_port_contains_required_launch_files -q
```

Expected: FAIL because `windows_port/` and its files do not exist.

- [ ] **Step 3: Implement the Windows assets**

Create `requirements.txt` with desktop dependencies:

```text
PySide6==6.7.3
numpy
PyOpenGL
meshio>=5
av>=12
pandas>=2.1.4
Pillow>=12.1.0
platformdirs>=4.0.0
rtoml>=0.9.0
pydantic>=2.0,<3
PyYAML>=6.0,<7
requests>=2.22,<3
opencv-contrib-python>=4.8.1
```

Create `install.ps1` that:

1. Resolves `$PSScriptRoot` and its parent repository root.
2. Finds `py -3.11`; if unavailable, exits with a clear message.
3. Creates `windows_port/.venv` if it does not exist.
4. Upgrades pip inside that environment.
5. Installs `windows_port/requirements.txt`.
6. Installs the local root package, Tx_Rx package, and q3dviewer package in editable mode.
7. Exits with each subprocess exit code so failures are visible.

Create `run.ps1` that:

1. Resolves the repository root from `$PSScriptRoot`.
2. Requires `windows_port/.venv/Scripts/python.exe` and tells the user to run `install.ps1` if missing.
3. Sets process-local `PYTHONPATH` entries for `src`, `Tx_Rx`, and `3DGSviewer/q3dviewer` using Windows semicolons.
4. Invokes `python -m camera_system_app --no-hardware --windowed --project-root $repoRoot`.
5. Returns `$LASTEXITCODE`.

Create `smoke_test.ps1` with the same root and Python resolution, invoke `camera_system_app --no-hardware --windowed --smoke-test-ms 1000`, and return the process exit code.

Create `README.md` with Python 3.11 x64 prerequisite, PowerShell execution-policy note, exact install/run/smoke commands, and the explicit first-milestone limitation that camera/GPU/reconstruction features are disabled.

- [ ] **Step 4: Run the asset tests to verify they pass**

Run:

```bash
pytest tests/app_shell/test_windows_port.py::test_windows_port_contains_required_launch_files -q
```

Expected: PASS.

- [ ] **Step 5: Commit the Windows launch profile**

```bash
git add windows_port tests/app_shell/test_windows_port.py
git commit -m "feat: add Windows 11 Qt shell launch profile"
```

---

### Task 5: Run the complete verification suite

**Files:**
- Modify: none unless a test exposes a regression
- Test: all existing tests and Windows shell tests

**Interfaces:**
- Consumes: all implementation tasks.
- Produces: evidence that Linux behavior remains green and that the Windows entry points contain the required runtime contract.

- [ ] **Step 1: Run the complete Python test suite**

Run:

```bash
pytest -q
```

Expected: PASS, with only tests that are already marked or skipped for unavailable hardware/OpenGL remaining skipped.

- [ ] **Step 2: Run syntax and PowerShell asset checks**

Run:

```bash
python -m compileall -q src tests/app_shell
git diff --check HEAD~5..HEAD
```

Expected: no syntax errors and no whitespace errors.

On Windows 11, additionally run:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\\windows_port\\install.ps1
.\\windows_port\\smoke_test.ps1
.\\windows_port\\run.ps1
```

Expected: install succeeds, smoke test exits 0, and `run.ps1` opens the six-page main window without cameras.

- [ ] **Step 3: Verify the final change set**

Run:

```bash
git status --short
git diff --stat HEAD~5..HEAD
```

Confirm the only new implementation artifacts are the Windows launch profile, platform-aware shell changes, and their tests; existing unrelated user modifications remain unstaged/uncommitted.

