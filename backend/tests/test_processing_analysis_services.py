import pandas as pd

from app.services.analysis_service import analyze_dataframe
from app.services.processing_service import prepare_dataframe
from app.services.quality_service import find_quality_issues


def test_preparation_trims_and_safely_parses_numbers_without_changing_identifiers():
    source = pd.DataFrame(
        {
            " amount ": [" $1,200 ", "(€250.50)", "N/A"],
            "postal_code": ["00120", "02110", "10001"],
            "region": [" North ", "South", "NA"],
        }
    )

    prepared = prepare_dataframe(source)

    assert list(prepared.columns) == ["amount", "postal_code", "region"]
    assert prepared["amount"].iloc[0] == 1200
    assert prepared["amount"].iloc[1] == -250.5
    assert pd.isna(prepared["amount"].iloc[2])
    assert prepared["postal_code"].tolist() == ["00120", "02110", "10001"]
    assert prepared["region"].tolist() == ["North", "South", "NA"]
    assert source.columns.tolist()[0] == " amount "


def test_mixed_numeric_values_are_preserved_and_flagged_for_review():
    source = pd.DataFrame({"amount": ["10", "$20", "unknown", "30"]})

    prepared = prepare_dataframe(source)
    issues = find_quality_issues(prepared)
    result = analyze_dataframe(prepared)

    assert prepared["amount"].tolist() == ["10", "$20", "unknown", "30"]
    assert result["columns"][0]["inferred_type"] == "categorical"
    issue = next(item for item in issues if item["issue_type"] == "inconsistent_numeric_values")
    assert issue["affected_rows"] == 1


def test_analysis_excludes_infinite_values_from_histograms_and_flags_them():
    source = pd.DataFrame({"amount": [1.0, 2.0, float("inf"), 4.0, 5.0]})

    result = analyze_dataframe(source)
    issues = find_quality_issues(source)

    assert result["columns"][0]["statistics"]["maximum"] == 5.0
    assert sum(item["count"] for item in result["columns"][0]["histogram"]) == 4
    assert any(item["issue_type"] == "non_finite_numeric_values" for item in issues)
