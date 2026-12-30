import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, status
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.analysis import Analysis
from app.models.dataset import Dataset
from app.models.job import Job
from app.models.quality_issue import QualityIssue
from app.models.user import User
from app.schemas.analysis import (
    AnalysisFilterRequest,
    AnalysisResponse,
    AnalysisResults,
    ColumnTypeOverridesUpdate,
    GuidedDashboardOptionsResponse,
    GuidedDashboardRequest,
    GuidedDashboardResponse,
    InteractiveChartRequest,
    ManualChartRequest,
)
from app.schemas.job import AnalysisJobRequest, JobResponse
from app.services.analysis_input_service import (
    API_REQUEST_FILE_SIZE_ERROR,
    MAX_API_REQUEST_FILE_SIZE,
    AnalysisInput,
    load_and_prepare,
)
from app.services.analysis_service import (
    analyze_dataframe,
    build_manual_chart,
    filter_dataframe,
)
from app.services.interactive_chart_service import build_interactive_chart_from_source
from app.services.dataset_service import get_owned_dataset, latest_version
from app.services.guided_dashboard_service import (
    build_guided_dashboard,
    build_guided_dashboard_options,
)
from app.services.job_service import create_job
from app.services.storage_service import get_dataset_file_path
from app.workers.tasks import process_analysis_job

router = APIRouter(tags=["analysis"])
logger = logging.getLogger(__name__)


def _ensure_api_request_file_size(path: Path) -> None:
    if path.stat().st_size > MAX_API_REQUEST_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=API_REQUEST_FILE_SIZE_ERROR,
        )


def _load_analysis_input(dataset: Dataset, file_path: str) -> AnalysisInput:
    try:
        path = get_dataset_file_path(file_path)
        _ensure_api_request_file_size(path)
        return load_and_prepare(path.read_bytes(), dataset.file_type or "")
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The stored dataset file is unavailable or invalid.",
        ) from error


def _analysis_response(db: Session, analysis: Analysis, dataset: Dataset | None = None) -> AnalysisResponse:
    issue_count = db.scalar(
        select(func.count(QualityIssue.id)).where(
            QualityIssue.analysis_id == analysis.id
        )
    ) or 0
    results = dict(analysis.results)
    overrides = (dataset.column_type_overrides or {}) if dataset is not None else {}
    results["columns"] = [
        {
            **column,
            "detected_type": column.get("detected_type", column.get("inferred_type")),
            "inferred_type": overrides.get(column.get("name"), column.get("inferred_type")),
        }
        for column in results.get("columns", [])
    ]
    return AnalysisResponse(
        id=analysis.id,
        dataset_id=analysis.dataset_id,
        dataset_version_id=analysis.dataset_version_id,
        created_at=analysis.created_at,
        quality_issue_count=issue_count,
        results=results,
    )


def _load_guided_dashboard_context(
    dataset: Dataset,
    version_id: int,
    file_path: str,
    db: Session,
) -> tuple[pd.DataFrame, list[dict[str, Any]], dict[str, Any]]:
    analysis = db.scalar(
        select(Analysis)
        .where(
            Analysis.dataset_id == dataset.id,
            Analysis.dataset_version_id == version_id,
        )
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
        .limit(1)
    )

    try:
        path = get_dataset_file_path(file_path)
        if not path.is_file():
            raise OSError("The stored dataset file is missing.")
        _ensure_api_request_file_size(path)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The stored dataset file is unavailable.",
        ) from error
    try:
        loaded = load_and_prepare(path, dataset.file_type or "")
    except (OSError, UnicodeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error) or "The stored dataset could not be read.",
        ) from error

    data = loaded.dataframe
    analysis_scope = {
        "method": "sample" if loaded.sampled else "full",
        "total_rows": loaded.row_count,
        "rows_analyzed": len(data),
        "sampled": loaded.sampled,
    }
    columns = analysis.results.get("columns", []) if analysis is not None else []
    known_columns = {column.get("name") for column in columns}
    columns.extend(
        {"name": name, "inferred_type": inferred_type}
        for name, inferred_type in loaded.type_overrides.items()
        if name not in known_columns
    )
    return data, columns, analysis_scope


@router.post(
    "/datasets/{dataset_id}/analysis/jobs",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@router.post(
    "/datasets/{dataset_id}/analysis",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_analysis(
    dataset_id: int,
    request: AnalysisJobRequest = Body(default=AnalysisJobRequest()),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> JobResponse:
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
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("Could not create an analysis job for dataset %s.", dataset.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The analysis job could not be created.",
        ) from error

    try:
        process_analysis_job.apply_async(
            args=[job.id, request.target_column], task_id=job.celery_task_id
        )
    except Exception:
        db.rollback()
        logger.warning(
            "Redis/Celery unavailable for analysis job %s; running the backend pipeline locally.",
            job.id,
            exc_info=True,
        )
        process_analysis_job.apply(
            args=[job.id, request.target_column], task_id=job.celery_task_id
        )
    db.refresh(job)
    return JobResponse.model_validate(job)


@router.get(
    "/datasets/{dataset_id}/analysis",
    response_model=AnalysisResponse | None,
)
def get_latest_analysis(
    dataset_id: int,
    job_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> AnalysisResponse | None:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    if job_id is not None:
        job = db.scalar(
            select(Job).where(
                Job.id == job_id,
                Job.dataset_id == dataset_id,
                Job.user_id == current_user.id,
            )
        )
        if job is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
        if job.status != "done" or job.analysis_id is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The analysis job has not completed yet.",
            )
        analysis = db.get(Analysis, job.analysis_id)
    else:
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
            loaded = _load_analysis_input(dataset, version.file_path)
            try:
                analysis.results = analyze_dataframe(
                    loaded.dataframe,
                    type_overrides={
                        **loaded.type_overrides,
                        **(dataset.column_type_overrides or {}),
                    },
                )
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
    return _analysis_response(db, analysis, dataset)


@router.get("/datasets/{dataset_id}/types", response_model=dict[str, str])
def get_column_type_overrides(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    return dataset.column_type_overrides or {}


@router.put("/datasets/{dataset_id}/types", response_model=dict[str, str])
def update_column_type_overrides(
    dataset_id: int,
    request: ColumnTypeOverridesUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict[str, str]:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    analysis = db.scalar(
        select(Analysis)
        .where(Analysis.dataset_id == dataset_id)
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
        .limit(1)
    )
    known_columns = {item.get("name") for item in analysis.results.get("columns", [])} if analysis else set()
    if not known_columns:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Generate the data summary before changing column types.")
    if not set(request.overrides).issubset(known_columns):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose columns from this dataset.")
    saved_overrides = dict(dataset.column_type_overrides or {})
    for column, inferred_type in request.overrides.items():
        if inferred_type is None:
            saved_overrides.pop(column, None)
        else:
            saved_overrides[column] = inferred_type
    dataset.column_type_overrides = saved_overrides
    try:
        db.commit()
        db.refresh(dataset)
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("Could not save column type overrides for dataset %s.", dataset.id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="The column types could not be saved.") from error
    return dataset.column_type_overrides or {}


@router.post("/datasets/{dataset_id}/chart-view", response_model=dict)
def create_chart_view(
    dataset_id: int,
    request: InteractiveChartRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    version = latest_version(dataset)
    if version is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Upload a dataset before building a chart.")
    try:
        _ensure_api_request_file_size(get_dataset_file_path(version.file_path))
        return build_interactive_chart_from_source(
            version.file_path,
            dataset.file_type or "",
            request.model_dump(),
            type_overrides=dataset.column_type_overrides or {},
        )
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error
    except (OSError, RuntimeError) as error:
        logger.exception("Could not build a chart for dataset %s from its prepared cache.", dataset.id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="The chart could not be created from this dataset.") from error


@router.get("/datasets/{dataset_id}/saved-view", response_model=dict)
def get_saved_view(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    views = (current_user.preferences or {}).get("dataset_views", {})
    return views.get(str(dataset.id), {}) if isinstance(views, dict) else {}


@router.put("/datasets/{dataset_id}/saved-view", response_model=dict)
def save_view(
    dataset_id: int,
    request: InteractiveChartRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> dict:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    preferences = dict(current_user.preferences or {})
    views = preferences.get("dataset_views", {})
    views = dict(views) if isinstance(views, dict) else {}
    view = request.model_dump()
    views[str(dataset.id)] = view
    preferences["dataset_views"] = views
    current_user.preferences = preferences
    try:
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("Could not save chart view for dataset %s.", dataset.id)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="This view could not be saved.") from error
    return view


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
    loaded = _load_analysis_input(dataset, version.file_path)
    try:
        filtered = filter_dataframe(loaded.dataframe, request.filters)
        return AnalysisResults.model_validate(
            analyze_dataframe(
                filtered,
                type_overrides={
                    **loaded.type_overrides,
                    **(dataset.column_type_overrides or {}),
                },
            )
        )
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
    loaded = _load_analysis_input(dataset, version.file_path)
    try:
        return build_manual_chart(
            loaded.dataframe,
            request.dimension,
            request.measure,
            request.aggregation,
            request.chart_type,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)) from error


@router.get(
    "/datasets/{dataset_id}/analysis/guided-options",
    response_model=GuidedDashboardOptionsResponse,
)
def get_guided_dashboard_options(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GuidedDashboardOptionsResponse:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    version = latest_version(dataset)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload a dataset version before creating a guided dashboard.",
        )
    data, columns, analysis_scope = _load_guided_dashboard_context(
        dataset, version.id, version.file_path, db
    )
    return GuidedDashboardOptionsResponse.model_validate(
        build_guided_dashboard_options(data, columns, analysis_scope)
    )


@router.post(
    "/datasets/{dataset_id}/analysis/guided-dashboard",
    response_model=GuidedDashboardResponse,
)
def create_guided_dashboard(
    dataset_id: int,
    request: GuidedDashboardRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> GuidedDashboardResponse:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    version = latest_version(dataset)
    if version is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Upload a dataset version before creating a guided dashboard.",
        )
    data, columns, analysis_scope = _load_guided_dashboard_context(
        dataset, version.id, version.file_path, db
    )
    try:
        result = build_guided_dashboard(
            data,
            columns,
            outcome_column=request.outcome_column,
            outcome_value=request.outcome_value,
            topic_columns=request.topic_columns,
            chart_type=request.chart_type,
            analysis_scope=analysis_scope,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return GuidedDashboardResponse.model_validate(result)
