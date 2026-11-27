from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException

from app.api.routes.jobs import get_job


def test_job_status_is_hidden_from_a_different_user():
    db = Mock()
    db.get.return_value = SimpleNamespace(user_id=22)

    with pytest.raises(HTTPException) as error:
        get_job("job-1", db=db, current_user=SimpleNamespace(id=11))

    assert error.value.status_code == 404


def test_job_status_returns_timestamp_fields_for_owner():
    finished_at = datetime.now(timezone.utc)
    db = Mock()
    db.get.return_value = SimpleNamespace(
        id="job-2",
        user_id=11,
        dataset_id=3,
        dataset_version_id=4,
        type="analysis",
        status="done",
        progress=100,
        error=None,
        created_at=finished_at,
        started_at=finished_at,
        finished_at=finished_at,
    )

    result = get_job("job-2", db=db, current_user=SimpleNamespace(id=11))

    assert result.id == "job-2"
    assert result.status == "done"
    assert result.finished_at == finished_at
