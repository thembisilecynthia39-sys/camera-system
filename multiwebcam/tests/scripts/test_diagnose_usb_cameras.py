from __future__ import annotations

import sys
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.diagnostics.diagnose_usb_cameras import build_probe_command  # noqa: E402


def test_probe_commands_resolve_from_multiwebcam_project_root():
    command = build_probe_command(
        "probe_four_camera_pipeline.py",
        ["/dev/video1"],
        640,
        480,
        30,
        1.0,
    )

    assert command[1] == "scripts/diagnostics/probe_four_camera_pipeline.py"
