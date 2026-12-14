from pathlib import Path

import pandas as pd
import pytest

from app.services import analysis_input_service as service
from app.services.analysis_service import analyze_dataframe


def test_large_csv_path_streams_and_keeps_exact_missing_counts(tmp_path: Path, monkeypatch):
    source = tmp_path / "records.csv"
    source.write_text(
        "category,value\n"
        + "north,10\n"
        + "south,20\n"
        + "north,\n"
        + "east,40\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(service, "MAX_NON_STREAMING_ANALYSIS_SIZE", 1)
    monkeypatch.setattr(service, "MAX_SAMPLE_ROWS", 2)
    monkeypatch.setattr(service, "MAX_SAMPLE_CELLS", 4)
    progress = []

    result = service.load_analysis_input(
        source, "csv", report_progress=progress.append
    )

    assert result.row_count == 4
    assert result.exact_missing_cells == 1
    assert result.exact_missing_by_column == {"category": 0, "value": 1}
    assert len(result.dataframe) == 2
    assert result.sampled is True
    assert progress[-1] == 65


def test_non_streaming_formats_are_rejected_above_memory_cap(tmp_path: Path, monkeypatch):
    source = tmp_path / "wide.xlsx"
    source.write_bytes(b"x" * 8)
    monkeypatch.setattr(service, "MAX_NON_STREAMING_ANALYSIS_SIZE", 4)

    with pytest.raises(ValueError, match="larger than 8 MB"):
        service.load_analysis_input(source, "xlsx")


def test_streamed_mixed_numeric_column_uses_full_file_type_inference(
    tmp_path: Path, monkeypatch
):
    source = tmp_path / "mixed.csv"
    rows = ["amount"] + [str(value) for value in range(1099)] + ["unknown"]
    source.write_text("\n".join(rows), encoding="utf-8")
    monkeypatch.setattr(service, "MAX_SAMPLE_ROWS", 20)
    monkeypatch.setattr(service, "MAX_SAMPLE_CELLS", 20)

    loaded = service.load_analysis_input(source, "csv")
    result = analyze_dataframe(
        loaded.dataframe, type_overrides=loaded.type_overrides
    )

    assert loaded.row_count == 1100
    assert loaded.sampled is True
    assert loaded.type_overrides == {"amount": "categorical"}
    assert loaded.preparation_summary["numeric_parseable_values"]["amount"] == 1099
    assert loaded.preparation_summary["numeric_populated_values"]["amount"] == 1100
    assert result["columns"][0]["inferred_type"] == "categorical"
    assert "amount" in loaded.preparation_summary["partially_numeric_columns"]


def test_analysis_selects_mean_for_rate_trends_and_exposes_chart_metadata():
    data = pd.DataFrame(
        {
            "date": ["2024-01-01", "2024-07-01"],
            "conversion_rate": [10.0, 30.0],
        }
    )

    result = analyze_dataframe(data)

    assert result["trend_aggregation"] == "mean"
    assert result["trend"][0]["value"] == 10.0
    assert result["trend"][-1]["value"] == 30.0
    assert result["columns"][1]["classification"] == "percentage"
    assert result["columns"][1]["histogram"]
