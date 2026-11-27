"""Local and S3-compatible storage adapters for uploads and generated files."""

from __future__ import annotations

import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, ContextManager, Protocol
from uuid import uuid4

from app.core.config import settings

_STORAGE_ROOT = Path(__file__).resolve().parents[2] / ".data"
_CATEGORIES = {"datasets", "reports", "dashboard-exports"}
CHUNK_SIZE = 1024 * 1024


class DatasetUploadTooLargeError(ValueError):
    """Raised when a streamed dataset exceeds the configured upload limit."""


class StorageBackend(Protocol):
    """Operations required by the application storage layer."""

    def save_stream(self, category: str, source: BinaryIO, file_type: str, max_size: int | None) -> tuple[str, int]: ...
    def save_bytes(self, category: str, content: bytes, file_type: str) -> str: ...
    def open_file(self, category: str, location: str) -> BinaryIO: ...
    def exists(self, category: str, location: str) -> bool: ...
    def delete(self, category: str, location: str) -> None: ...
    def local_path(self, category: str, location: str) -> ContextManager[Path]: ...


def _category(value: str) -> str:
    if value not in _CATEGORIES:
        raise ValueError("Unknown storage category.")
    return value


class LocalStorageBackend:
    """Development storage rooted under backend/.data."""

    def __init__(self, root: Path = _STORAGE_ROOT):
        self.root = root.resolve()

    def _path(self, category: str, location: str) -> Path:
        base = (self.root / _category(category)).resolve()
        path = Path(location).resolve()
        if path.parent != base:
            raise ValueError("The stored file path is outside its storage directory.")
        return path

    def save_stream(self, category: str, source: BinaryIO, file_type: str, max_size: int | None) -> tuple[str, int]:
        directory = self.root / _category(category)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{uuid4().hex}.{file_type}"
        total_size = 0
        try:
            with path.open("wb") as destination:
                while chunk := source.read(CHUNK_SIZE):
                    total_size += len(chunk)
                    if max_size is not None and total_size > max_size:
                        raise DatasetUploadTooLargeError
                    destination.write(chunk)
            if total_size == 0:
                raise ValueError("The selected file is empty.")
            return str(path.resolve()), total_size
        except Exception:
            path.unlink(missing_ok=True)
            raise

    def save_bytes(self, category: str, content: bytes, file_type: str) -> str:
        directory = self.root / _category(category)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{uuid4().hex}.{file_type}"
        path.write_bytes(content)
        return str(path.resolve())

    def open_file(self, category: str, location: str) -> BinaryIO:
        return self._path(category, location).open("rb")

    def exists(self, category: str, location: str) -> bool:
        return self._path(category, location).is_file()

    def delete(self, category: str, location: str) -> None:
        self._path(category, location).unlink(missing_ok=True)

    @contextmanager
    def local_path(self, category: str, location: str):
        path = self._path(category, location)
        if not path.is_file():
            raise FileNotFoundError(path.name)
        yield path


class S3StorageBackend:
    """S3-compatible object storage; supports MinIO through a custom endpoint."""

    def __init__(self):
        import boto3
        from botocore.config import Config

        endpoint = settings.minio_endpoint
        if endpoint and "://" not in endpoint:
            endpoint = f"{'https' if settings.minio_secure else 'http'}://{endpoint}"
        self.bucket = settings.minio_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=endpoint or None,
            aws_access_key_id=settings.minio_access_key,
            aws_secret_access_key=settings.minio_secret_key,
            use_ssl=settings.minio_secure,
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def _key(self, category: str, location: str) -> str:
        category = _category(category)
        prefix = f"s3://{self.bucket}/"
        if not location.startswith(prefix):
            raise ValueError("The stored object does not belong to the configured bucket.")
        key = location[len(prefix):]
        if not key.startswith(f"{category}/") or ".." in Path(key).parts:
            raise ValueError("The stored object is outside its storage category.")
        return key

    def save_stream(self, category: str, source: BinaryIO, file_type: str, max_size: int | None) -> tuple[str, int]:
        category = _category(category)
        total_size = 0
        with tempfile.TemporaryDirectory(prefix="adp-storage-") as temporary_directory:
            path = Path(temporary_directory) / f"{uuid4().hex}.{file_type}"
            with path.open("wb") as destination:
                while chunk := source.read(CHUNK_SIZE):
                    total_size += len(chunk)
                    if max_size is not None and total_size > max_size:
                        raise DatasetUploadTooLargeError
                    destination.write(chunk)
            if total_size == 0:
                raise ValueError("The selected file is empty.")
            key = f"{category}/{path.name}"
            self.client.upload_file(str(path), self.bucket, key)
        return f"s3://{self.bucket}/{key}", total_size

    def save_bytes(self, category: str, content: bytes, file_type: str) -> str:
        category = _category(category)
        key = f"{category}/{uuid4().hex}.{file_type}"
        self.client.put_object(Bucket=self.bucket, Key=key, Body=content)
        return f"s3://{self.bucket}/{key}"

    def open_file(self, category: str, location: str) -> BinaryIO:
        return self.client.get_object(Bucket=self.bucket, Key=self._key(category, location))["Body"]

    def exists(self, category: str, location: str) -> bool:
        from botocore.exceptions import ClientError

        try:
            self.client.head_object(Bucket=self.bucket, Key=self._key(category, location))
            return True
        except ClientError as error:
            if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404:
                return False
            raise

    def delete(self, category: str, location: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(category, location))

    @contextmanager
    def local_path(self, category: str, location: str):
        suffix = Path(location).suffix
        with tempfile.TemporaryDirectory(prefix="adp-analysis-") as temporary_directory:
            path = Path(temporary_directory) / f"dataset{suffix}"
            self.client.download_file(self.bucket, self._key(category, location), str(path))
            yield path


_local_backend = LocalStorageBackend()
_s3_backend: S3StorageBackend | None = None


def get_storage_backend() -> StorageBackend:
    global _s3_backend
    if settings.storage_backend == "s3":
        if _s3_backend is None:
            _s3_backend = S3StorageBackend()
        return _s3_backend
    return _local_backend


def _backend_for(category: str, location: str | None = None) -> StorageBackend:
    if location and location.startswith("s3://"):
        global _s3_backend
        if _s3_backend is None:
            _s3_backend = S3StorageBackend()
        return _s3_backend
    # Existing local files must remain readable after switching new writes to S3.
    return _local_backend


def save_dataset_file_stream(source: BinaryIO, file_type: str, max_size: int, chunk_size: int = CHUNK_SIZE) -> tuple[str, int]:
    del chunk_size  # The backend owns its bounded transfer chunk size.
    return get_storage_backend().save_stream("datasets", source, file_type, max_size)


def save_dataset_file(content: bytes, file_type: str) -> str:
    return get_storage_backend().save_bytes("datasets", content, file_type)


def dataset_file_path(file_path: str):
    return _backend_for("datasets", file_path).local_path("datasets", file_path)


def read_dataset_file(file_path: str) -> bytes:
    with _backend_for("datasets", file_path).open_file("datasets", file_path) as source:
        return source.read()


def dataset_file_exists(file_path: str) -> bool:
    return _backend_for("datasets", file_path).exists("datasets", file_path)


def delete_dataset_file(file_path: str) -> None:
    _backend_for("datasets", file_path).delete("datasets", file_path)


def save_report_file(content: bytes, file_type: str) -> str:
    return get_storage_backend().save_bytes("reports", content, file_type)


def open_report_file(file_path: str) -> BinaryIO:
    return _backend_for("reports", file_path).open_file("reports", file_path)


def report_file_exists(file_path: str) -> bool:
    return _backend_for("reports", file_path).exists("reports", file_path)


def delete_report_file(file_path: str) -> None:
    _backend_for("reports", file_path).delete("reports", file_path)


def save_dashboard_export(content: bytes) -> str:
    return get_storage_backend().save_bytes("dashboard-exports", content, "csv")


def open_dashboard_export(file_path: str) -> BinaryIO:
    return _backend_for("dashboard-exports", file_path).open_file("dashboard-exports", file_path)


def dashboard_export_exists(file_path: str) -> bool:
    return _backend_for("dashboard-exports", file_path).exists("dashboard-exports", file_path)


def delete_dashboard_export_file(file_path: str) -> None:
    _backend_for("dashboard-exports", file_path).delete("dashboard-exports", file_path)
