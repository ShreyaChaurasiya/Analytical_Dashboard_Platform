import asyncio
import logging

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.dataset import Dataset
from app.models.dashboard_export import DashboardExport
from app.models.dataset_version import DatasetVersion
from app.models.report import Report
from app.models.user import User
from app.schemas.dataset import DatasetDashboard, DatasetFilePreview, DatasetSummary
from app.services.analysis_input_service import (
    MAX_ANALYSIS_FILE_SIZE,
    validate_analysis_file_size,
)
from app.services.dataset_service import (
    dataset_dashboard,
    dataset_summary,
    get_owned_dataset,
)
from app.services.storage_service import (
    delete_dashboard_export_file,
    delete_dataset_file,
    delete_report_file,
    save_dataset_file_stream,
    DatasetUploadTooLargeError,
)
from app.services.validation_service import (
    SUPPORTED_FILE_TYPES,
    DatasetPreview,
    parse_delimited_file,
)
from app.services.job_service import create_job
from app.workers.tasks import process_analysis_job

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_PREVIEW_SIZE = 10 * 1024 * 1024


def _start_backend_analysis(db: Session, dataset: Dataset, version: DatasetVersion) -> None:
    """Run the complete analysis pipeline after upload.

    Celery remains the preferred path for large datasets. The local apply
    fallback keeps development usable when Redis or a worker is unavailable;
    the processing still runs entirely in the backend.
    """
    job = create_job(
        db,
        user_id=dataset.owner_id,
        dataset_id=dataset.id,
        dataset_version_id=version.id,
    )
    db.commit()
    try:
        process_analysis_job.apply_async(
            args=[job.id], task_id=job.celery_task_id
        )
    except Exception:
        db.rollback()
        logger.warning(
            "Redis/Celery unavailable for dataset %s; running the backend analysis pipeline locally.",
            dataset.id,
            exc_info=True,
        )
        process_analysis_job.apply(args=[job.id], task_id=job.celery_task_id)


def _validate_upload_name(file: UploadFile) -> tuple[str, str]:
    original_filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not original_filename or len(original_filename) > 255 or "." not in original_filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Choose a file with a valid name and extension no longer than 255 characters.",
        )

    extension = original_filename.rsplit(".", 1)[-1].lower()
    file_type = "sqlite" if extension in {"db", "sqlite3"} else extension
    if file_type not in SUPPORTED_FILE_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This file format is not supported.",
        )
    return original_filename, file_type


def _validate_upload_size(file: UploadFile, file_type: str) -> None:
    try:
        file.file.seek(0, 2)
        file_size = file.file.tell()
        file.file.seek(0)
    except (OSError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The uploaded file size could not be determined.",
        ) from error
    try:
        validate_analysis_file_size(file_type, file_size)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(error),
        ) from error


async def _read_and_preview(
    file: UploadFile,
) -> tuple[str, str, bytes, DatasetPreview]:
    original_filename, file_type = _validate_upload_name(file)
    content = await file.read(MAX_PREVIEW_SIZE + 1)
    if len(content) > MAX_PREVIEW_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File previews are limited to 10 MB. Dataset uploads support files up to 1 GB.",
        )
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The selected file is empty.",
        )
    try:
        preview = parse_delimited_file(content, file_type)
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error
    return original_filename, file_type, content, preview


@router.post("/preview", response_model=DatasetFilePreview)
async def preview_dataset(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> DatasetFilePreview:
    _, _, _, preview = await _read_and_preview(file)
    return DatasetFilePreview(
        headers=preview.headers,
        preview_rows=preview.preview_rows,
        row_count=preview.row_count,
        column_count=preview.column_count,
        missing_cells=preview.missing_cells,
    )


@router.post(
    "/upload",
    response_model=DatasetDashboard,
    status_code=status.HTTP_201_CREATED,
)
async def upload_dataset(
    file: UploadFile = File(...),
    folder_id: str | None = Form(default=None),
    folder_name: str | None = Form(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DatasetDashboard:
    original_filename, file_type = _validate_upload_name(file)
    _validate_upload_size(file, file_type)
    try:
        file.file.seek(0)
        stored_path, file_size = await asyncio.to_thread(
            save_dataset_file_stream,
            file.file,
            file_type,
            MAX_ANALYSIS_FILE_SIZE,
        )
    except DatasetUploadTooLargeError as error:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Dataset files must be 1 GB or smaller.",
        ) from error
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(error),
        ) from error
    except OSError as error:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The uploaded file could not be stored.",
        ) from error

    preview = None
    if file_size <= MAX_PREVIEW_SIZE:
        try:
            preview = parse_delimited_file(stored_path.read_bytes(), file_type)
        except (OSError, ValueError) as error:
            try:
                stored_path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Could not remove invalid uploaded file.")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="The uploaded dataset is invalid or could not be parsed.",
            ) from error

    dataset = Dataset(
        name=original_filename,
        original_filename=original_filename,
        file_path=str(stored_path),
        file_type=file_type,
        file_size=file_size,
        owner_id=current_user.id,
        folder_id=folder_id[:80] if folder_id else None,
        folder_name=folder_name[:255] if folder_name else None,
        status="ready" if preview else "uploaded",
    )
    version = DatasetVersion(
        version_number=1,
        file_path=str(stored_path),
        row_count=preview.row_count if preview else None,
        column_count=preview.column_count if preview else None,
        missing_cells=preview.missing_cells if preview else None,
        status="ready" if preview else "uploaded",
    )
    dataset.versions.append(version)
    db.add(dataset)
    try:
        db.flush()
        db.refresh(dataset)
        response = DatasetDashboard(
            id=dataset.id,
            name=dataset.name,
            original_filename=dataset.original_filename,
            file_type=dataset.file_type,
            file_size=dataset.file_size,
            status=dataset.status,
            created_at=dataset.created_at,
            row_count=version.row_count,
            column_count=version.column_count,
            missing_cells=version.missing_cells,
            version_number=version.version_number,
            folder_id=dataset.folder_id,
            folder_name=dataset.folder_name,
            headers=preview.headers if preview else [],
            preview_rows=preview.preview_rows if preview else [],
        )
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        try:
            stored_path.unlink(missing_ok=True)
        except OSError:
            logger.exception("Could not remove uploaded file after database failure.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The dataset could not be saved to the database.",
        ) from error

    _start_backend_analysis(db, dataset, version)
    return response


@router.get("", response_model=list[DatasetSummary])
def list_datasets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[DatasetSummary]:
    datasets = db.scalars(
        select(Dataset)
        .options(selectinload(Dataset.versions))
        .where(Dataset.owner_id == current_user.id)
        .order_by(Dataset.created_at.desc(), Dataset.id.desc())
    ).all()
    return [dataset_summary(dataset) for dataset in datasets]


@router.get("/{dataset_id}", response_model=DatasetDashboard)
def get_dataset(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DatasetDashboard:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    return dataset_dashboard(dataset)


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    dataset = get_owned_dataset(db, dataset_id, current_user.id)
    file_paths = {version.file_path for version in dataset.versions}
    report_file_paths = db.scalars(
        select(Report.file_path).where(Report.dataset_id == dataset.id)
    ).all()
    dashboard_exports = db.scalars(
        select(DashboardExport).where(
            DashboardExport.user_id == current_user.id,
            DashboardExport.dataset_id == dataset.id,
        )
    ).all()
    dashboard_export_paths = [export.file_path for export in dashboard_exports]
    preferences = current_user.preferences or {}
    dashboard_layouts = preferences.get("dashboard_layouts", {})
    if isinstance(dashboard_layouts, dict):
        dashboard_layouts = dict(dashboard_layouts)
        dashboard_layouts.pop(str(dataset.id), None)
    else:
        dashboard_layouts = {}
    updated_preferences = {**preferences, "dashboard_layouts": dashboard_layouts}
    dataset_views = preferences.get("dataset_views", {})
    if isinstance(dataset_views, dict):
        dataset_views = dict(dataset_views)
        dataset_views.pop(str(dataset.id), None)
        updated_preferences["dataset_views"] = dataset_views
    if preferences.get("dashboard_default_dataset_id") == dataset.id:
        updated_preferences["dashboard_default_dataset_id"] = None
    current_user.preferences = updated_preferences
    db.delete(dataset)
    for export in dashboard_exports:
        db.delete(export)
    try:
        db.commit()
    except SQLAlchemyError as error:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="The dataset could not be deleted from the database.",
        ) from error

    cleanup_errors = []
    for file_paths_to_delete, delete_file in (
        (report_file_paths, delete_report_file),
        (file_paths, delete_dataset_file),
        (dashboard_export_paths, delete_dashboard_export_file),
    ):
        for file_path in file_paths_to_delete:
            try:
                delete_file(file_path)
            except (OSError, ValueError) as error:
                cleanup_errors.append(error)
                logger.exception("Could not remove a stored file while deleting dataset %s.", dataset_id)
    if cleanup_errors:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=(
                "The dataset record was deleted, but one or more stored dataset, "
                "report, or dashboard download files could not be removed."
            ),
        ) from cleanup_errors[0]
    return Response(status_code=status.HTTP_204_NO_CONTENT)
