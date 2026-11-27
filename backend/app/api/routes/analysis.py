import logging
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.celery_app import celery_app
from app.db.session import get_db
from app.models.analysis import Analysis
from app.models.quality_issue import QualityIssue
from app.models.user import User
from app.schemas.analysis import AnalysisResponse
from app.schemas.job import JobCreated
from app.services.dataset_service import get_owned_dataset, latest_version
from app.services.job_service import create_job, finish_job

router = APIRouter(tags=["analysis"])
logger = logging.getLogger(__name__)


def _analysis_response(db: Session, analysis: Analysis) -> AnalysisResponse:
    issue_count = db.scalar(
        select(func.count(QualityIssue.id)).where(
            QualityIssue.analysis_id == analysis.id
        )
    ) or 0
    return AnalysisResponse(
        id=analysis.id,
        dataset_id=analysis.dataset_id,
        dataset_version_id=analysis.dataset_version_id,
        created_at=analysis.created_at,
        quality_issue_count=issue_count,
        results=analysis.results,
    )


@router.post(
    "/datasets/{dataset_id}/analysis",
    response_model=JobCreated,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_analysis(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> JobCreated:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    version = latest_version(dataset)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload a dataset version before running analysis.",
        )

    try:
        job = create_job(
            db,
            user_id=current_user.id,
            dataset_id=dataset.id,
            dataset_version_id=version.id,
        )
        job_id = job.id
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("Could not queue analysis job for dataset %s.", dataset.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The analysis job could not be created.",
        ) from error
    try:
        celery_app.send_task(
            "app.workers.tasks.analyze_dataset", args=[job_id], task_id=job_id
        )
    except Exception as error:
        logger.exception("Could not enqueue analysis job %s.", job_id)
        finish_job(
            db,
            job_id,
            error="The background worker is unavailable. Start Redis and a Celery worker, then retry.",
        )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The analysis worker is unavailable. Start Redis and a Celery worker, then retry.",
        ) from error
    return JobCreated(
        id=job_id,
        status="queued",
        progress=0,
        status_url=f"/api/jobs/{job_id}",
    )


@router.get(
    "/datasets/{dataset_id}/analysis",
    response_model=AnalysisResponse | None,
)
def get_latest_analysis(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalysisResponse | None:
    get_owned_dataset(db, dataset_id, current_user.id)
    analysis = db.scalar(
        select(Analysis)
        .where(Analysis.dataset_id == dataset_id)
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
        .limit(1)
    )
    if analysis is None:
        return None
    return _analysis_response(db, analysis)
