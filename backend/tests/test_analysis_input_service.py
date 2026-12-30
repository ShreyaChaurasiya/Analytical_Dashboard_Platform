from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from app.services import analysis_input_service as service
from app.services.analysis_service import analyze_dataframe
from app.services.validation_service import parse_delimited_file
from app.workers.tasks import (
    _apply_exact_numeric_aggregates,
    _quality_issues_for_input,
)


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

    result = service.load_and_prepare(
        source, "csv", report_progress=progress.append
    )

    assert result.row_count == 4
    assert result.exact_missing_cells == 1
    assert result.exact_missing_by_column == {"category": 0, "value": 1}
    assert len(result.dataframe) == 2
    assert result.sampled is True
    assert result.preparation_summary["numeric_aggregates"]["value"] == {
        "count": 3,
        "sum": 70.0,
    }
    assert progress[-1] == 65


def test_large_file_numeric_aggregates_include_every_batch(tmp_path: Path, monkeypatch):
    source = tmp_path / "large-numeric.csv"
    source.write_text(
        "amount\n" + "\n".join(str(value) for value in range(1, 1101)),
        encoding="utf-8",
    )
    monkeypatch.setattr(service, "MAX_SAMPLE_ROWS", 10)
    monkeypatch.setattr(service, "MAX_SAMPLE_CELLS", 10)
    monkeypatch.setattr(service, "TARGET_CHUNK_CELLS", 1000)

    loaded = service.load_and_prepare(source, "csv")

    assert loaded.sampled
    assert len(loaded.dataframe) == 10
    assert loaded.preparation_summary["numeric_aggregates"]["amount"] == {
        "count": 1100,
        "sum": 605550.0,
    }


def test_non_streaming_formats_are_rejected_above_memory_cap(tmp_path: Path, monkeypatch):
    source = tmp_path / "wide.xlsx"
    source.write_bytes(b"x" * 8)
    monkeypatch.setattr(service, "MAX_NON_STREAMING_ANALYSIS_SIZE", 4)

    with pytest.raises(ValueError, match="larger than 8 MB"):
        service.load_and_prepare(source, "xlsx")


def test_streamed_mixed_numeric_column_uses_full_file_type_inference(
    tmp_path: Path, monkeypatch
):
    source = tmp_path / "mixed.csv"
    rows = ["amount"] + [str(value) for value in range(1099)] + ["unknown"]
    source.write_text("\n".join(rows), encoding="utf-8")
    monkeypatch.setattr(service, "MAX_SAMPLE_ROWS", 20)
    monkeypatch.setattr(service, "MAX_SAMPLE_CELLS", 20)

    loaded = service.load_and_prepare(source, "csv")
    result = analyze_dataframe(
        loaded.dataframe, type_overrides=loaded.type_overrides
    )

    assert loaded.row_count == 1100
    assert loaded.sampled is True
    assert loaded.type_overrides == {"amount": "categorical"}
    assert loaded.preparation_summary["numeric_parseable_values"]["amount"] == 1099
    assert loaded.preparation_summary["numeric_populated_values"]["amount"] == 1100
    assert loaded.preparation_summary["numeric_unparseable_examples"]["amount"] == [
        "unknown"
    ]
    assert loaded.preparation_summary["numeric_aggregates"]["amount"] == {
        "count": 1099,
        "sum": 603351.0,
    }
    assert result["columns"][0]["inferred_type"] == "categorical"
    assert "amount" in loaded.preparation_summary["partially_numeric_columns"]

    confirmed = analyze_dataframe(loaded.dataframe, type_overrides={"amount": "numeric"})
    _apply_exact_numeric_aggregates(
        confirmed, loaded.preparation_summary["numeric_aggregates"]
    )
    assert confirmed["columns"][0]["statistics"]["count"] == 1099
    assert confirmed["columns"][0]["statistics"]["sum"] == 603351.0


def test_full_numeric_counts_sums_and_means_override_sampled_statistics():
    results = {
        "columns": [
            {
                "name": "amount",
                "statistics": {
                    "count": 2,
                    "mean": 12.0,
                    "sum": 24.0,
                    "median": 12.0,
                    "minimum": 10.0,
                    "maximum": 14.0,
                },
            }
        ],
        "measure_summary": {
            "column": "amount",
            "count": 2,
            "mean": 12.0,
            "median": 12.0,
            "minimum": 10.0,
            "maximum": 14.0,
            "sum": 24.0,
        },
    }

    _apply_exact_numeric_aggregates(
        results, {"amount": {"count": 2001, "sum": 2003001.0}}
    )

    statistics = results["columns"][0]["statistics"]
    assert statistics["count"] == 2001
    assert statistics["mean"] == 1001.0
    assert statistics["sum"] == 2003001.0
    assert statistics["median"] == 12.0
    assert results["columns"][0]["statistics_scope"]["median"] == "sample"
    assert results["measure_summary"]["count"] == 2001
    assert results["measure_summary"]["sum"] == 2003001.0
    assert results["measure_summary"]["scope"]["sum"] == "full"
    assert results["measure_summary"]["scope"]["median"] == "sample"


def test_quality_findings_keep_exact_counts_separate_from_sampled_checks():
    analysis_input = SimpleNamespace(
        sampled=True,
        preparation_summary={"partially_numeric_columns": []},
        row_count=100,
        exact_missing_by_column={"amount": 20},
    )
    scope = {"rows_analyzed": 2, "total_rows": 100, "sampled": True}

    issues = _quality_issues_for_input(
        pd.DataFrame({"amount": [10, 10]}), analysis_input, scope
    )
    by_type = {issue["issue_type"]: issue for issue in issues}

    assert "sample" not in by_type["missing_values"]["description"]
    assert "exact count across the full dataset" in by_type["missing_values"]["details"]["scope"].lower()
    assert "sample of 2 of 100 rows" in by_type["duplicate_rows"]["description"]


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


def test_preview_uses_the_same_preparation_as_analysis():
    preview = parse_delimited_file(
        b' amount ,region\n" $1,200 ", N/A\n, North \n',
        "csv",
    )

    assert preview.headers == ["amount", "region"]
    assert preview.preview_rows == [["1200.0", ""], ["", "North"]]
    assert preview.row_count == 2
    assert preview.missing_cells == 2
