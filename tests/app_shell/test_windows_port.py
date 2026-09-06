"""Windows 11 no-hardware Qt shell contract tests."""

from __future__ import annotations

import os
import subprocess
import sys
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


def test_windows_opencv_diagnostic_does_not_require_gstreamer(monkeypatch):
    fake_cv2 = SimpleNamespace(
        __version__="4.10.0",
        __file__="C:/venv/Lib/site-packages/cv2/cv2.pyd",
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    service = DiagnosticService(SimpleNamespace(), SimpleNamespace())

    check = service._opencv_check(platform_name="Windows")

    assert check.status is DiagnosticStatus.PASS
    assert "Windows" in check.summary
    assert "GStreamer" not in check.summary


def test_windows_shell_can_import_adapters_without_multiwebcam_source(tmp_path):
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        str(path)
        for path in (
            PROJECT_ROOT / "src",
            PROJECT_ROOT / "Tx_Rx",
            PROJECT_ROOT / "3DGSviewer" / "q3dviewer",
        )
    )

    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import camera_system_app.infrastructure.adapters as adapters; "
                "assert 'MultiWebcamCaptureAdapter' not in adapters.__dict__"
            ),
        ],
        cwd=str(tmp_path),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=15,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_no_hardware_shell_starts(tmp_path):
    environment = os.environ.copy()
    environment.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "QT_QPA_PLATFORM": "offscreen",
            "PYTHONPATH": str(PROJECT_ROOT / "src"),
        }
    )

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "camera_system_app",
            "--no-hardware",
            "--project-root",
            str(PROJECT_ROOT),
            "--windowed",
            "--smoke-test-ms",
            "100",
        ],
        cwd=str(tmp_path),
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=15,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_windows_port_contains_required_launch_files():
    windows_port = PROJECT_ROOT / "windows_port"

    for name in ("README.md", "requirements.txt", "install.ps1", "run.ps1", "smoke_test.ps1"):
        assert (windows_port / name).is_file()

    requirements = (windows_port / "requirements.txt").read_text(encoding="utf-8")
    assert "PySide6==6.7.3" in requirements
    assert "opencv-contrib-python" in requirements
    assert "requirements/jetson.txt" not in requirements

    install_script = (windows_port / "install.ps1").read_text(encoding="utf-8")
    run_script = (windows_port / "run.ps1").read_text(encoding="utf-8")
    assert "--no-hardware" in run_script
    assert "camera_system_app" in run_script
    assert "Scripts\\python.exe" in run_script
    assert "3DGSviewer\\q3dviewer" not in install_script
    assert "3DGSviewer\\q3dviewer" in run_script
    assert "platform.architecture" in install_script
    assert "64bit" in install_script
    assert "Set-Location $repoRoot" in run_script
    smoke_script = (windows_port / "smoke_test.ps1").read_text(encoding="utf-8")
    assert "Set-Location $repoRoot" in smoke_script


def test_windows_ci_runs_the_real_shell_smoke_test():
    workflow = PROJECT_ROOT / ".github" / "workflows" / "windows-qt-shell.yml"

    assert workflow.is_file()
    content = workflow.read_text(encoding="utf-8")
    assert "windows-latest" in content
    assert "architecture: x64" in content
    assert ".\\windows_port\\install.ps1" in content
    assert ".\\windows_port\\smoke_test.ps1" in content
