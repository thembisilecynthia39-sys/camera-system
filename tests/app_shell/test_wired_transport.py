"""The desktop workflow preserves task identity across wired/original aliases."""

import json
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from camera_system_app.application.reconstruction_service import ReconstructionWorkflow
from camera_system_app.config.settings import SettingsManager
from camera_system_app.domain import ReconstructionJob, ReconstructionState
from camera_system_app.infrastructure.paths import AppPaths
from camera_system_app.infrastructure.reconstruction_repository import ReconstructionJobRepository
from camera_system_app.ui.pages.settings import SettingsPage
from Tx_Rx.tests.test_http_protocol import _handler, wsl_server
from Tx_Rx.tests.test_wired_upload import package_at


ROOT = Path(__file__).resolve().parents[2]


def manager_at(tmp_path):
    paths = AppPaths.discover(project_root=str(ROOT), config_file=str(tmp_path / "settings.json"))
    return SettingsManager(paths)


def test_settings_round_trip_wired_options_and_preserve_original(tmp_path, qapp):
    manager = manager_at(tmp_path)
    original = "http://10.150.14.62:8000"
    settings = manager.save({"wsl_service_url": original})
    page = SettingsPage(settings, str(manager.paths.config_file))
    try:
        page._wired_service_url.setText("http://192.168.77.2:8000")
        page._health_path.setText("")
        page._upload_path.setText("/api/photos")
        page._upload_deduplication_confirmed.setChecked(True)
        saved = manager.save(page.values())
        loaded = manager.load()
        assert loaded == saved
        assert loaded.wsl_service_url == original
        assert loaded.wired_service_url == "http://192.168.77.2:8000"
        assert "fallback_enabled" not in page.values()
        assert loaded.health_path == ""
        assert loaded.upload_path == "/api/photos"
        assert loaded.upload_deduplication_confirmed is True
    finally:
        page.close()
        page.deleteLater()
        qapp.processEvents()


@pytest.mark.parametrize("old_address", [False, True])
def test_workflow_manual_line_switch_preserves_task_and_receipt(wsl_server, tmp_path, old_address):
    state, original = wsl_server
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(state))
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    wired = "http://127.0.0.1:{}".format(server.server_port)
    settings = manager_at(tmp_path).save({
        "wsl_service_url": original, "wired_service_url": wired,
        "transfer_staging_root": str(tmp_path / "staging"),
        "result_root": str(tmp_path / "results"),
        "request_timeout_seconds": 1, "upload_timeout_seconds": 1,
        "status_poll_interval_seconds": 0.01,
    })
    repository = ReconstructionJobRepository(tmp_path / "jobs")
    workflow = ReconstructionWorkflow(ROOT, settings, repository)
    package = package_at(tmp_path / "manual_001")
    job = repository.register(ReconstructionJob(
        job_id="wired-job", capture_id=package.capture_id,
        capture_dir=package.staging_dir, staging_dir=package.staging_dir, transport="wired",
    ))
    state.bad_chunk_hash = True
    try:
        with pytest.raises(Exception, match="SHA-256"):
            workflow.execute(job.job_id)
        receipt = json.loads((package.staging_dir / "upload.json").read_text())
        assert receipt["transport_url"] == wired
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
    state.bad_chunk_hash = False
    if old_address:
        repository.save(repository.get(job.job_id).changed(server_url="http://previous-wifi:8000"))
    workflow.set_transport(job.job_id, "wifi")
    result = workflow.execute(job.job_id)
    saved = repository.get(job.job_id)
    assert result.local_path.read_bytes() == state.ply
    assert saved.state is ReconstructionState.COMPLETED
    assert saved.server_url == original
    assert saved.server_task_id == state.task_id
    assert state.upload_count == 1
    assert state.reconstruct_count == 1
    assert saved.attempts == 2
    assert saved.transport == "wifi"


def test_job_line_choice_is_saved_from_page_and_restored(tmp_path, qapp):
    from camera_system_app.ui.main_window import MainWindow
    from camera_system_app.ui.reconstruction_bindings import ReconstructionBindings

    manager = manager_at(tmp_path)
    settings = manager.save({"wsl_service_url": "http://wifi:8000",
                             "wired_service_url": "http://wired:8000"})
    repository = ReconstructionJobRepository(tmp_path / "jobs")
    workflow = ReconstructionWorkflow(ROOT, settings, repository)
    package = package_at(tmp_path / "manual_001")
    job = repository.register(ReconstructionJob(job_id="choice", capture_id=package.capture_id,
        capture_dir=package.staging_dir, staging_dir=package.staging_dir))
    window = MainWindow(manager.paths, settings)
    bindings = ReconstructionBindings(window, workflow, manager, window)
    try:
        bindings.select_job(job.job_id)
        page = window.transfer_page
        page._transport_selector.setCurrentIndex(page._transport_selector.findData("wired"))
        assert repository.get(job.job_id).transport == "wired"
        assert page._endpoint.text() == "服务地址：http://wired:8000"
        bindings.select_job(job.job_id)
        assert page._transport_selector.currentData() == "wired"
        page.set_job(repository.get(job.job_id).changed(state=ReconstructionState.UPLOADING))
        assert not page._transport_selector.isEnabled()
    finally:
        window.close()
        window.deleteLater()
        qapp.processEvents()


def test_running_job_cannot_change_line(tmp_path):
    manager = manager_at(tmp_path)
    repository = ReconstructionJobRepository(tmp_path / "jobs")
    workflow = ReconstructionWorkflow(ROOT, manager.defaults(), repository)
    repository.register(ReconstructionJob(job_id="running", capture_id="running",
        capture_dir=tmp_path, state=ReconstructionState.UPLOADING))
    with pytest.raises(Exception, match="进行中"):
        workflow.set_transport("running", "wired")
    assert repository.get("running").transport == "wifi"


@pytest.mark.parametrize("remote_matches", [False, True])
def test_old_address_receipt_is_checked_without_resending_photos(wsl_server, tmp_path, remote_matches):
    from tx_rx.config import TxRxConfig
    from tx_rx.jetson_client.uploader import TaskUploadError, upload_task_package

    state, url = wsl_server
    package = package_at(tmp_path / "manual_001")
    config = TxRxConfig(schema_version="1.0", staging_root=tmp_path / "staging", server_url=url)
    first = upload_task_package(package, config)
    path = package.staging_dir / "upload.json"
    payload = json.loads(path.read_text())
    payload["server_url"] = "http://previous-wifi:8000"
    path.write_text(json.dumps(payload))
    state.bad_task_id = not remote_matches
    if remote_matches:
        assert upload_task_package(package, config).task_id == first.task_id
    else:
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
    assert state.upload_count == 1
    assert (package.images_dir / "0.jpg").read_bytes() == b"photo-0"


@pytest.mark.parametrize("transport", ["wifi", "wired"])
def test_staged_transfer_honors_per_task_transport_override(wsl_server, tmp_path, transport):
    from tx_rx.jetson_client.uploader import upload_staged_task

    state, url = wsl_server
    package = package_at(tmp_path / "manual_001")
    config = tmp_path / "config.yaml"
    import yaml
    config.write_text(yaml.safe_dump({
        "schema_version": "1.0", "staging_root": str(tmp_path / "staging"),
        "server_url": url if transport == "wifi" else "http://127.0.0.1:1",
        "wired_server_url": url if transport == "wired" else "http://127.0.0.1:1",
        "transport": "wired" if transport == "wifi" else "wifi",
    }))
    result = upload_staged_task(package.staging_dir, config, transport=transport)
    assert result.task_id == state.task_id
    assert state.upload_count == 1
    assert state.reconstruct_count == 1
