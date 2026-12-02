"""Real HTTP checks for wired preference, recovery and uncertain delivery."""

import cgi
import io
import json
import socket
import threading
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from tx_rx.config import TxRxConfig
from tx_rx.jetson_client.task_manifest import prepare_manual_task
from tx_rx.jetson_client.uploader import (
    TaskUploadError, check_health, upload_task_package,
)


@contextmanager
def receiver(state=None):
    state = state or SimpleNamespace(tasks={}, uploads=[], reconstructs=[])
    link = SimpleNamespace(health=200, healthy_body=True, drop=False, upload_status=200,
                           upload_path="/upload", health_path="/health", calls=[])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respond(self, payload, status=200):
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            link.calls.append(("GET", self.path))
            if self.path != link.health_path:
                return self.respond({}, 404)
            self.respond({"status": "ok" if link.healthy_body else "error"}, link.health)

        def do_POST(self):
            link.calls.append(("POST", self.path))
            if self.path != link.upload_path:
                return self.respond({}, 404)
            form = cgi.FieldStorage(fp=self.rfile, headers=self.headers, environ={
                "REQUEST_METHOD": "POST", "CONTENT_TYPE": self.headers["Content-Type"],
            })
            content = form["file"].file.read()
            checksum = form.getvalue("checksum")
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                manifest = json.loads(archive.read("task.json"))
                assert archive.read("images/0.jpg") == b"photo-0"
            state.uploads.append((checksum, content))
            duplicate = checksum in state.tasks
            task_id = state.tasks.setdefault(checksum, "task-" + checksum)
            if link.drop:
                link.drop = False
                self.connection.shutdown(socket.SHUT_RDWR)
                self.connection.close()
                return
            self.respond({
                "message_type": "upload_received", "task_id": task_id,
                "capture_id": manifest["capture_id"], "status": "ready",
                "duplicate": duplicate,
            }, link.upload_status)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
    thread.start()
    try:
        yield state, link, "http://127.0.0.1:{}".format(server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def package_at(path):
    images = path / "images"
    images.mkdir(parents=True)
    for index in range(8):
        (images / "{}.jpg".format(index)).write_bytes("photo-{}".format(index).encode())
    return prepare_manual_task(path)


def config_at(tmp_path, original, wired, transport="wifi", **extra):
    return TxRxConfig(schema_version="1.0", staging_root=tmp_path / "staging",
                      server_url=original, wired_server_url=wired, transport=transport,
                      request_timeout_seconds=1, upload_timeout_seconds=1, **extra)


@pytest.mark.parametrize("transport", ["wifi", "wired"])
@pytest.mark.parametrize("progress", [False, True])
def test_only_manually_selected_line_receives_complete_photos(tmp_path, transport, progress):
    with receiver() as (wifi, wifi_link, wifi_url), receiver() as (wired, wired_link, wired_url):
        config = config_at(tmp_path, wifi_url, wired_url, transport=transport)
        package = package_at(tmp_path / "capture")
        result = upload_task_package(package, config,
                                     progress_callback=(lambda *_: None) if progress else None)
        selected, idle = (wifi, wired) if transport == "wifi" else (wired, wifi)
        idle_link = wired_link if transport == "wifi" else wifi_link
        assert len(selected.uploads) == 1
        assert idle.uploads == []
        assert idle_link.calls == []
        assert result.task_id == "task-" + package.checksum
        receipt = json.loads((package.staging_dir / "upload.json").read_text())
        assert receipt["server_url"] == wifi_url
        assert receipt["transport_url"] == (wifi_url if transport == "wifi" else wired_url)


@pytest.mark.parametrize("transport", ["wifi", "wired"])
def test_selected_connection_failure_never_switches_line_even_with_legacy_flag(tmp_path, transport):
    with receiver() as (idle, link, healthy_url):
        config = config_at(tmp_path,
            "http://127.0.0.1:1" if transport == "wifi" else healthy_url,
            healthy_url if transport == "wifi" else "http://127.0.0.1:1",
            transport=transport, health_path="", fallback_enabled=True)
        package = package_at(tmp_path / "capture")
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
        assert idle.uploads == []
        assert link.calls == []
        assert not (package.staging_dir / "upload-pending.json").exists()
        assert (package.images_dir / "0.jpg").read_bytes() == b"photo-0"


@pytest.mark.parametrize("healthy_body", [False, True])
def test_selected_service_failure_and_recovery_stay_on_same_line(tmp_path, healthy_body):
    with receiver() as (wifi, idle_link, wifi_url), receiver() as (wired, link, wired_url):
        config = config_at(tmp_path, wifi_url, wired_url, transport="wired")
        package = package_at(tmp_path / "capture")
        link.health = 503 if healthy_body else 200
        link.healthy_body = healthy_body
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
        assert wifi.uploads == []
        assert idle_link.calls == []
        assert wired.uploads == []
        link.health, link.healthy_body = 200, True
        upload_task_package(package, config)
        assert len(wired.uploads) == 1
        assert wifi.uploads == []


def test_user_can_switch_line_after_definitely_unsent_failure(tmp_path):
    with receiver() as (wifi, _, wifi_url):
        config = config_at(tmp_path, wifi_url, "http://127.0.0.1:1",
                           transport="wired", health_path="")
        package = package_at(tmp_path / "capture")
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
        selected_wifi = config.model_copy(update={"transport": "wifi"})
        upload_task_package(package, selected_wifi)
        assert len(wifi.uploads) == 1


def test_rx_without_health_uses_actual_configured_upload(tmp_path):
    with receiver() as (state, link, url):
        link.upload_path = "/api/photos"
        config = config_at(tmp_path, "http://127.0.0.1:1", url, transport="wired",
                           health_path="", upload_path="/api/photos")
        check_health(config)
        upload_task_package(package_at(tmp_path / "capture"), config)
        assert link.calls == [("POST", "/api/photos")]
        assert len(state.uploads) == 1


def test_lost_response_blocks_manual_switch_without_confirmed_dedup(tmp_path):
    with receiver() as (wifi, _, wifi_url), receiver() as (wired, link, wired_url):
        link.drop = True
        package = package_at(tmp_path / "capture")
        config = config_at(tmp_path, wifi_url, wired_url, transport="wired", health_path="")
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
        assert len(wired.uploads) == 1
        assert wifi.uploads == []
        with pytest.raises(TaskUploadError, match="未确认"):
            upload_task_package(package, config.model_copy(update={"transport": "wifi"}))
        assert wifi.uploads == []
        assert (package.staging_dir / "upload-pending.json").is_file()
        assert (package.images_dir / "0.jpg").read_bytes() == b"photo-0"


def test_confirmed_dedup_allows_manual_retry_but_never_automatic_replay(tmp_path):
    with receiver() as (state, _, wifi_url), receiver(state) as (_, link, wired_url):
        link.drop = True
        package = package_at(tmp_path / "capture")
        config = config_at(tmp_path, wifi_url, wired_url, transport="wired", health_path="",
                           upload_deduplication_confirmed=True)
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
        assert len(state.uploads) == 1
        result = upload_task_package(package, config.model_copy(update={"transport": "wifi"}))
        assert result.duplicate is True
        assert len(state.uploads) == 2
        assert len(state.tasks) == 1
        assert state.uploads[0] == state.uploads[1]
        assert not (package.staging_dir / "upload-pending.json").exists()


def test_manual_switch_reuses_success_receipt_without_resending_photos(tmp_path):
    with receiver() as (state, _, wifi_url), receiver(state) as (_, _, wired_url):
        package = package_at(tmp_path / "capture")
        config = config_at(tmp_path, wifi_url, wired_url, transport="wired")
        first = upload_task_package(package, config)
        result = upload_task_package(package, config.model_copy(update={"transport": "wifi"}))
        assert first.task_id == result.task_id
        assert len(state.uploads) == 1


def test_failed_retry_does_not_erase_earlier_uncertain_delivery(tmp_path):
    package = package_at(tmp_path / "capture")
    with receiver() as (_, link, url):
        link.drop = True
        config = config_at(tmp_path, url, None, health_path="")
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
    confirmed = config.model_copy(update={"upload_deduplication_confirmed": True})
    with pytest.raises(TaskUploadError):
        upload_task_package(package, confirmed)
    assert (package.staging_dir / "upload-pending.json").is_file()


def test_server_error_does_not_switch_line_or_discard_pending(tmp_path):
    with receiver() as (wifi, _, wifi_url), receiver() as (wired, link, wired_url):
        link.upload_status = 503
        config = config_at(tmp_path, wifi_url, wired_url, transport="wired", health_path="")
        package = package_at(tmp_path / "capture")
        with pytest.raises(TaskUploadError):
            upload_task_package(package, config)
        assert len(wired.uploads) == 1
        assert wifi.uploads == []
        assert (package.staging_dir / "upload-pending.json").is_file()
