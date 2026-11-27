"""Database operations for queued dataset-analysis jobs."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.job import Job

def create_job(
    db: Session,
    *,
    user_id: int,
    dataset_id: int,
    dataset_version_id: int,
    job_type: str = "analysis",
) -> Job:
    """Create and flush a queued job so its ID can be sent to Celery."""
    job_id = str(uuid4())
    job = Job(
        id=job_id,
        celery_task_id=job_id,
        user_id=user_id,
        dataset_id=dataset_id,
        dataset_version_id=dataset_version_id,
        type=job_type,
        status="queued",
        progress=0,
    )
    db.add(job)
    db.flush()
    return job


def mark_job_running(db: Session, job_id: str) -> Job | None:
    """Mark a queued job as running and persist its first start time."""
    job = db.get(Job, job_id)
    if job is None or job.status in {"done", "failed"}:
        return job
    job.status = "running"
    job.progress = max(job.progress, 5)
    job.started_at = job.started_at or datetime.now(timezone.utc)
    job.error = None
    db.flush()
    return job


def update_job_progress(db: Session, job_id: str, progress: int) -> Job | None:
    """Persist bounded progress for a currently running job."""
    if not 0 <= progress <= 100:
        raise ValueError("Job progress must be between 0 and 100.")
    job = db.get(Job, job_id)
    if job is None or job.status != "running":
        return job
    job.progress = max(job.progress, progress)
    db.flush()
    return job


def finish_job(db: Session, job_id: str, *, error: str | None = None) -> Job | None:
    """Mark a job done or failed and set its finish timestamp."""
    job = db.get(Job, job_id)
    if job is None:
        return None
    job.status = "failed" if error is not None else "done"
    job.progress = 100
    job.error = error[:1000] if error is not None else None
    job.finished_at = datetime.now(timezone.utc)
    db.flush()
    return job
