"""Exercise source replacement through real readers with synthetic USB handles."""

from __future__ import annotations

import time
from collections import defaultdict

import cv2
import numpy as np
import pytest

from multiwebcam.pipeline.session import CaptureSession, CaptureSessionError
from multiwebcam.sources.config import FrameSourceConfig
from multiwebcam.sources.device import FrameSource, FrameSourceError


def _wait_until(condition):
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.005)
    assert condition()


@pytest.fixture
def capture(monkeypatch):
    handles = defaultdict(list)
    failed_opens = set()

    class CaptureHandle:
        def __init__(self, opened):
            self.opened = opened
            self.released = False
            self.width = 640
            self.height = 480

        def isOpened(self):
            return self.opened and not self.released

        def set(self, prop, value):
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                self.width = int(value)
            elif prop == cv2.CAP_PROP_FRAME_HEIGHT:
                self.height = int(value)
            return True

        def read(self):
            time.sleep(0.002)
            if not self.isOpened():
                return False, None
            return True, np.zeros((self.height, self.width, 3), dtype=np.uint8)

        def release(self):
            self.released = True

    def open_capture(path, backend):
        assert backend == cv2.CAP_V4L2
        ordinal = len(handles[path]) + 1
        handle = CaptureHandle((path, ordinal) not in failed_opens)
        handles[path].append(handle)
        return handle

    monkeypatch.setattr("multiwebcam.sources.device.cv2.VideoCapture", open_capture)
    config = FrameSourceConfig(resolution=(640, 480), warmup_frames=1)
    session = CaptureSession(
        [FrameSource("/dev/video0", config), FrameSource("/dev/video2", config)],
        enable_monitoring=False,
    )
    session.start()
    _wait_until(lambda: session.producers_healthy)
    try:
        yield session, handles, failed_opens
    finally:
        assert session.stop()
        assert all(handle.released for group in handles.values() for handle in group)


def test_failed_config_restores_old_stream_without_restarting_peer(capture):
    session, handles, failed_opens = capture
    failed_opens.add(("/dev/video0", 2))
    old_source = session.sources[0]

    with pytest.raises(FrameSourceError, match="Cannot open"):
        session.replace_source("/dev/video0", FrameSourceConfig(resolution=(1280, 720)))

    _wait_until(lambda: session.producers_healthy)
    session.get_latest_frames()
    _wait_until(lambda: session.get_latest_frames()["/dev/video0"] is not None)
    assert session.sources[0] is old_source
    assert old_source._config.resolution == (640, 480)
    assert old_source.is_running
    assert handles["/dev/video0"][1].released
    assert len(handles["/dev/video2"]) == 1
    assert not handles["/dev/video2"][0].released


def test_failed_config_restores_paused_reader_without_resuming_it(capture):
    session, _, failed_opens = capture
    failed_opens.add(("/dev/video0", 2))
    session.pause_producer("/dev/video0")
    _wait_until(lambda: session._producers["/dev/video0"].is_paused)

    with pytest.raises(FrameSourceError):
        session.replace_source("/dev/video0", FrameSourceConfig(resolution=(1280, 720)))

    _wait_until(lambda: session._producers["/dev/video0"].is_paused)
    assert session.sources[0].is_running


def test_failed_rollback_removes_inactive_reader_and_allows_later_retry(capture):
    session, _, failed_opens = capture
    failed_opens.update({("/dev/video0", 2), ("/dev/video0", 3)})

    with pytest.raises(CaptureSessionError, match="restore"):
        session.replace_source("/dev/video0", FrameSourceConfig(resolution=(1280, 720)))

    assert session.active_device_paths == ["/dev/video2"]
    assert "restore" in session.startup_errors["/dev/video0"]
    assert session.producers_healthy
    session.add_source(FrameSource("/dev/video0", FrameSourceConfig(warmup_frames=1)))
    _wait_until(lambda: session.producers_healthy)
    assert set(session.active_device_paths) == {"/dev/video0", "/dev/video2"}
    assert session.startup_errors == {}


def test_successful_config_replacement_delivers_new_resolution(capture):
    session, handles, _ = capture

    status = session.replace_source(
        "/dev/video0", FrameSourceConfig(resolution=(1280, 720), warmup_frames=1),
    )

    packets = []

    def new_frame_arrived():
        packet = session.get_latest_frames()["/dev/video0"]
        if packet is not None:
            packets.append(packet)
        return bool(packets)

    _wait_until(new_frame_arrived)
    assert status.resolution == (1280, 720)
    assert packets[0].frame.shape == (720, 1280, 3)
    assert handles["/dev/video0"][0].released
    assert len(handles["/dev/video2"]) == 1


def test_successful_replacement_keeps_paused_source_paused(capture):
    session, _, _ = capture
    session.pause_producer("/dev/video0")
    _wait_until(lambda: session._producers["/dev/video0"].is_paused)

    session.replace_source("/dev/video0", FrameSourceConfig(resolution=(1280, 720)))

    _wait_until(lambda: session._producers["/dev/video0"].is_paused)
    assert session.sources[0].is_running
