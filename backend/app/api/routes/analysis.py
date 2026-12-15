import logging
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.analysis import Analysis
from app.models.dataset import Dataset
from app.models.job import AnalysisJob
from app.models.quality_issue import QualityIssue
from app.models.user import User
from app.schemas.analysis import AnalysisFilterRequest, AnalysisResponse, AnalysisResults, ManualChartRequest
from app.schemas.job import AnalysisJobResponse
from app.services.analysis_service import (
    analyze_dataframe,
    build_manual_chart,
    clean_dataframe,
    filter_dataframe,
)
from app.services.dataset_service import get_owned_dataset, latest_version
from app.services.quality_service import find_quality_issues
from app.services.storage_service import get_dataset_file_path
from app.services.validation_service import load_dataset_dataframe
from app.workers.tasks import process_analysis_job

router = APIRouter(tags=["analysis"])
logger = logging.getLogger(__name__)


def _load_dataframe(dataset: Dataset, file_path: str):
    try:
        path = get_dataset_file_path(file_path)
        return load_dataset_dataframe(path.read_bytes(), dataset.file_type or "")
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The stored dataset file is unavailable or invalid.",
        ) from error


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
    response_model=AnalysisResponse,
    status_code=status.HTTP_201_CREATED,
)
def start_analysis(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalysisResponse:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    version = latest_version(dataset)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload a dataset version before running analysis.",
        )

    dataframe = _load_dataframe(dataset, version.file_path)
    try:
        cleaned = clean_dataframe(dataframe)
        results = analyze_dataframe(cleaned)
        issues = find_quality_issues(cleaned)
    except (ValueError, TypeError) as error:
        logger.exception("Could not analyze dataset %s.", dataset.id)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The dataset could not be analyzed. Check that it contains usable structured data.",
        ) from error

    version.row_count = results["row_count"]
    version.column_count = results["column_count"]
    version.missing_cells = results["missing_cells"]
    version.status = "analyzed"
    dataset.status = "analyzed"
    analysis = Analysis(
        dataset_id=dataset.id,
        dataset_version_id=version.id,
        results=results,
    )
    db.add(analysis)
    try:
        db.flush()
        db.add_all(
            [
                QualityIssue(
                    dataset_id=dataset.id,
                    analysis_id=analysis.id,
                    **issue,
                )
                for issue in issues
            ]
        )
        db.flush()
        response = _analysis_response(db, analysis)
        db.commit()
        return response
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("Could not save analysis results for dataset %s.", dataset.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The analysis results could not be saved.",
        ) from error


@router.post(
    "/datasets/{dataset_id}/analysis/jobs",
    response_model=AnalysisJobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_analysis_job(
    dataset_id: int,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalysisJobResponse:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    if latest_version(dataset) is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload a dataset version before running analysis.",
        )

    job = db.scalar(
        select(AnalysisJob)
        .where(
            AnalysisJob.dataset_id == dataset.id,
            AnalysisJob.owner_id == current_user.id,
            AnalysisJob.status.in_(("queued", "running")),
        )
        .order_by(AnalysisJob.created_at.desc())
        .limit(1)
    )
    if job is None:
        job = AnalysisJob(
            id=uuid4().hex,
            dataset_id=dataset.id,
            owner_id=current_user.id,
            status="queued",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        background_tasks.add_task(process_analysis_job, job.id)

    return AnalysisJobResponse.model_validate(job, from_attributes=True)


@router.get(
    "/datasets/{dataset_id}/analysis",
    response_model=AnalysisResponse | None,
)
def get_latest_analysis(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalysisResponse | None:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    analysis = db.scalar(
        select(Analysis)
        .where(Analysis.dataset_id == dataset_id)
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
        .limit(1)
    )
    if analysis is None:
        return None
    enriched_fields = {
        "filters",
        "target",
        "segment_charts",
        "measure_summary",
        "measure_segment_charts",
        "feature_distribution_charts",
        "class_feature_charts",
        "supporting_metrics",
    }
    measure_segments_have_types = all(
        "dimension_type" in chart
        for chart in analysis.results.get("measure_segment_charts", [])
    )
    if not enriched_fields.issubset(analysis.results) or not measure_segments_have_types:
        version = latest_version(dataset)
        if version is not None and version.id == analysis.dataset_version_id:
            dataframe = _load_dataframe(dataset, version.file_path)
            try:
                analysis.results = analyze_dataframe(clean_dataframe(dataframe))
                db.commit()
            except (TypeError, ValueError) as error:
                db.rollback()
                logger.exception("Could not refresh legacy analysis %s.", analysis.id)
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="The saved analysis could not be refreshed from its dataset.",
                ) from error
            except SQLAlchemyError as error:
                db.rollback()
                logger.exception("Could not save refreshed analysis %s.", analysis.id)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="The saved analysis could not be refreshed.",
                ) from error
    return _analysis_response(db, analysis)


@router.post(
    "/datasets/{dataset_id}/analysis/query",
    response_model=AnalysisResults,
)
def query_analysis(
    dataset_id: int,
    request: AnalysisFilterRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalysisResults:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    version = latest_version(dataset)
    if version is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Upload a dataset version before querying analysis.")
    dataframe = _load_dataframe(dataset, version.file_path)
    try:
        filtered = filter_dataframe(clean_dataframe(dataframe), request.filters)
        return AnalysisResults.model_validate(analyze_dataframe(filtered))
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.post(
    "/datasets/{dataset_id}/analysis/chart",
    response_model=dict,
)
def create_manual_chart(
    dataset_id: int,
    request: ManualChartRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    version = latest_version(dataset)
    if version is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Upload a dataset version before creating a chart.")
    dataframe = _load_dataframe(dataset, version.file_path)
    try:
        return build_manual_chart(
            clean_dataframe(dataframe),
            request.dimension,
            request.measure,
            request.aggregation,
            request.chart_type,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
