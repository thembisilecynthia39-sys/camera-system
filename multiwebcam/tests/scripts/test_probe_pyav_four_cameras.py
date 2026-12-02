from __future__ import annotations

import pytest

from scripts.diagnostics.probe_pyav_four_cameras import iter_device_processes


def test_iter_device_processes_pairs_equal_inputs():
    devices = ["/dev/video1", "/dev/video4"]
    processes = [object(), object()]

    assert list(iter_device_processes(devices, processes)) == list(zip(devices, processes))


def test_iter_device_processes_rejects_mismatched_inputs():
    with pytest.raises(ValueError, match="same length"):
        list(iter_device_processes(["/dev/video1"], []))
