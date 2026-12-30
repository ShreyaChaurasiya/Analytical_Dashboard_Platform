from io import BytesIO
from types import SimpleNamespace

from fastapi import HTTPException
import pytest

from app.api.routes import analysis
from app.api.routes import datasets
from app.services import analysis_input_service


def test_query_and_chart_size_guard_returns_clear_payload_too_large_error(
    tmp_path, monkeypatch
):
    source = tmp_path / "large.csv"
    source.write_bytes(b"12345")
    monkeypatch.setattr(analysis, "MAX_API_REQUEST_FILE_SIZE", 4)

    try:
        analysis._ensure_api_request_file_size(source)
    except HTTPException as error:
        assert error.status_code == 413
        assert "limited to files up to 8 MB" in error.detail
    else:
        raise AssertionError("Oversized API request was not rejected.")


def test_upload_rejects_non_streamable_file_above_analysis_limit(monkeypatch):
    monkeypatch.setattr(analysis_input_service, "MAX_NON_STREAMING_ANALYSIS_SIZE", 4)
    upload = SimpleNamespace(file=BytesIO(b"12345"))

    with pytest.raises(HTTPException) as error:
        datasets._validate_upload_size(upload, "xlsx")

    assert error.value.status_code == 413
    assert "larger than 8 MB" in error.value.detail
    assert upload.file.tell() == 0


def test_upload_allows_large_file_types_with_streaming_analysis(monkeypatch):
    monkeypatch.setattr(analysis_input_service, "MAX_NON_STREAMING_ANALYSIS_SIZE", 4)
    upload = SimpleNamespace(file=BytesIO(b"12345"))

    datasets._validate_upload_size(upload, "csv")

    assert upload.file.tell() == 0
