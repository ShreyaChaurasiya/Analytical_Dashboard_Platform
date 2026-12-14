"""Background analysis and non-destructive cleaning tasks."""

import logging
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import SessionLocal
from app.models.analysis import Analysis
from app.models.dataset import Dataset
from app.models.job import AnalysisJob
from app.models.quality_issue import QualityIssue
from app.services.analysis_service import analyze_dataframe, clean_dataframe
from app.services.dataset_service import latest_version
from app.services.quality_service import find_quality_issues
from app.services.storage_service import get_dataset_file_path
from app.services.validation_service import load_dataset_dataframe

logger = logging.getLogger(__name__)


def process_analysis_job(job_id: str) -> None:
    db = SessionLocal()
    try:
        job = db.get(AnalysisJob, job_id)
        if job is None or job.status != "queued":
            return
        job.status = "running"
        db.commit()

        dataset = db.scalar(
            select(Dataset).where(
                Dataset.id == job.dataset_id,
                Dataset.owner_id == job.owner_id,
            )
        )
        if dataset is None:
            raise ValueError("The dataset is no longer available.")
        version = latest_version(dataset)
        if version is None:
            raise ValueError("The dataset has no uploaded file version.")

        path = get_dataset_file_path(version.file_path)
        dataframe = load_dataset_dataframe(path.read_bytes(), dataset.file_type or "")
        cleaned = clean_dataframe(dataframe)
        results = analyze_dataframe(cleaned)
        issues = find_quality_issues(cleaned)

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
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        job.error_message = None
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Background analysis job %s failed.", job_id)
        job = db.get(AnalysisJob, job_id)
        if job is not None:
            job.status = "failed"
            job.error_message = "Analysis could not be completed. Please retry."
            job.completed_at = datetime.now(timezone.utc)
            try:
                db.commit()
            except SQLAlchemyError:
                db.rollback()
                logger.exception("Could not save failure state for analysis job %s.", job_id)
    finally:
        db.close()
