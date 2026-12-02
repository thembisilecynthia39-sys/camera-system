"""Download, validate, and acknowledge RX evaluation artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Dict, Optional, Set
from urllib.parse import quote

import requests

from tx_rx.config import TxRxConfig
from tx_rx.jetson_client.http_client import endpoint_session, network_timeout
from tx_rx.jetson_client.transfer import (
    TransferError,
    _cancellable_request,
    _check_cancel,
    _require_identity,
    _sha256_file,
    _validate_chunk_headers,
)
from tx_rx.protocol.models import EvaluationAck, EvaluationMetadata, EvaluationMetrics

CancelCheck = Callable[[], bool]
ProgressCallback = Callable[[str], None]

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class EvaluationValidationError(TransferError):
    """The evaluation archive does not satisfy the agreed file contract."""


@dataclass(frozen=True)
class EvaluationDownloadResult:
    """Published local paths and validated metrics for one evaluation artifact."""

    archive_path: Path
    evaluation_dir: Path
    metrics: Dict[str, float]
    file_size: int
    sha256: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "archive_path", Path(self.archive_path).resolve())
        object.__setattr__(self, "evaluation_dir", Path(self.evaluation_dir).resolve())


def get_evaluation_metadata(
    task_id: str,
    capture_id: str,
    config: TxRxConfig,
    session: Optional[Any] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> Optional[EvaluationMetadata]:
    """Return evaluation metadata, or ``None`` when RX has no evaluation artifact."""

    client = endpoint_session(config, session)
    try:
        response = _cancellable_request(
            client,
            "get",
            f"{config.server_url}/result/{quote(task_id, safe='')}/evaluation/metadata",
            config.request_timeout_seconds,
            cancel_check,
        )
        if response.status_code in (404, 409):
            return None
        response.raise_for_status()
        metadata = EvaluationMetadata.model_validate(response.json())
    except (requests.RequestException, ValueError, TypeError) as exc:
        raise TransferError(
            f"cannot obtain evaluation metadata for task {task_id}: {exc}"
        ) from exc
    _require_identity(
        metadata.task_id,
        metadata.capture_id,
        task_id,
        capture_id,
        "evaluation metadata",
    )
    if metadata.file_size > config.max_evaluation_size_bytes:
        raise TransferError(
            "evaluation size {} exceeds configured limit {}".format(
                metadata.file_size,
                config.max_evaluation_size_bytes,
            )
        )
    return metadata


def download_evaluation(
    metadata: EvaluationMetadata,
    config: TxRxConfig,
    session: Optional[Any] = None,
    cancel_check: Optional[CancelCheck] = None,
    progress_callback: Optional[ProgressCallback] = None,
) -> EvaluationDownloadResult:
    """Download, verify, and atomically publish one evaluation artifact."""

    if metadata.file_size > config.max_evaluation_size_bytes:
        raise TransferError(
            "evaluation size {} exceeds configured limit {}".format(
                metadata.file_size,
                config.max_evaluation_size_bytes,
            )
        )
    result_dir, archive_path, evaluation_dir = _evaluation_paths(metadata, config)
    result_dir.mkdir(parents=True, exist_ok=True)

    archive_exists = archive_path.is_file()
    downloaded_part = None
    if archive_exists:
        if archive_path.stat().st_size != metadata.file_size:
            raise TransferError(f"existing evaluation file does not match metadata: {archive_path}")
        if _sha256_file(archive_path) != metadata.sha256:
            raise TransferError(f"existing evaluation file does not match metadata: {archive_path}")
    else:
        downloaded_part = _download_archive(
            metadata,
            config,
            archive_path,
            session=session,
            cancel_check=cancel_check,
            progress_callback=progress_callback,
            publish=False,
        )

    if evaluation_dir.is_dir():
        if downloaded_part is not None:
            raise TransferError(
                "evaluation archive is missing while its extraction already exists: "
                f"{evaluation_dir}"
            )
        metrics = _validate_extracted_evaluation(evaluation_dir)
    else:
        temporary_dir = Path(
            tempfile.mkdtemp(prefix=".evaluation-", dir=str(result_dir))
        )
        try:
            archive_to_validate = downloaded_part or archive_path
            metrics = validate_evaluation_archive(archive_to_validate, temporary_dir)
            if downloaded_part is not None:
                os.replace(str(downloaded_part), str(archive_path))
                _fsync_directory(result_dir)
            os.replace(str(temporary_dir), str(evaluation_dir))
            _fsync_directory(result_dir)
        except Exception:
            shutil.rmtree(temporary_dir, ignore_errors=True)
            raise
    return EvaluationDownloadResult(
        archive_path=archive_path,
        evaluation_dir=evaluation_dir,
        metrics=metrics,
        file_size=metadata.file_size,
        sha256=metadata.sha256,
    )


def acknowledge_evaluation(
    metadata: EvaluationMetadata,
    result: EvaluationDownloadResult,
    config: TxRxConfig,
    session: Optional[Any] = None,
    cancel_check: Optional[CancelCheck] = None,
) -> EvaluationAck:
    """Acknowledge a completely validated and published evaluation ZIP."""

    _check_cancel(cancel_check)
    if not result.archive_path.is_file():
        raise TransferError(f"cannot ACK missing evaluation file: {result.archive_path}")
    if result.archive_path.stat().st_size != metadata.file_size:
        raise TransferError(f"cannot ACK invalid evaluation file: {result.archive_path}")
    if _sha256_file(result.archive_path) != metadata.sha256:
        raise TransferError(f"cannot ACK invalid evaluation file: {result.archive_path}")
    payload = {
        "magic": "GOBJ",
        "version": "1.0",
        "message_type": "evaluation_received",
        "task_id": metadata.task_id,
        "capture_id": metadata.capture_id,
        "filename": metadata.filename,
        "file_size": metadata.file_size,
        "sha256": metadata.sha256,
    }
    client = endpoint_session(config, session)
    try:
        response = _cancellable_request(
            client,
            "post",
            f"{config.server_url}/result/{quote(metadata.task_id, safe='')}/evaluation/ack",
            config.request_timeout_seconds,
            cancel_check,
            json=payload,
            headers={"Idempotency-Key": metadata.task_id + "-evaluation"},
        )
        response.raise_for_status()
        ack = EvaluationAck.model_validate(response.json())
    except (requests.RequestException, ValueError, TypeError) as exc:
        raise TransferError(
            f"cannot ACK evaluation for task {metadata.task_id}: {exc}"
        ) from exc
    _require_identity(
        ack.task_id,
        ack.capture_id,
        metadata.task_id,
        metadata.capture_id,
        "evaluation ACK",
    )
    if ack.message_type != "evaluation_acknowledged":
        raise TransferError(f"unexpected evaluation ACK message_type {ack.message_type!r}")
    return ack


def validate_evaluation_archive(
    archive_path: Path,
    destination: Path,
) -> Dict[str, float]:
    """Validate and extract the exact evaluation archive layout."""

    archive_path = Path(archive_path)
    destination = Path(destination)
    expected: Set[str] = {
        *(f"gt/{index:05d}.png" for index in range(8)),
        *(f"renders/{index:05d}.png" for index in range(8)),
        "results.json",
        "metrics_bar.png",
    }
    if destination.exists():
        if not destination.is_dir() or any(destination.iterdir()):
            raise EvaluationValidationError(
                f"evaluation destination already exists: {destination}"
            )
    try:
        with zipfile.ZipFile(archive_path, "r") as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos]
            _validate_member_names(names, expected)
            for info in infos:
                mode = (info.external_attr >> 16) & 0o170000
                if stat.S_ISLNK(mode):
                    raise EvaluationValidationError(
                        f"evaluation archive contains a symlink: {info.filename}"
                    )
            try:
                metrics_payload = json.loads(
                    archive.read("results.json").decode("utf-8")
                )
                metrics = EvaluationMetrics.model_validate(metrics_payload)
            except (ValueError, TypeError) as exc:
                raise EvaluationValidationError(
                    f"invalid evaluation metrics: {exc}"
                ) from exc
            for name in expected:
                info = archive.getinfo(name)
                if info.is_dir() or info.file_size <= 0:
                    raise EvaluationValidationError(f"evaluation member is empty: {name}")
                if name.endswith(".png"):
                    with archive.open(info, "r") as stream:
                        if stream.read(len(_PNG_SIGNATURE)) != _PNG_SIGNATURE:
                            raise EvaluationValidationError(f"invalid PNG member: {name}")
            destination.mkdir(parents=True, exist_ok=True)
            for name in sorted(expected):
                target = destination / Path(name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name, "r") as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output, length=1024 * 1024)
    except EvaluationValidationError:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    except (OSError, ValueError, TypeError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        shutil.rmtree(destination, ignore_errors=True)
        raise EvaluationValidationError(f"invalid evaluation archive: {exc}") from exc
    return {
        "SSIM": float(metrics.SSIM),
        "PSNR": float(metrics.PSNR),
        "LPIPS": float(metrics.LPIPS),
    }


def _download_archive(
    metadata: EvaluationMetadata,
    config: TxRxConfig,
    archive_path: Path,
    session: Optional[Any],
    cancel_check: Optional[CancelCheck],
    progress_callback: Optional[ProgressCallback],
    publish: bool = True,
) -> Path:
    client = endpoint_session(config, session)
    part_path = archive_path.with_name(archive_path.name + ".part")
    deadline = time.monotonic() + config.download_timeout_seconds
    try:
        with part_path.open("wb") as output:
            for chunk_index in range(metadata.chunk_count):
                _check_cancel(cancel_check)
                if time.monotonic() >= deadline:
                    raise TransferError(
                        f"evaluation download timed out for task {metadata.task_id}"
                    )
                start = chunk_index * metadata.chunk_size
                end = min(start + metadata.chunk_size, metadata.file_size) - 1
                response = client.get(
                    f"{config.server_url}/result/{quote(metadata.task_id, safe='')}/evaluation",
                    headers={
                        "Range": f"bytes={start}-{end}",
                        "If-Range": f'"{metadata.sha256}"',
                    },
                    stream=True,
                    timeout=network_timeout(
                        max(0.1, deadline - time.monotonic()),
                        read_cap=5.0,
                    ),
                )
                try:
                    if response.status_code != 206:
                        raise TransferError(
                            f"evaluation chunk {chunk_index}: expected HTTP 206, got {response.status_code}"
                        )
                    expected_length = end - start + 1
                    _validate_chunk_headers(
                        response.headers,
                        metadata,
                        chunk_index,
                        start,
                        end,
                        expected_length,
                    )
                    if response.headers.get("X-GO-Message-Type") not in (
                        None,
                        "evaluation_result",
                    ):
                        raise TransferError(
                            f"evaluation chunk {chunk_index}: invalid message type"
                        )
                    digest = hashlib.sha256()
                    received = 0
                    for data in response.iter_content(chunk_size=1024 * 1024):
                        _check_cancel(cancel_check)
                        if time.monotonic() >= deadline:
                            raise TransferError(
                                f"evaluation download timed out for task {metadata.task_id}"
                            )
                        if not data:
                            continue
                        received += len(data)
                        if received > expected_length:
                            raise TransferError(
                                f"evaluation chunk {chunk_index}: response exceeds requested range"
                            )
                        digest.update(data)
                        output.write(data)
                    if received != expected_length:
                        raise TransferError(
                            f"evaluation chunk {chunk_index}: received {received} bytes, expected {expected_length}"
                        )
                    if digest.hexdigest() != response.headers["X-GO-Chunk-SHA256"]:
                        raise TransferError(
                            f"evaluation chunk {chunk_index}: SHA-256 mismatch"
                        )
                finally:
                    close = getattr(response, "close", None)
                    if callable(close):
                        close()
                if progress_callback:
                    progress_callback(f"evaluation_download={end + 1}/{metadata.file_size}")
            output.flush()
            os.fsync(output.fileno())
        if part_path.stat().st_size != metadata.file_size:
            raise TransferError(f"evaluation size mismatch for task {metadata.task_id}")
        if _sha256_file(part_path) != metadata.sha256:
            raise TransferError(f"evaluation SHA-256 mismatch for task {metadata.task_id}")
        if publish:
            os.replace(str(part_path), str(archive_path))
            _fsync_directory(archive_path.parent)
        return part_path
    except TransferError:
        raise
    except (OSError, requests.RequestException) as exc:
        raise TransferError(f"evaluation download failed for task {metadata.task_id}: {exc}") from exc


def _fsync_directory(directory: Path) -> None:
    descriptor = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _evaluation_paths(
    metadata: EvaluationMetadata,
    config: TxRxConfig,
):
    if config.result_layout == "capture_flat":
        result_dir = config.result_root
        prefix = metadata.capture_id
        return (
            result_dir,
            result_dir / f"{prefix}{metadata.filename}",
            result_dir / f"{prefix}evaluation",
        )
    result_dir = config.result_root / metadata.capture_id / metadata.task_id
    return result_dir, result_dir / metadata.filename, result_dir / "evaluation"


def _validate_member_names(names, expected: Set[str]) -> None:
    if len(names) != len(set(names)):
        raise EvaluationValidationError("evaluation archive contains duplicate members")
    for name in names:
        path = PurePosixPath(name)
        if (
            not name
            or "\\" in name
            or path.is_absolute()
            or ".." in path.parts
        ):
            raise EvaluationValidationError(f"unsafe evaluation archive member: {name}")
    if set(names) != expected:
        missing = sorted(expected - set(names))
        extra = sorted(set(names) - expected)
        raise EvaluationValidationError(
            f"evaluation archive members mismatch; missing={missing}, extra={extra}"
        )


def _read_validated_metrics(path: Path) -> Dict[str, float]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        metrics = EvaluationMetrics.model_validate(payload)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise EvaluationValidationError(f"invalid evaluation metrics: {exc}") from exc
    return {
        "SSIM": float(metrics.SSIM),
        "PSNR": float(metrics.PSNR),
        "LPIPS": float(metrics.LPIPS),
    }


def _validate_extracted_evaluation(directory: Path) -> Dict[str, float]:
    """Re-check an already published extraction before exposing it to Qt."""

    expected: Set[str] = {
        *(f"gt/{index:05d}.png" for index in range(8)),
        *(f"renders/{index:05d}.png" for index in range(8)),
        "results.json",
        "metrics_bar.png",
    }
    actual: Set[str] = set()
    try:
        for path in directory.rglob("*"):
            if path.is_symlink():
                raise EvaluationValidationError(
                    f"published evaluation contains a symlink: {path}"
                )
            if path.is_file():
                actual.add(path.relative_to(directory).as_posix())
        if actual != expected:
            raise EvaluationValidationError(
                "published evaluation members mismatch; missing={}, extra={}".format(
                    sorted(expected - actual),
                    sorted(actual - expected),
                )
            )
        metrics = _read_validated_metrics(directory / "results.json")
        for name in expected:
            if not name.endswith(".png"):
                continue
            path = directory / name
            with path.open("rb") as stream:
                signature = stream.read(len(_PNG_SIGNATURE))
            if path.stat().st_size <= 0 or signature != _PNG_SIGNATURE:
                raise EvaluationValidationError(f"invalid published PNG member: {name}")
        return metrics
    except EvaluationValidationError:
        raise
    except (OSError, ValueError, TypeError) as exc:
        raise EvaluationValidationError(
            f"invalid published evaluation directory: {exc}"
        ) from exc


__all__ = [
    "EvaluationDownloadResult",
    "EvaluationValidationError",
    "acknowledge_evaluation",
    "download_evaluation",
    "get_evaluation_metadata",
    "validate_evaluation_archive",
]
