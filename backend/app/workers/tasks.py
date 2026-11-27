"""Background dataset analysis tasks."""

import csv
import hashlib
import logging
import random
from pathlib import Path

import pandas as pd
from app.celery_app import celery_app
from app.db.session import SessionLocal
from app.models.analysis import Analysis
from app.models.dataset import Dataset
from app.models.dataset_version import DatasetVersion
from app.models.job import Job
from app.models.quality_issue import QualityIssue
from app.models.user import User  # Register the user FK table in worker processes.
from app.services.analysis_service import analyze_dataframe
from app.services.quality_service import find_quality_issues
from app.services.job_service import finish_job, mark_job_running, update_job_progress
from app.services.storage_service import dataset_file_path
from app.services.validation_service import MAX_DATASET_COLUMNS, MAX_DATASET_ROWS, load_dataset_dataframe

logger = logging.getLogger(__name__)
ANALYSIS_SAMPLE_ROWS = 10_000
CHUNK_ROWS = 20_000


def _chunks(path: Path, file_type: str):
    """Yield bounded frames for the formats with reliable batch readers."""
    normalized = file_type.lower().lstrip(".")
    if normalized in {"csv", "tsv", "txt"}:
        delimiter = {"csv": ",", "tsv": "\t"}.get(normalized)
        if delimiter is None:
            with path.open("r", encoding="utf-8-sig", newline="") as source:
                try:
                    delimiter = csv.Sniffer().sniff(
                        source.read(65_536), delimiters=",\t;|"
                    ).delimiter
                except csv.Error as error:
                    raise ValueError("Delimited text needs comma, tab, semicolon, or pipe separators.") from error
        yield from pd.read_csv(
            path, sep=delimiter, dtype=str, keep_default_na=False, chunksize=CHUNK_ROWS
        )
        return

    if normalized in {"parquet", "feather", "orc"}:
        import pyarrow as pa
        import pyarrow.ipc as ipc
        import pyarrow.orc as orc
        import pyarrow.parquet as parquet

        if normalized == "parquet":
            reader = parquet.ParquetFile(path)
            for batch in reader.iter_batches(batch_size=CHUNK_ROWS):
                yield batch.to_pandas()
        elif normalized == "feather":
            # Feather v2 is Arrow IPC; read record batches through a memory map.
            with pa.memory_map(str(path), "r") as source:
                reader = ipc.open_file(source)
                for batch_index in range(reader.num_record_batches):
                    yield reader.get_batch(batch_index).to_pandas()
        else:
            reader = orc.ORCFile(path)
            # PyArrow exposes ORC one stripe at a time as a RecordBatch.
            for stripe_index in range(reader.nstripes):
                yield reader.read_stripe(stripe_index).to_pandas()
        return

    # Other supported formats do not have a chunk reader in the current stack.
    # They remain compatible, but use the existing bounded-by-upload-limit loader.
    yield load_dataset_dataframe(path.read_bytes(), normalized)


def _stable_row_digest(row: tuple) -> bytes:
    """Build a stable digest for exact duplicate tracking across chunks."""
    values = []
    for value in row:
        if pd.isna(value):
            values.append(["null", None])
        elif hasattr(value, "isoformat"):
            values.append([type(value).__name__, value.isoformat()])
        elif isinstance(value, bytes):
            values.append(["bytes", value.hex()])
        else:
            values.append([type(value).__name__, str(value)])
    import json

    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).digest()


def _collect_dataset(path: Path, file_type: str, expected_rows: int | None, job_id: str, task) -> tuple[pd.DataFrame, dict, int, int]:
    rng = random.Random(job_id)
    sample: list[tuple] = []
    columns: list[str] | None = None
    missing_by_column: dict[str, int] = {}
    row_digests: set[bytes] = set()
    duplicate_rows = 0
    row_count = 0

    for frame in _chunks(path, file_type):
        if frame.empty:
            continue
        headers = [str(column).strip() for column in frame.columns]
        if any(not header for header in headers) or len({h.casefold() for h in headers}) != len(headers):
            raise ValueError("Every column needs a unique, non-empty name.")
        if columns is None:
            columns = headers
            if len(columns) > MAX_DATASET_COLUMNS:
                raise ValueError(f"Files may contain at most {MAX_DATASET_COLUMNS:,} columns.")
            missing_by_column = dict.fromkeys(columns, 0)
        elif headers != columns:
            raise ValueError("The dataset columns changed while the file was being read.")
        frame.columns = columns

        mask = frame.isna() | frame.map(lambda value: isinstance(value, str) and not value.strip())
        for column in columns:
            missing_by_column[column] += int(mask[column].sum())

        for row in frame.itertuples(index=False, name=None):
            row_count += 1
            if row_count > MAX_DATASET_ROWS:
                raise ValueError(f"Files may contain at most {MAX_DATASET_ROWS:,} data rows.")
            digest = _stable_row_digest(row)
            if digest in row_digests:
                duplicate_rows += 1
            else:
                row_digests.add(digest)
            if len(sample) < ANALYSIS_SAMPLE_ROWS:
                sample.append(row)
            else:
                replacement = rng.randrange(row_count)
                if replacement < ANALYSIS_SAMPLE_ROWS:
                    sample[replacement] = row

        if expected_rows and expected_rows > 0:
            progress = min(89, 10 + int(79 * row_count / expected_rows))
        else:
            progress = min(89, 10 + row_count // CHUNK_ROWS)
        task.update_state(state="PROGRESS", meta={"progress": progress})
        with SessionLocal() as progress_db:
            update_job_progress(progress_db, job_id, progress)
            progress_db.commit()

    if not columns or row_count == 0:
        raise ValueError("Add at least one data row after the column headings.")
    return pd.DataFrame.from_records(sample, columns=columns), missing_by_column, duplicate_rows, row_count


@celery_app.task(bind=True, name="app.workers.tasks.analyze_dataset")
def analyze_dataset(self, job_id: str) -> dict:
    """Analyze a pinned dataset version and persist results and quality issues."""
    try:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if job is None:
                return {"status": "missing"}
            job = mark_job_running(db, job_id)
            if job is None or job.status in {"done", "failed"}:
                return {"status": job.status if job else "missing"}
            db.commit()
            dataset_id = job.dataset_id
            version_id = job.dataset_version_id

        with SessionLocal() as db:
            dataset = db.get(Dataset, dataset_id)
            version = db.get(DatasetVersion, version_id)
            if dataset is None or version is None or version.dataset_id != dataset.id:
                raise ValueError("The dataset version for this job is no longer available.")
            if not dataset.file_type:
                raise ValueError("The dataset file type is missing.")
            with dataset_file_path(version.file_path) as path:
                sample, missing_by_column, duplicate_count, row_count = _collect_dataset(
                    path, dataset.file_type, version.row_count, job_id, self
                )

            results = analyze_dataframe(sample)
            results.update(
                row_count=row_count,
                missing_cells=sum(missing_by_column.values()),
                duplicate_rows=duplicate_count,
                statistics_are_sampled=row_count > len(sample),
                sampled_row_count=len(sample),
            )
            for column in results["columns"]:
                column["missing_count"] = missing_by_column.get(column["name"], 0)

            issues = find_quality_issues(sample)
            missing_issues = []
            for name, count in missing_by_column.items():
                if not count:
                    continue
                percentage = round(count / row_count * 100, 2)
                missing_issues.append(
                    {
                        "issue_type": "missing_values",
                        "column_name": name,
                        "severity": "high" if percentage >= 50 else "medium",
                        "affected_rows": count,
                        "description": f"{count} of {row_count} rows ({percentage}%) have a missing value.",
                        "details": {"missing_count": count, "row_count": row_count, "percentage": percentage},
                    }
                )
            issues = [issue for issue in issues if issue["issue_type"] not in {"missing_values", "duplicate_rows"}]
            issues.extend(missing_issues)
            if duplicate_count:
                issues.append(
                    {
                        "issue_type": "duplicate_rows",
                        "column_name": None,
                        "severity": "medium",
                        "affected_rows": duplicate_count,
                        "description": f"{duplicate_count} duplicate rows were found.",
                        "details": {"duplicate_rows": duplicate_count},
                    }
                )
            for issue in issues:
                if issue["issue_type"] == "numeric_outliers":
                    observed_outliers = issue["affected_rows"]
                    estimated_outliers = round(observed_outliers / len(sample) * row_count)
                    issue["affected_rows"] = estimated_outliers
                    issue["description"] = (
                        f"About {estimated_outliers} values are estimated to fall outside the 1.5×IQR range; "
                        f"{observed_outliers} were found in the sample."
                    )
                    issue["details"].update(
                        {
                            "sampled_row_count": len(sample),
                            "total_row_count": row_count,
                            "sample_outlier_count": observed_outliers,
                            "estimated_affected_rows": estimated_outliers,
                            "sample_based": True,
                        }
                    )

            analysis = Analysis(
                dataset_id=dataset.id,
                dataset_version_id=version.id,
                results=results,
            )
            db.add(analysis)
            db.flush()
            db.add_all(
                [QualityIssue(dataset_id=dataset.id, analysis_id=analysis.id, **issue) for issue in issues]
            )
            finish_job(db, job_id)
            db.commit()
            self.update_state(state="SUCCESS", meta={"progress": 100, "analysis_id": analysis.id})
            return {"status": "done", "analysis_id": analysis.id}
    except Exception as error:
        logger.exception("Dataset analysis job %s failed.", job_id)
        with SessionLocal() as db:
            error_message = (
                str(error)[:1000]
                if isinstance(error, ValueError)
                else "Analysis failed while reading or processing this dataset. Check the file and worker logs."
            )
            finish_job(db, job_id, error=error_message)
            db.commit()
        raise
