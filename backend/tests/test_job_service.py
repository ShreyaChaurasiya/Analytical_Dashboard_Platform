from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from app.models.job import Job
from app.services.job_service import (
    create_job,
    finish_job,
    mark_job_running,
    update_job_progress,
)


def test_create_job_persists_a_queued_job_with_celery_id():
    db = Mock()

    job = create_job(
        db,
        user_id=3,
        dataset_id=7,
        dataset_version_id=9,
    )

    assert job.type == "analysis"
    assert job.status == "queued"
    assert job.progress == 0
    assert job.celery_task_id == job.id
    db.add.assert_called_once_with(job)
    db.flush.assert_called_once()


def test_job_state_helpers_move_from_queued_to_done():
    job = Job(id="job-1", status="queued", progress=0)
    db = Mock()
    db.get.return_value = job

    assert mark_job_running(db, job.id) is job
    assert job.status == "running"
    assert job.progress == 5
    assert isinstance(job.started_at, datetime)
    assert job.started_at.tzinfo == timezone.utc

    update_job_progress(db, job.id, 42)
    update_job_progress(db, job.id, 12)
    assert job.progress == 42

    finish_job(db, job.id)
    assert job.status == "done"
    assert job.progress == 100
    assert job.error is None
    assert isinstance(job.finished_at, datetime)


def test_finish_job_stores_failure_message():
    job = Job(id="job-2", status="running", progress=35)
    db = Mock()
    db.get.return_value = job

    finish_job(db, job.id, error="Invalid input file.")

    assert job.status == "failed"
    assert job.progress == 100
    assert job.error == "Invalid input file."


def test_progress_is_bounded():
    with pytest.raises(ValueError, match="between 0 and 100"):
        update_job_progress(Mock(), "job-3", 101)
