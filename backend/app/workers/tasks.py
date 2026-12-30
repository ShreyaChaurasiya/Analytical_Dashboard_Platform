"""Celery tasks for background dataset processing."""

import logging

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.analysis import Analysis
from app.models.dataset import Dataset
from app.models.dataset_version import DatasetVersion
from app.models.job import Job
from app.models.quality_issue import QualityIssue
from app.models.user import User  # noqa: F401 - registers foreign-key target metadata
from app.services.analysis_input_service import load_and_prepare
from app.services.analysis_service import analyze_dataframe
from app.services.job_service import mark_finished, mark_running, update_progress
from app.services.quality_service import find_quality_issues
from app.services.storage_service import get_dataset_file_path
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def _quality_issues_for_input(dataframe, analysis_input, scope: dict) -> list[dict]:
    issues = find_quality_issues(dataframe)
    partial_numeric_columns = set(
        analysis_input.preparation_summary.get("partially_numeric_columns", [])
    )
    if partial_numeric_columns:
        issues = [
            issue
            for issue in issues
            if not (
                issue["issue_type"] == "inconsistent_numeric_values"
                and issue["column_name"] in partial_numeric_columns
            )
        ]
        parseable = analysis_input.preparation_summary.get(
            "numeric_parseable_values", {}
        )
        populated = analysis_input.preparation_summary.get(
            "numeric_populated_values", {}
        )
        examples = analysis_input.preparation_summary.get(
            "numeric_unparseable_examples", {}
        )
        for column_name in sorted(partial_numeric_columns):
            valid_count = int(parseable.get(column_name, 0))
            populated_count = int(populated.get(column_name, 0))
            invalid_count = max(0, populated_count - valid_count)
            issues.append(
                {
                    "issue_type": "inconsistent_numeric_values",
                    "column_name": column_name,
                    "severity": "medium",
                    "affected_rows": invalid_count,
                    "description": (
                        f"{invalid_count} of {populated_count} populated values could not be read "
                        "as numbers; the column was kept unchanged for review."
                    ),
                    "details": {
                        "numeric_values": valid_count,
                        "unparsed_values": invalid_count,
                        "populated_values": populated_count,
                        "unreadable_examples": examples.get(column_name, []),
                        "suggested_action": "Confirm numeric conversion to analyze parseable values; unreadable values are excluded.",
                        "scope": "Exact count across the full dataset.",
                    },
                }
            )
    if not analysis_input.sampled:
        return issues

    # Missing counts were accumulated over every batch; the other findings come
    # from the bounded sample and are labeled as such for downstream readers.
    issues = [issue for issue in issues if issue["issue_type"] != "missing_values"]
    row_count = analysis_input.row_count
    for column_name, missing_count in analysis_input.exact_missing_by_column.items():
        if not missing_count:
            continue
        percentage = round(missing_count / max(1, row_count) * 100, 2)
        issues.append(
            {
                "issue_type": "missing_values",
                "column_name": column_name,
                "severity": "high" if percentage >= 50 else "medium",
                "affected_rows": missing_count,
                "description": (
                    f"{missing_count} of {row_count} rows ({percentage}%) have a missing value."
                ),
                "details": {
                    "missing_count": missing_count,
                    "row_count": row_count,
                    "percentage": percentage,
                    "scope": "Exact count across the full dataset.",
                },
            }
        )
    exact_issue_types = {"missing_values", "inconsistent_numeric_values"}
    for issue in issues:
        issue["details"] = {
            **(issue.get("details") or {}),
            "analysis_scope": scope,
        }
        if issue["issue_type"] not in exact_issue_types:
            issue["description"] += (
                f" Checked in a sample of {scope['rows_analyzed']:,} of "
                f"{scope['total_rows']:,} rows."
            )
    return issues


def _apply_exact_numeric_aggregates(
    results: dict,
    numeric_aggregates: dict[str, dict[str, int | float]],
) -> None:
    for column in results.get("columns", []):
        name = column["name"]
        aggregate = numeric_aggregates.get(name)
        statistics = column.get("statistics")
        if not statistics:
            continue
        sampled_metrics = {
            "median": "sample",
            "minimum": "sample",
            "maximum": "sample",
            "variance": "sample",
            "first_quartile": "sample",
            "third_quartile": "sample",
            "standard_deviation": "sample",
        }
        if aggregate:
            count = int(aggregate["count"])
            total = float(aggregate["sum"])
            statistics.update(
                count=count,
                mean=round(total / count, 4) if count else 0,
                sum=round(total, 4),
            )
            column["statistics_scope"] = {
                **sampled_metrics,
                "count": "full",
                "mean": "full",
                "sum": "full",
            }
        else:
            column["statistics_scope"] = {
                key: "sample"
                for key in statistics
            }

    summary = results.get("measure_summary")
    if summary:
        aggregate = numeric_aggregates.get(summary["column"])
        if aggregate:
            count = int(aggregate["count"])
            total = float(aggregate["sum"])
            summary.update(
                count=count,
                mean=round(total / count, 4) if count else 0,
                sum=round(total, 4),
            )
        summary["scope"] = {
            metric: (
                "full"
                if metric in {"count", "mean", "sum"} and aggregate
                else "sample"
            )
            for metric in ("count", "mean", "median", "minimum", "maximum", "sum")
        }


@celery_app.task(name="app.workers.tasks.process_analysis_job", bind=True)
def process_analysis_job(self, job_id: str, target_column: str | None = None) -> None:
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        if job is None or job.status in {"done", "failed"}:
            return
        job.celery_task_id = self.request.id
        mark_running(db, job)
        dataset = db.get(Dataset, job.dataset_id)
        version = db.get(DatasetVersion, job.dataset_version_id)
        if dataset is None or version is None:
            raise ValueError("The dataset version for this job is no longer available.")
        path = get_dataset_file_path(version.file_path)
        if not path.is_file():
            raise ValueError("The stored dataset file is unavailable.")

        data = load_and_prepare(
            path,
            dataset.file_type or "",
            report_progress=lambda value: update_progress(db, job, value),
        )
        analysis_scope = {
            "method": "sample" if data.sampled else "full",
            "total_rows": data.row_count,
            "rows_analyzed": len(data.dataframe),
            "sampled": data.sampled,
            "exact_metrics": [
                "row_count",
                "missing_cells",
                "per_column_missing_counts",
                "numeric_counts",
                "numeric_sums",
                "numeric_means",
            ],
            "sample_metrics": (
                [
                    "column_medians_and_extrema",
                    "column_unique_counts",
                    "histograms",
                    "top_values",
                    "correlations",
                    "trends",
                    "measure_summary_median_and_extrema",
                    "duplicate_rows",
                    "outlier_checks",
                    "categorical_distributions",
                    "chart_breakdowns",
                    "target_class_counts",
                    "non_overview_insights",
                ]
                if data.sampled
                else []
            ),
        }
        update_progress(db, job, 70)
        prepared_dataframe = data.dataframe
        results = analyze_dataframe(
            prepared_dataframe,
            type_overrides={**data.type_overrides, **(dataset.column_type_overrides or {})},
            target_column=target_column,
        )
        if data.sampled:
            _apply_exact_numeric_aggregates(
                results,
                data.preparation_summary.get("numeric_aggregates", {}),
            )
            for column in results["columns"]:
                column["unique_count_scope"] = "sample"
                column["histogram_scope"] = "sample"
                column["top_values_scope"] = "sample"
            if results.get("measure_summary"):
                analysis_scope["measure_summary_scope"] = results[
                    "measure_summary"
                ]["scope"]
            for key in (
                "correlations",
                "trend",
                "stacked_chart",
                "segment_charts",
                "measure_segment_charts",
                "feature_distribution_charts",
                "class_feature_charts",
                "axis_charts",
                "target",
            ):
                if results.get(key):
                    analysis_scope.setdefault("sampled_result_fields", []).append(key)
            for insight in results.get("insights", []):
                insight["scope"] = (
                    "full" if insight["kind"] == "overview" else "sample"
                )
                if insight["kind"] == "overview":
                    insight["text"] = (
                        f"The dataset contains {data.row_count:,} records across "
                        f"{len(data.dataframe.columns)} columns."
                    )
        results["row_count"] = data.row_count
        results["missing_cells"] = data.exact_missing_cells
        results["analysis_scope"] = analysis_scope
        results["preparation_summary"] = data.preparation_summary
        for column in results["columns"]:
            if column["name"] in data.exact_missing_by_column:
                column["missing_count"] = data.exact_missing_by_column[column["name"]]
                column["missing_percentage"] = round(
                    data.exact_missing_by_column[column["name"]] / max(1, data.row_count) * 100,
                    2,
                )

        update_progress(db, job, 84)
        issues = _quality_issues_for_input(prepared_dataframe, data, analysis_scope)
        analysis = Analysis(
            dataset_id=dataset.id,
            dataset_version_id=version.id,
            results=results,
        )
        db.add(analysis)
        db.flush()
        db.add_all(
            [
                QualityIssue(dataset_id=dataset.id, analysis_id=analysis.id, **issue)
                for issue in issues
            ]
        )
        job.analysis_id = analysis.id
        job.status = "done"
        job.progress = 100
        from datetime import datetime, timezone

        job.finished_at = datetime.now(timezone.utc)
        job.error = None
        db.commit()
    except Exception as error:
        db.rollback()
        logger.exception("Analysis job %s failed.", job_id)
        job = db.scalar(select(Job).where(Job.id == job_id))
        if job is not None and job.status not in {"done", "failed"}:
            public_error = (
                str(error) or "The dataset could not be analyzed."
                if isinstance(error, (ValueError, UnicodeError))
                else "Analysis failed because of an unexpected processing error. Please try again."
            )
            mark_finished(db, job, error=public_error)
    finally:
        db.close()
