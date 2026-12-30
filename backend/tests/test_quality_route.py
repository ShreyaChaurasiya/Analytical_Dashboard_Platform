from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import quality
from app.models.analysis import Analysis
from app.models.quality_issue import QualityIssue


def test_list_issues_sorts_by_high_medium_low_severity(monkeypatch):
    engine = create_engine("sqlite://")
    Analysis.__table__.create(engine)
    QualityIssue.__table__.create(engine)
    monkeypatch.setattr(quality, "get_owned_dataset", lambda *args: None)

    with Session(engine) as db:
        db.add(Analysis(dataset_id=5, dataset_version_id=1, results={}))
        db.flush()
        db.add_all(
            [
                QualityIssue(
                    dataset_id=5,
                    analysis_id=1,
                    issue_type="low",
                    severity="low",
                    affected_rows=1,
                    description="Low",
                    details={},
                ),
                QualityIssue(
                    dataset_id=5,
                    analysis_id=1,
                    issue_type="medium",
                    severity="medium",
                    affected_rows=1,
                    description="Medium",
                    details={},
                ),
                QualityIssue(
                    dataset_id=5,
                    analysis_id=1,
                    issue_type="high",
                    severity="high",
                    affected_rows=1,
                    description="High",
                    details={},
                ),
            ]
        )
        db.commit()

        issues = quality.list_issues(
            5,
            db=db,
            current_user=SimpleNamespace(id=7),
        )

    assert [issue.severity for issue in issues] == ["high", "medium", "low"]
