import json
import hashlib
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tx_rx.config import TxRxConfig
from tx_rx.jetson_client.evaluation import (
    EvaluationValidationError,
    acknowledge_evaluation,
    download_evaluation,
    get_evaluation_metadata,
    validate_evaluation_archive,
)
from tx_rx.protocol.models import EvaluationMetadata


PNG = b"\x89PNG\r\n\x1a\n" + b"test-png"


def _write_archive(path: Path, *, members=None, metrics=None):
    members = members or {}
    metrics = metrics or {"SSIM": 0.91, "PSNR": 24.1, "LPIPS": 0.12}
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for index in range(8):
            archive.writestr(
                f"gt/{index:05d}.png",
                members.get(f"gt/{index:05d}.png", PNG),
            )
            archive.writestr(
                f"renders/{index:05d}.png",
                members.get(f"renders/{index:05d}.png", PNG),
            )
        archive.writestr("results.json", json.dumps(metrics))
        archive.writestr("metrics_bar.png", members.get("metrics_bar.png", PNG))


def test_validate_evaluation_archive_extracts_metrics_and_images(tmp_path):
    archive_path = tmp_path / "evaluation.zip"
    destination = tmp_path / "evaluation"
    _write_archive(archive_path)

    metrics = validate_evaluation_archive(archive_path, destination)

    assert metrics == {"SSIM": 0.91, "PSNR": 24.1, "LPIPS": 0.12}
    assert (destination / "gt/00000.png").read_bytes() == PNG
    assert (destination / "renders/00007.png").read_bytes() == PNG
    assert (destination / "metrics_bar.png").read_bytes() == PNG


@pytest.mark.parametrize(
    "mutator, message",
    [
        (lambda path: _write_archive(path, metrics={"PSNR": 24.1, "LPIPS": 0.12}), "metrics"),
        (lambda path: _write_archive(path, members={"metrics_bar.png": b"not-png"}), "PNG"),
    ],
)
def test_validate_evaluation_archive_rejects_invalid_contents(
    tmp_path, mutator, message
):
    archive_path = tmp_path / "evaluation.zip"
    destination = tmp_path / "evaluation"
    mutator(archive_path)

    with pytest.raises(EvaluationValidationError, match=message):
        validate_evaluation_archive(archive_path, destination)


def test_validate_evaluation_archive_rejects_path_traversal(tmp_path):
    archive_path = tmp_path / "evaluation.zip"
    destination = tmp_path / "evaluation"
    _write_archive(archive_path)
    with zipfile.ZipFile(archive_path, "a") as archive:
        archive.writestr("../outside.txt", b"unsafe")

    with pytest.raises(EvaluationValidationError, match="unsafe"):
        validate_evaluation_archive(archive_path, destination)


class _EvaluationState:
    task_id = "task-" + "1" * 64
    capture_id = "capture_001"
    archive = b""
    chunk_size = 17
    unavailable = False
    bad_capture_id = False
    ack_payload = None
    ranges = []


def _evaluation_handler(state):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, payload, status=200):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path.endswith("/evaluation/metadata"):
                if state.unavailable:
                    return self._json({"error": "evaluation unavailable"}, 404)
                digest = hashlib.sha256(state.archive).hexdigest()
                return self._json(
                    {
                        "magic": "GOBJ",
                        "version": "1.0",
                        "message_type": "evaluation_result",
                        "task_id": state.task_id,
                        "capture_id": (
                            "wrong" if state.bad_capture_id else state.capture_id
                        ),
                        "filename": "evaluation.zip",
                        "file_size": len(state.archive),
                        "sha256": digest,
                        "chunk_size": state.chunk_size,
                        "chunk_count": (len(state.archive) + state.chunk_size - 1)
                        // state.chunk_size,
                        "gt_count": 8,
                        "render_count": 8,
                        "metrics_filename": "results.json",
                        "metrics_chart_filename": "metrics_bar.png",
                        "metrics": {"SSIM": 0.91, "PSNR": 24.1, "LPIPS": 0.12},
                    }
                )
            if self.path.endswith("/evaluation"):
                raw_range = self.headers["Range"]
                state.ranges.append(raw_range)
                start, end = map(int, raw_range[len("bytes=") :].split("-"))
                body = state.archive[start : end + 1]
                digest = hashlib.sha256(state.archive).hexdigest()
                self.send_response(206)
                self.send_header(
                    "Content-Range",
                    f"bytes {start}-{end}/{len(state.archive)}",
                )
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-GO-Message-Type", "evaluation_result")
                self.send_header("X-GO-Task-ID", state.task_id)
                self.send_header("X-GO-Capture-ID", state.capture_id)
                self.send_header("X-GO-Chunk-Index", str(start // state.chunk_size))
                self.send_header(
                    "X-GO-Chunk-Count",
                    str((len(state.archive) + state.chunk_size - 1) // state.chunk_size),
                )
                self.send_header("X-GO-File-Size", str(len(state.archive)))
                self.send_header("X-GO-SHA256", digest)
                self.send_header("X-GO-Chunk-SHA256", hashlib.sha256(body).hexdigest())
                self.end_headers()
                self.wfile.write(body)
                return
            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            state.ack_payload = json.loads(self.rfile.read(length) or b"{}")
            return self._json(
                {
                    "message_type": "evaluation_acknowledged",
                    "task_id": state.task_id,
                    "capture_id": state.capture_id,
                }
            )

    return Handler


@pytest.fixture
def evaluation_server(tmp_path):
    state = _EvaluationState()
    archive_path = tmp_path / "source-evaluation.zip"
    _write_archive(archive_path)
    state.archive = archive_path.read_bytes()
    state.ranges = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _evaluation_handler(state))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def _evaluation_config(tmp_path, server_url):
    return TxRxConfig(
        schema_version="1.0",
        staging_root=tmp_path / "staging",
        server_url=server_url,
        result_root=tmp_path / "results",
        request_timeout_seconds=2,
        download_timeout_seconds=2,
        max_evaluation_size_bytes=1024 * 1024,
    )


def test_evaluation_metadata_download_and_ack(evaluation_server, tmp_path):
    state, url = evaluation_server
    config = _evaluation_config(tmp_path, url)

    metadata = get_evaluation_metadata(
        state.task_id,
        state.capture_id,
        config,
    )
    assert metadata is not None
    result = download_evaluation(metadata, config)
    ack = acknowledge_evaluation(metadata, result, config)

    assert result.archive_path.read_bytes() == state.archive
    assert result.metrics["PSNR"] == pytest.approx(24.1)
    assert (result.evaluation_dir / "gt/00007.png").is_file()
    assert ack.message_type == "evaluation_acknowledged"
    assert state.ack_payload["filename"] == "evaluation.zip"
    assert len(state.ranges) > 1


def test_evaluation_metadata_404_is_optional(evaluation_server, tmp_path):
    state, url = evaluation_server
    state.unavailable = True

    assert (
        get_evaluation_metadata(
            state.task_id,
            state.capture_id,
            _evaluation_config(tmp_path, url),
        )
        is None
    )


def test_invalid_evaluation_archive_is_not_published(evaluation_server, tmp_path):
    state, url = evaluation_server
    state.archive = b"not a zip archive"
    config = _evaluation_config(tmp_path, url)

    metadata = get_evaluation_metadata(state.task_id, state.capture_id, config)
    with pytest.raises(EvaluationValidationError):
        download_evaluation(metadata, config)

    result_dir = config.result_root / state.capture_id / state.task_id
    assert not (result_dir / "evaluation.zip").exists()
    assert (result_dir / "evaluation.zip.part").exists()
