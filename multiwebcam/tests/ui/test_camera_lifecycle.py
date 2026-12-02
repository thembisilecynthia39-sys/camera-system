"""Regressions for USB camera refresh, configuration, and reactivation."""

from __future__ import annotations

import time
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest
from PySide6.QtCore import QThread
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from multiwebcam.pipeline.session import CaptureSession
from multiwebcam.profiles import SourceProfile
from multiwebcam.sources.config import FrameSourceConfig, FrameSourceStatus
from multiwebcam.sources.device import FrameSourceError
from multiwebcam.sources.discovery import FrameSourceOptions, VideoMode
from multiwebcam.sources.frame_packet import FramePacket
from multiwebcam.ui import coordinator as coordinator_module
from multiwebcam.ui.coordinator import CameraLoadResult, CaptureCoordinator, SourceInfo
from multiwebcam.ui.presenters.capture import CapturePresenter


class _SyntheticSource:
    def __init__(self, device_path, config=None):
        self.device_path = device_path
        self._config = config or FrameSourceConfig(resolution=(640, 480))
        self._stop = Event()

    def start(self, cancel_check=None):
        if cancel_check is not None and cancel_check():
            raise InterruptedError("camera startup cancelled")
        self._stop.clear()
        return FrameSourceStatus(
            self.device_path, self._config.resolution, self._config.fps,
            None, "wall_clock", 0,
        )

    def stop(self):
        self._stop.set()

    def __iter__(self):
        index = 0
        width, height = self._config.resolution
        while not self._stop.is_set():
            yield FramePacket(
                device_path=self.device_path,
                device_id=int(self.device_path.rsplit("video", 1)[1]),
                frame_index=index,
                frame_time=time.perf_counter(),
                timestamp_source="wall_clock",
                frame=np.zeros((height, width, 3), dtype=np.uint8),
                fps=float(self._config.fps),
            )
            index += 1
            self._stop.wait(0.01)


def _options(path, bus, speed=480):
    return FrameSourceOptions(
        path=path, model="USB Camera", driver="uvcvideo", bus_info=bus,
        modes=(VideoMode("MJPG", 640, 480, 30), VideoMode("MJPG", 1280, 720, 30)),
        link_speed_mbps=speed,
    )


def _wait_until(condition):
    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if condition():
            return
        time.sleep(0.005)
    assert condition()


@pytest.fixture
def capture(tmp_path, monkeypatch):
    monkeypatch.setattr(CapturePresenter, "_start_detector_initialization", lambda self: None)
    monkeypatch.setattr("multiwebcam.ui.control_worker.query_controls", lambda path: [])
    sources = [_SyntheticSource("/dev/video0"), _SyntheticSource("/dev/video2")]
    session = CaptureSession(sources, enable_monitoring=False)
    session.start()
    coordinator = CaptureCoordinator(tmp_path, capture_only=True)
    coordinator._session = session
    for source_id, source in enumerate(sources):
        profile = SourceProfile.with_defaults(source_id, f"usb-known-{source_id}")
        profile = profile.with_resolution(source._config.resolution)
        coordinator._sources[source_id] = SourceInfo(
            source_id, source.device_path, profile,
            _options(source.device_path, profile.bus_info),
        )
        coordinator._runtime_configs[source_id] = source._config
    presenter = CapturePresenter(session, coordinator.get_source_id_lookup())
    presenter.model_resources_released.connect(coordinator.model_resources_released.emit)
    coordinator._presenter = presenter
    coordinator.create_grid_view()
    _wait_until(lambda: session.producers_healthy)
    try:
        yield coordinator
    finally:
        assert coordinator.stop()
        presenter._mode = "idle"


def test_hotplug_refresh_keeps_focus_view_receiving_frames(capture):
    capture.create_focus_view(0)
    received = []
    capture._presenter.frame_ready.connect(received.append)

    capture._on_camera_load_completed(CameraLoadResult(None, False))
    image = QImage(8, 6, QImage.Format_RGB888)
    image.fill(0)
    capture._presenter._on_preview_images_ready({0: image})

    assert capture._presenter.mode == "focus"
    assert capture._presenter.focused_device_path == "/dev/video0"
    assert len(received) == 1
    _wait_until(lambda: capture.session._producers["/dev/video2"].is_paused)


def test_automatic_refresh_preserves_paused_video(capture):
    capture._presenter.pause_video_transmission()

    capture._on_camera_load_completed(CameraLoadResult(None, False))

    assert capture._presenter.mode == "paused"
    assert not capture._presenter._timer.isActive()
    _wait_until(lambda: capture.session.all_producers_paused)


def test_manual_load_resumes_paused_video(capture):
    capture._presenter.pause_video_transmission()
    capture._manual_camera_load_requested = True

    capture._on_camera_load_completed(CameraLoadResult(None, False))

    assert capture._presenter.mode == "grid"
    assert capture._presenter._timer.isActive()
    assert capture.session.producers_healthy


def test_refresh_returns_to_grid_if_focused_camera_disappears(capture):
    capture.create_focus_view(0)
    capture.session.remove_source("/dev/video0")
    capture.sources[0].device_path = ""
    capture.sources[0].error = "Source not connected"
    views = []
    capture.capture_available.connect(lambda: views.append(capture.create_grid_view()))

    capture._on_camera_load_completed(CameraLoadResult(None, False))

    assert len(views) == 1
    assert capture._presenter.mode == "grid"
    assert capture.get_source_id_lookup() == {"/dev/video2": 1}


def test_hotplug_waits_until_model_view_releases_camera_resources(capture, monkeypatch):
    assert capture.set_model_mode(True)
    _wait_until(lambda: capture._presenter.mode == "model")

    def unexpected_discovery():
        raise AssertionError("Discovery must wait while the model viewer owns resources")

    monkeypatch.setattr(coordinator_module, "_DiscoveryWorker", unexpected_discovery)
    capture._poll_hotplug()

    assert capture._hotplug_pending
    assert capture.session.all_producers_quiesced
    assert capture.set_model_mode(False)
    assert capture._hotplug_timer.isActive()


def test_model_handoff_waits_for_in_progress_camera_load(capture):
    capture._camera_load_worker = QThread()

    assert capture.set_model_mode(True)
    assert capture._presenter.mode == "grid"
    capture._on_camera_load_completed(CameraLoadResult(None, False))

    _wait_until(lambda: capture._presenter.mode == "model")
    assert capture.session.all_producers_quiesced


def test_deferred_refresh_is_consumed_after_model_restore(capture, monkeypatch):
    monkeypatch.setattr(
        coordinator_module, "discover_frame_sources",
        lambda cancel_check=None: [info.options for info in capture.sources.values()],
    )
    capture.set_model_mode(True)
    _wait_until(lambda: capture._presenter.mode == "model")
    capture._poll_hotplug()
    capture.set_model_mode(False)
    capture._poll_hotplug()
    assert capture._hotplug_pending
    _wait_until(lambda: capture._presenter.mode == "grid")

    capture._poll_hotplug()
    _wait_until(lambda: capture._discovery_worker is None and capture._camera_load_worker is None)

    assert not capture._hotplug_pending
    assert capture.session.producers_healthy


def test_config_and_rollback_failure_is_reported_as_unavailable(capture, monkeypatch):
    capture.create_focus_view(0)
    errors = []
    capture._presenter.config_error.connect(errors.append)

    def unavailable(*args, **kwargs):
        raise FrameSourceError("camera disconnected")

    class DisconnectedSource(_SyntheticSource):
        start = unavailable

    monkeypatch.setattr("multiwebcam.pipeline.session.FrameSource", DisconnectedSource)
    monkeypatch.setattr(capture.session.sources[0], "start", unavailable)

    capture._on_apply_config(SimpleNamespace(
        source_id=0, selected_resolution=(1280, 720), selected_framerate=30,
    ))

    assert capture.get_source_id_lookup() == {"/dev/video2": 1}
    assert capture.sources[0].error is not None
    assert "restore" in errors[0]
    assert 0 not in capture._runtime_configs


def test_successful_config_updates_snapshot_resolution_and_fps(capture, monkeypatch):
    capture.create_focus_view(0)
    monkeypatch.setattr("multiwebcam.pipeline.session.FrameSource", _SyntheticSource)

    capture._on_apply_config(SimpleNamespace(
        source_id=0, selected_resolution=(1280, 720), selected_framerate=15,
    ))

    info = capture._snapshot_camera_info(["/dev/video0"])["/dev/video0"]
    assert info.resolution == (1280, 720)
    assert info.fps == 15
    saved = capture._repo.get_by_source_id(0)
    assert saved.resolution == (1280, 720)
    assert saved.capture_fps == 15


def test_focus_shows_runtime_config_for_a_degraded_camera(capture):
    capture.sources[0].profile = capture.sources[0].profile.with_resolution((1280, 720))

    view = capture.create_focus_view(0)

    assert view.selected_resolution == (640, 480)
    assert view.selected_framerate == 30


@pytest.fixture
def usb_hub(capture, monkeypatch):
    monkeypatch.setattr("multiwebcam.pipeline.session.FrameSource", _SyntheticSource)
    monkeypatch.setattr(coordinator_module, "FrameSource", _SyntheticSource)
    buses = [
        "usb-3610000.xhci-1.3",
        "usb-3610000.xhci-2.3.1",
        "usb-3610000.xhci-2.3.2",
        "usb-3610000.xhci-2.3.3",
    ]
    for source_id, bus in enumerate(buses):
        path = f"/dev/video{source_id * 2}"
        profile = SourceProfile.with_defaults(source_id, bus)
        capture._repo.save(profile)
        capture._sources[source_id] = SourceInfo(
            source_id, path, profile, _options(path, bus, 5000 if source_id == 0 else 480),
        )
    usb3_config = FrameSourceConfig(resolution=(1280, 720))
    capture.session.replace_source("/dev/video0", usb3_config)
    capture._runtime_configs[0] = usb3_config
    usb2_config = FrameSourceConfig(resolution=(640, 480))
    capture.session.add_source(_SyntheticSource("/dev/video4", usb2_config))
    capture._runtime_configs[2] = usb2_config
    capture._refresh_presenter_lookup()
    yield capture


def test_rejoining_usb2_keeps_shared_hub_at_480p(usb_hub):
    usb_hub._activate_source_blocking(3)

    assert usb_hub._runtime_configs[3].resolution == (640, 480)
    assert usb_hub._runtime_configs[0].resolution == (1280, 720)
    assert len(usb_hub.session.active_device_paths) == 4
    assert usb_hub._repo.get_by_source_id(3).resolution == (1280, 720)


def test_rejoining_usb3_keeps_720p_with_three_usb2_peers(usb_hub):
    usb_hub.session.add_source(_SyntheticSource("/dev/video6"))
    usb_hub._runtime_configs[3] = FrameSourceConfig(resolution=(640, 480))
    usb_hub.session.remove_source("/dev/video0")
    usb_hub._runtime_configs.pop(0)

    usb_hub._activate_source_blocking(0)

    assert usb_hub._runtime_configs[0].resolution == (1280, 720)
    assert len(usb_hub.session.active_device_paths) == 4


def test_third_usb2_lowers_high_resolution_siblings_before_open(usb_hub, monkeypatch):
    usb3_source = usb_hub.session.sources[0]
    for source_id in (1, 2):
        config = FrameSourceConfig(resolution=(1280, 720))
        usb_hub.session.replace_source(f"/dev/video{source_id * 2}", config)
        usb_hub._runtime_configs[source_id] = config

    class HubLimitedSource(_SyntheticSource):
        def start(self, cancel_check=None):
            if any(usb_hub._runtime_configs[i].resolution != (640, 480) for i in (1, 2)):
                raise FrameSourceError("USB2 siblings still reserve high-resolution bandwidth")
            return super().start(cancel_check)

    monkeypatch.setattr(coordinator_module, "FrameSource", HubLimitedSource)

    usb_hub._activate_source_blocking(3)

    assert {i: usb_hub._runtime_configs[i].resolution for i in (1, 2, 3)} == {
        1: (640, 480), 2: (640, 480), 3: (640, 480),
    }
    assert usb_hub.session.sources[0] is usb3_source
    assert usb_hub._runtime_configs[0].resolution == (1280, 720)
    assert all(usb_hub._repo.get_by_source_id(i).resolution == (1280, 720) for i in range(4))


@pytest.mark.parametrize("outcome", ["fallback", "failure", "cancelled"])
def test_activation_retries_high_resolution_once_with_cancellation(capture, monkeypatch, outcome):
    capture.session.remove_source("/dev/video0")
    capture._runtime_configs.pop(0)
    capture.sources[0].profile = capture.sources[0].profile.with_updates(
        resolution=(1280, 720), capture_fps=15,
    )
    attempts = []
    cancelled = Event()

    class BandwidthLimitedSource(_SyntheticSource):
        def __init__(self, path, config):
            super().__init__(path, config)
            attempts.append(config)

        def start(self, cancel_check=None):
            if self._config.resolution == (1280, 720):
                if outcome == "cancelled":
                    cancelled.set()
                raise FrameSourceError("720p bandwidth exhausted")
            if outcome == "failure":
                raise FrameSourceError("640x480 unavailable")
            return super().start(cancel_check)

    monkeypatch.setattr(coordinator_module, "FrameSource", BandwidthLimitedSource)

    if outcome == "cancelled":
        with pytest.raises(InterruptedError):
            capture._activate_source_blocking(0, cancelled.is_set)
        assert [config.resolution for config in attempts] == [(1280, 720)]
    elif outcome == "failure":
        with pytest.raises(FrameSourceError, match="640x480"):
            capture._activate_source_blocking(0)
        assert [config.resolution for config in attempts] == [(1280, 720), (640, 480)]
    else:
        capture._activate_source_blocking(0)
        assert [config.resolution for config in attempts] == [(1280, 720), (640, 480)]
        assert capture._runtime_configs[0].resolution == (640, 480)
        assert capture._runtime_configs[0].fps == 15
    assert all(config.fps == 15 and config.pixel_format == "mjpeg" for config in attempts)
    assert capture.sources[0].profile.resolution == (1280, 720)
    assert "/dev/video2" in capture.session.active_device_paths


def test_already_low_resolution_activation_has_no_extra_retry(capture, monkeypatch):
    capture.session.remove_source("/dev/video0")
    capture._runtime_configs.pop(0)
    attempts = []

    class UnavailableSource(_SyntheticSource):
        def __init__(self, path, config):
            super().__init__(path, config)
            attempts.append(config)

        def start(self, cancel_check=None):
            raise FrameSourceError("device busy")

    monkeypatch.setattr(coordinator_module, "FrameSource", UnavailableSource)

    with pytest.raises(FrameSourceError, match="device busy"):
        capture._activate_source_blocking(0)

    assert [config.resolution for config in attempts] == [(640, 480)]
