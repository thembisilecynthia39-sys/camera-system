# Windows 11 Qt Shell Port Design

**Date:** 2026-09-06

**Status:** Approved scope

## Goal

Create a Windows 11 x64 launchable version of the existing Camera System Qt
application. The first milestone only needs to construct, display, and close
the main Qt window on Windows without cameras, CUDA, GStreamer, TensorRT, or a
reconstruction service.

## Context

The repository is a PySide6/Qt Widgets application whose production baseline is
Jetson Orin Nano and Ubuntu. The current startup path eagerly imports the
capture adapter, while the capture subsystem assumes V4L2 paths, `v4l2-ctl`,
sysfs, and Jetson-specific GStreamer. The application also runs diagnostics
during startup, so Linux-only diagnostics must not be treated as Windows
startup requirements.

The existing Linux/Jetson source and scripts must remain usable. The Windows
port will reuse the application source instead of copying the entire project
into a second tree.

## Scope

### Included

- A new `windows_port/` directory under the repository root.
- A Windows-only virtual-environment dependency file.
- PowerShell installation, run, and smoke-test entry points.
- A `--no-hardware` application mode that keeps the main window available but
  does not construct the camera adapter.
- Lazy loading of camera-only modules so the Windows shell does not import the
  Jetson PyQt5 compatibility shim or start camera code.
- Windows-aware application paths and graphics/camera diagnostics.
- Automated tests for argument parsing, Windows path selection, diagnostics,
  and the no-hardware startup path.

### Not included in this milestone

- Native Windows camera enumeration or capture.
- DirectShow/Media Foundation backend implementation.
- Camera controls, hot-plug detection, multi-camera bandwidth planning, or
  recording.
- Windows TensorRT/CUDA support.
- Local 3DGS reconstruction.
- A final installer or PyInstaller executable. The PowerShell launcher is the
  first Windows runtime entry point.

## Chosen approach

Use a Windows launch profile around the existing source tree:

```text
windows_port/
  README.md
  requirements.txt
  install.ps1
  run.ps1
  smoke_test.ps1

src/camera_system_app/       existing application source
Tx_Rx/                       existing protocol package
3DGSviewer/q3dviewer/        existing viewer source, loaded only on demand
```

`install.ps1` creates `windows_port/.venv` with Python 3.11 x64-compatible
desktop dependencies and installs the root, Tx_Rx, and q3dviewer packages in
editable mode. `run.ps1` sets only the source paths needed by the application,
passes the repository root explicitly, and starts:

```text
python -m camera_system_app --no-hardware --windowed --project-root <repo>
```

This is preferable to maintaining a copied Windows source tree. A full
camera-backend port can later use the same directory and launcher without
changing the first milestone's contract.

## Runtime design

### Command-line contract

Add a visible `--no-hardware` flag to `camera_system_app`. It means that the
GUI shell starts with the capture page in an unavailable/waiting state and
does not instantiate `MultiWebcamCaptureAdapter` or `CaptureBindings`.

The existing `--smoke-test-ms` behavior remains unchanged: it still starts the
same shell, skips hardware, and closes automatically for automated smoke tests.
The new flag keeps the window open for a normal Windows user.

### Qt loading

On Windows, `_ensure_qt_api()` must use the installed PySide6 package and must
not prepend the Jetson compatibility-shim path before resolving PySide6. The
capture adapter and its binding are imported only in the hardware-enabled
branch. Viewer imports remain lazy and are triggered only when a PLY is opened.

### Paths and diagnostics

`AppPaths.discover()` keeps the current XDG behavior on Linux. When the
environment is Windows, it uses native per-user locations for configuration,
data, state, and cache, with the project root still overridable by
`--project-root` or `CAMERA_SYSTEM_PROJECT_ROOT`.

The graphics diagnostic checks Windows `opengl32` rather than Linux GL/EGL
libraries. The camera diagnostic reports that hardware capture is not part of
the first Windows milestone and does not scan `/dev`. The remaining dependency,
workspace, configuration, and logging checks continue to work.

## Source files

### New files

- `windows_port/README.md`: Windows prerequisites, installation, launch,
  expected limitations, and troubleshooting.
- `windows_port/requirements.txt`: desktop dependencies only; no JetPack,
  CUDA, TensorRT, or Linux system-package assumptions.
- `windows_port/install.ps1`: creates or reuses the Windows virtual
  environment, installs dependencies, and installs local packages.
- `windows_port/run.ps1`: launches the no-hardware Qt shell from any current
  directory.
- `windows_port/smoke_test.ps1`: runs the automatic-close startup check and
  returns the Python exit code.

### Modified files

- `src/camera_system_app/main.py`: expose `--no-hardware` and pass it to the
  GUI composition root.
- `src/camera_system_app/bootstrap.py`: accept the hardware toggle, avoid
  Jetson shim resolution on Windows, and move camera imports into the enabled
  branch.
- `src/camera_system_app/ui/capture_bindings.py`: keep the adapter import for
  type checking only so a no-hardware launch has no runtime camera import.
- `src/camera_system_app/infrastructure/paths.py`: select native Windows user
  directories while preserving Linux behavior and existing explicit overrides.
- `src/camera_system_app/application/diagnostics.py`: make graphics and camera
  checks platform-aware.
- `tests/app_shell/test_windows_port.py`: cover the new public behavior and
  Windows launch assets.

No Jetson shell script, Jetson dependency lock, capture implementation, or
existing user changes will be overwritten.

## Error handling

- Missing Windows Python or an unavailable virtual environment causes
  `install.ps1` to stop with an actionable message.
- Missing optional hardware never prevents the shell from opening.
- A missing desktop dependency remains visible through the existing startup
  exception path and the smoke test's non-zero exit code.
- The no-hardware mode must not silently claim that cameras are ready; the
  capture page and diagnostics show that camera initialization is intentionally
  disabled for this milestone.

## Testing and acceptance

Tests are written before implementation for each new behavior. The Linux test
suite must continue to pass, including the existing offscreen Qt startup test.

The milestone is accepted when:

1. The new unit tests fail for the expected missing-feature reason before the
   implementation exists.
2. The full existing test suite passes after implementation.
3. `windows_port/install.ps1` creates a Windows virtual environment using
   Python 3.11 x64 and installs without the Jetson requirements file.
4. `windows_port/run.ps1` opens the six-page Qt main window on Windows 11 with
   no camera connected.
5. Closing the window exits cleanly and leaves no camera or background capture
   thread running.
6. The Windows diagnostics page does not report `/dev`, V4L2, or missing EGL
   as startup failures.

