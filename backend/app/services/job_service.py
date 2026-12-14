"""Small persistence helpers for analysis job state transitions."""

from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.job import Job


def create_job(
    db: Session, *, user_id: int, dataset_id: int, dataset_version_id: int
) -> Job:
    job = Job(
        id=str(uuid4()),
        user_id=user_id,
        dataset_id=dataset_id,
        dataset_version_id=dataset_version_id,
        type="analysis",
        status="queued",
        progress=0,
        celery_task_id=str(uuid4()),
    )
    db.add(job)
    db.flush()
    return job


def mark_running(db: Session, job: Job) -> None:
    job.started_at = datetime.now(timezone.utc)
    job.status = "running"
    job.progress = max(job.progress, 1)
    job.error = None
    db.commit()


def update_progress(db: Session, job: Job, progress: int) -> None:
    if job.status != "running":
        return
    job.progress = max(job.progress, min(99, max(0, int(progress))))
    db.commit()


def mark_finished(
    db: Session, job: Job, *, analysis_id: int | None = None, error: str | None = None
) -> None:
    job.finished_at = datetime.now(timezone.utc)
    job.error = error[:2000] if error else None
    job.analysis_id = analysis_id
    job.status = "failed" if error else "done"
    job.progress = 100 if not error else job.progress
    db.commit()
