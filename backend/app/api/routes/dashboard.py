import csv
import io
import logging
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.analysis import Analysis
from app.models.dashboard_export import DashboardExport
from app.models.dataset import Dataset
from app.models.quality_issue import QualityIssue
from app.models.report import Report
from app.models.user import User
from app.schemas.dashboard import (
    DashboardExportCreate,
    DashboardExportSummary,
    DashboardLayout,
    DashboardLayoutUpdate,
    DashboardTemplate,
    DashboardTemplateCreate,
)
from app.schemas.dataset import DatasetDashboard
from app.services.dataset_service import dataset_dashboard, dataset_summary, get_owned_dataset
from app.services.storage_service import (
    delete_dashboard_export_file,
    get_dashboard_export_file_path,
    save_dashboard_export,
)

router = APIRouter(tags=["dashboard"])
logger = logging.getLogger(__name__)

_INVALID_QUALITY_ISSUE_TYPES = {
    "inconsistent_numeric_values",
    "non_finite_numeric_values",
}


@router.get(
    "/datasets/{dataset_id}/dashboard",
    response_model=DatasetDashboard,
)
def get_dashboard(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DatasetDashboard:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    return dataset_dashboard(dataset)


def _default_dashboard_layout(dataset: Dataset) -> dict:
    return {
        "title": dataset.name[:120],
        "visible_widgets": [
            "custom-chart",
            "value-distribution",
            "numeric-profile",
            "missing-values",
            "column-overview",
            "insights",
            "data-quality",
        ],
        "category_column": None,
        "numeric_column": None,
        "x_axis_column": None,
        "y_axis_column": None,
        "series_column": None,
        "distribution_chart": "bar",
        "axis_chart_type": "bar",
        "stacked_chart": "none",
        "aggregation": "sum",
        "axis_aggregation": "sum",
    }


@router.get(
    "/datasets/{dataset_id}/layout",
    response_model=DashboardLayout,
)
def get_dashboard_layout(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DashboardLayout:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    preferences = current_user.preferences or {}
    layouts = preferences.get("dashboard_layouts", {})
    saved_layout = layouts.get(str(dataset.id), {}) if isinstance(layouts, dict) else {}
    return DashboardLayout.model_validate(
        {**_default_dashboard_layout(dataset), **saved_layout}
    )


@router.put(
    "/datasets/{dataset_id}/layout",
    response_model=DashboardLayout,
)
def update_dashboard_layout(
    dataset_id: int,
    update: DashboardLayoutUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DashboardLayout:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    analysis = db.scalar(
        select(Analysis)
        .where(Analysis.dataset_id == dataset.id)
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
        .limit(1)
    )
    columns = analysis.results.get("columns", []) if analysis else []
    axis_charts = analysis.results.get("axis_charts", {}) if analysis else {}
    column_types = {
        column.get("name"): column.get("inferred_type")
        for column in columns
        if isinstance(column, dict)
    }
    if update.category_column and column_types.get(update.category_column) not in {"categorical", "boolean"}:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Choose a categorical or boolean column for the value distribution.",
        )
    if update.numeric_column and column_types.get(update.numeric_column) != "numeric":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Choose a numeric column for the numeric profile.",
        )
    if update.x_axis_column and update.x_axis_column not in axis_charts:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Choose a supported categorical field for the X-axis.",
        )
    if update.y_axis_column:
        available_measures = axis_charts.get(update.x_axis_column or "", {}).get("measures", {})
        if update.y_axis_column not in available_measures:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Choose a numeric field available for the selected X-axis.",
            )
    if update.series_column and column_types.get(update.series_column) not in {"categorical", "boolean"}:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Choose a categorical or boolean column for the chart series.")
    if update.stacked_chart != "none" and (not update.category_column or not update.series_column or not update.numeric_column):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A stacked chart needs a category, series, and numeric measure.")

    preferences = dict(current_user.preferences or {})
    saved_layouts = preferences.get("dashboard_layouts", {})
    layouts = dict(saved_layouts) if isinstance(saved_layouts, dict) else {}
    layout = update.model_dump()
    layouts[str(dataset.id)] = layout
    preferences["dashboard_layouts"] = layouts
    current_user.preferences = preferences
    try:
        db.commit()
        db.refresh(current_user)
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("Could not save dashboard layout for dataset %s.", dataset.id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The dashboard layout could not be saved.",
        ) from error
    return DashboardLayout.model_validate(layout)


@router.get("/templates", response_model=list[DashboardTemplate])
def list_dashboard_templates(current_user: User = Depends(get_current_user)) -> list[DashboardTemplate]:
    templates = (current_user.preferences or {}).get("dashboard_templates", [])
    return [DashboardTemplate.model_validate(item) for item in templates if isinstance(item, dict)]


@router.post("/templates", response_model=DashboardTemplate, status_code=status.HTTP_201_CREATED)
def create_dashboard_template(payload: DashboardTemplateCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> DashboardTemplate:
    preferences = dict(current_user.preferences or {})
    templates = list(preferences.get("dashboard_templates", []))
    now = datetime.now(timezone.utc)
    template = DashboardTemplate(id=uuid.uuid4().hex, created_at=now, updated_at=now, **payload.model_dump())
    templates.append(template.model_dump(mode="json"))
    preferences["dashboard_templates"] = templates
    current_user.preferences = preferences
    db.commit()
    return template


@router.delete("/templates/{template_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dashboard_template(template_id: str, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)) -> Response:
    preferences = dict(current_user.preferences or {})
    templates = [item for item in preferences.get("dashboard_templates", []) if item.get("id") != template_id]
    if len(templates) == len(preferences.get("dashboard_templates", [])):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard template not found.")
    preferences["dashboard_templates"] = templates
    current_user.preferences = preferences
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _csv_value(value: str) -> str:
    if value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


def _report_count_query(owner_id: int, dataset_id: int | None = None):
    query = (
        select(func.count(Report.id))
        .join(Dataset, Dataset.id == Report.dataset_id)
        .where(Dataset.owner_id == owner_id)
    )
    if dataset_id is not None:
        query = query.where(Report.dataset_id == dataset_id)
    return query


def _quality_score_summary(
    dataset: Dataset,
    analysis: Analysis | None,
    issues: list[QualityIssue],
) -> dict | None:
    summary = dataset_summary(dataset)
    if (
        analysis is None
        or not summary.row_count
        or not summary.column_count
        or summary.missing_cells is None
    ):
        return None

    row_count = summary.row_count
    total_cells = row_count * summary.column_count
    scope = analysis.results.get("analysis_scope") or {}
    sampled = bool(scope.get("sampled"))
    sampled_rows = max(1, int(scope.get("rows_analyzed") or row_count)) if sampled else row_count
    duplicate_rows = int(analysis.results.get("duplicate_rows") or 0)
    exact_invalid_values = 0
    sampled_invalid_values = 0
    for issue in issues:
        if issue.issue_type not in _INVALID_QUALITY_ISSUE_TYPES:
            continue
        details = issue.details or {}
        exact = "exact" in str(details.get("scope") or "").lower()
        exact = exact or not (details.get("analysis_scope") or {}).get("sampled")
        if exact:
            exact_invalid_values += issue.affected_rows
        else:
            sampled_invalid_values += issue.affected_rows

    missing_penalty = min(100, summary.missing_cells / total_cells * 100)
    duplicate_penalty = min(100, duplicate_rows / sampled_rows * 100)
    sampled_cells = sampled_rows * summary.column_count
    invalid_penalty = min(
        100,
        exact_invalid_values / total_cells * 100
        + sampled_invalid_values / sampled_cells * 100,
    )
    score = max(0, round(100 - missing_penalty - duplicate_penalty - invalid_penalty))
    return {
        "score": score,
        "missing_cells": summary.missing_cells,
        "duplicate_rows": duplicate_rows,
        "invalid_values": exact_invalid_values + sampled_invalid_values,
        "missing_penalty": missing_penalty,
        "duplicate_penalty": duplicate_penalty,
        "invalid_penalty": invalid_penalty,
        "duplicate_scope": "sample" if sampled else "full",
        "invalid_scope": "sample/mixed" if sampled_invalid_values else "full",
    }


@router.post("/exports/summary", response_model=DashboardExportSummary, status_code=status.HTTP_201_CREATED)
def create_dashboard_summary_export(
    request: DashboardExportCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DashboardExportSummary:
    if request.dataset_id is not None:
        datasets = [get_owned_dataset(db, request.dataset_id, current_user.id)]
    else:
        query = (
            select(Dataset)
            .options(selectinload(Dataset.versions))
            .where(Dataset.owner_id == current_user.id)
            .order_by(Dataset.created_at.desc(), Dataset.id.desc())
        )
        if request.time_range != "all":
            cutoff = datetime.now(timezone.utc) - timedelta(days=int(request.time_range))
            query = query.where(Dataset.created_at >= cutoff)
        datasets = db.scalars(query).all()

    dataset_ids = [dataset.id for dataset in datasets]
    analyses = db.scalars(
        select(Analysis)
        .where(Analysis.dataset_id.in_(dataset_ids))
        .order_by(Analysis.created_at.desc(), Analysis.id.desc())
    ).all() if dataset_ids else []
    latest_analyses = {}
    for analysis in analyses:
        latest_analyses.setdefault(analysis.dataset_id, analysis)
    analysis_ids = [analysis.id for analysis in latest_analyses.values()]
    quality_issues = db.scalars(
        select(QualityIssue).where(QualityIssue.analysis_id.in_(analysis_ids))
    ).all() if analysis_ids else []
    issues_by_analysis: dict[int, list[QualityIssue]] = {}
    for issue in quality_issues:
        issues_by_analysis.setdefault(issue.analysis_id, []).append(issue)
    score_summaries = []
    for dataset in datasets:
        analysis = latest_analyses.get(dataset.id)
        summary = _quality_score_summary(
            dataset,
            analysis,
            issues_by_analysis.get(analysis.id, []) if analysis is not None else [],
        )
        if summary is not None:
            score_summaries.append(summary)
    scores = [summary["score"] for summary in score_summaries]
    quality_score = (
        str(round(sum(scores) / len(scores)))
        if scores
        else "Not available"
    )
    if len(score_summaries) == 1:
        quality_summary = score_summaries[0]
        quality_breakdown = (
            f"Missing cells: {quality_summary['missing_cells']} "
            f"({quality_summary['missing_penalty']:.1f} points); "
            f"duplicate rows: {quality_summary['duplicate_rows']} "
            f"({quality_summary['duplicate_penalty']:.1f} points, "
            f"{quality_summary['duplicate_scope']}); "
            f"invalid values: {quality_summary['invalid_values']} "
            f"({quality_summary['invalid_penalty']:.1f} points, "
            f"{quality_summary['invalid_scope']})."
        )
    elif score_summaries:
        count = len(score_summaries)
        quality_breakdown = (
            f"Average per dataset: missing cells "
            f"{sum(item['missing_penalty'] for item in score_summaries) / count:.1f} points; "
            f"duplicate rows "
            f"{sum(item['duplicate_penalty'] for item in score_summaries) / count:.1f} points; "
            f"invalid values "
            f"{sum(item['invalid_penalty'] for item in score_summaries) / count:.1f} points."
        )
    else:
        quality_breakdown = "Not available until analysis completes."

    report_count = db.scalar(
        _report_count_query(current_user.id, request.dataset_id)
    ) or 0

    dataset_name = "All uploaded datasets"
    headers = ""
    pending_reviews = ""
    if request.dataset_id is not None:
        selected_dataset = datasets[0]
        dataset_name = selected_dataset.name
        selected_dashboard = dataset_dashboard(selected_dataset)
        headers = " | ".join(selected_dashboard.headers)
        latest_analysis = db.scalar(
            select(Analysis)
            .where(Analysis.dataset_id == selected_dataset.id)
            .order_by(Analysis.created_at.desc(), Analysis.id.desc())
            .limit(1)
        )
        pending_reviews = str(
            db.scalar(
                select(func.count(QualityIssue.id)).where(
                    QualityIssue.analysis_id == latest_analysis.id
                )
            ) or 0
        ) if latest_analysis else "0"

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["item", "value"])
    writer.writerow(["Dataset", _csv_value(dataset_name)])
    writer.writerow(["Data quality score", quality_score if quality_score == "Not available" else f"{quality_score}%"])
    writer.writerow(["Quality score breakdown", quality_breakdown])
    writer.writerow(["Reports generated", str(report_count)])
    writer.writerow(["Pending reviews", pending_reviews])
    writer.writerow(["Column names", _csv_value(headers)])
    content = output.getvalue().encode("utf-8")
    file_name = f"adp-dashboard-summary-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.csv"
    try:
        stored_path = save_dashboard_export(content)
    except OSError as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The dashboard summary could not be stored.",
        ) from error

    record = DashboardExport(
        user_id=current_user.id,
        dataset_id=request.dataset_id,
        file_name=file_name,
        file_path=str(stored_path),
    )
    db.add(record)
    try:
        db.flush()
        db.refresh(record)
        response = DashboardExportSummary.model_validate(record)
        db.commit()
        return response
    except SQLAlchemyError as error:
        db.rollback()
        try:
            stored_path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove dashboard export after database failure.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The dashboard summary could not be recorded.",
        ) from error


@router.get("/exports", response_model=list[DashboardExportSummary])
def list_dashboard_exports(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DashboardExportSummary]:
    records = db.scalars(
        select(DashboardExport)
        .where(DashboardExport.user_id == current_user.id)
        .order_by(DashboardExport.created_at.desc(), DashboardExport.id.desc())
    ).all()
    return [DashboardExportSummary.model_validate(record) for record in records]


@router.get("/exports/{export_id}/download")
def download_dashboard_export(
    export_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    export = db.scalar(
        select(DashboardExport).where(
            DashboardExport.id == export_id,
            DashboardExport.user_id == current_user.id,
        )
    )
    if export is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard download not found.")
    try:
        file_path = get_dashboard_export_file_path(export.file_path)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The stored dashboard download path is invalid.",
        ) from error
    if not file_path.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The stored dashboard download is no longer available.",
        )
    return FileResponse(file_path, media_type="text/csv", filename=export.file_name)


@router.delete("/exports/{export_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dashboard_export(
    export_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    export = db.scalar(
        select(DashboardExport).where(
            DashboardExport.id == export_id,
            DashboardExport.user_id == current_user.id,
        )
    )
    if export is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dashboard download not found.")
    file_path = export.file_path
    try:
        db.delete(export)
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        logger.exception("Could not delete dashboard export %s from the database.", export_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The dashboard download could not be deleted.",
        ) from error
    try:
        delete_dashboard_export_file(file_path)
    except (OSError, ValueError) as error:
        logger.exception("Dashboard export %s was deleted from the database, but its file could not be removed.", export_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The dashboard download record was deleted, but its stored file could not be removed.",
        ) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
