import pandas as pd

from app.services.analysis_service import analyze_dataframe


def test_analysis_reports_counts_types_and_sample_statistics():
    frame = pd.DataFrame(
        {
            "rain_mm": ["10", "20", "", "30"],
            "station": ["A", "A", "B", "C"],
        }
    )

    result = analyze_dataframe(frame)

    assert result["row_count"] == 4
    assert result["column_count"] == 2
    assert result["missing_cells"] == 1
    assert result["duplicate_rows"] == 0
    assert result["columns"][0]["inferred_type"] == "numeric"
    assert result["columns"][0]["missing_count"] == 1
    assert result["columns"][1]["top_values"][0] == {"value": "A", "count": 2}


def test_analysis_builds_numeric_correlations():
    result = analyze_dataframe(
        pd.DataFrame({"x": [1, 2, 3], "y": [2, 4, 6], "group": ["a", "b", "c"]})
    )

    assert result["correlations"]["x"]["y"] == 1.0
