from io import BytesIO

import pytest

from app.services import storage_service
from app.services.storage_service import DatasetUploadTooLargeError, LocalStorageBackend


def test_local_storage_streams_and_reopens_uploaded_file(tmp_path):
    storage = LocalStorageBackend(tmp_path)
    location, size = storage.save_stream("datasets", BytesIO(b"a,b\n1,2\n"), "csv", 32)

    assert size == 8
    assert storage.exists("datasets", location)
    with storage.open_file("datasets", location) as source:
        assert source.read() == b"a,b\n1,2\n"

    storage.delete("datasets", location)
    assert not storage.exists("datasets", location)


def test_local_storage_enforces_size_limit_and_removes_partial_file(tmp_path):
    storage = LocalStorageBackend(tmp_path)

    with pytest.raises(DatasetUploadTooLargeError):
        storage.save_stream("datasets", BytesIO(b"12345"), "csv", 4)

    assert not list((tmp_path / "datasets").glob("*"))


def test_local_storage_rejects_path_outside_category(tmp_path):
    storage = LocalStorageBackend(tmp_path)
    outside = tmp_path / "reports" / "private.pdf"
    outside.parent.mkdir()
    outside.write_bytes(b"private")

    with pytest.raises(ValueError, match="outside its storage directory"):
        storage.open_file("datasets", str(outside))


def test_existing_local_files_remain_readable_after_switching_new_writes_to_s3(tmp_path, monkeypatch):
    local = LocalStorageBackend(tmp_path)
    location, _ = local.save_stream("datasets", BytesIO(b"a,b\n1,2\n"), "csv", 32)
    monkeypatch.setattr(storage_service, "_local_backend", local)
    monkeypatch.setattr(storage_service.settings, "storage_backend", "s3")

    assert storage_service.dataset_file_exists(location)
    with storage_service.dataset_file_path(location) as path:
        assert path.read_bytes() == b"a,b\n1,2\n"
