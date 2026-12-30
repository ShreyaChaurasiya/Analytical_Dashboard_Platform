from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.api.routes.dashboard import _quality_score_summary, _report_count_query


def test_quality_score_penalizes_missing_duplicates_and_invalid_values():
    dataset = SimpleNamespace(
        id=1,
        name="Sales",
        original_filename="sales.csv",
        file_type="csv",
        file_size=100,
        status="ready",
        created_at=datetime.now(timezone.utc),
        versions=[
            SimpleNamespace(
                version_number=1,
                row_count=10,
                column_count=2,
                missing_cells=2,
            )
        ],
    )
    analysis = SimpleNamespace(
        results={"duplicate_rows": 1, "analysis_scope": {"sampled": False}}
    )
    issues = [
        SimpleNamespace(
            issue_type="inconsistent_numeric_values",
            affected_rows=2,
            details={},
        )
    ]

    summary = _quality_score_summary(dataset, analysis, issues)

    assert summary["score"] == 70
    assert summary["missing_penalty"] == 10
    assert summary["duplicate_penalty"] == 10
    assert summary["invalid_penalty"] == 10


def test_selected_dataset_report_count_query_filters_to_that_dataset():
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE datasets (id INTEGER, owner_id INTEGER)"))
        connection.execute(text("CREATE TABLE reports (id INTEGER, dataset_id INTEGER)"))
        connection.execute(
            text("INSERT INTO datasets (id, owner_id) VALUES (1, 7), (2, 7), (3, 8)")
        )
        connection.execute(
            text("INSERT INTO reports (id, dataset_id) VALUES (1, 1), (2, 1), (3, 2), (4, 3)")
        )

    with Session(engine) as db:
        selected_count = db.scalar(_report_count_query(7, 2))
        account_count = db.scalar(_report_count_query(7))

    assert selected_count == 1
    assert account_count == 3
