import pandas as pd

from app.services.quality_service import find_quality_issues


def test_quality_reports_missing_values_and_duplicate_rows():
    frame = pd.DataFrame(
        {"station": ["north", "north", "", "south"], "rain_mm": [1, 1, 3, None]}
    )

    issues = find_quality_issues(frame)
    by_type = {issue["issue_type"]: issue for issue in issues}

    assert by_type["missing_values"]["details"]["missing_count"] == 1
    assert by_type["duplicate_rows"]["affected_rows"] == 1


def test_quality_uses_iqr_for_numeric_outliers():
    issues = find_quality_issues(
        pd.DataFrame({"measurement": [10, 11, 12, 13, 14, 100]})
    )

    outlier = next(issue for issue in issues if issue["issue_type"] == "numeric_outliers")
    assert outlier["affected_rows"] == 1
    assert outlier["details"]["method"] == "1.5 times the interquartile range"
