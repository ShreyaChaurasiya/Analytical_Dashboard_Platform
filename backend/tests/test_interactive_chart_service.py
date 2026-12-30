import pandas as pd
import pytest

from app.services import interactive_chart_service


def test_streamed_chart_uses_shared_dataset_preparation(tmp_path, monkeypatch):
    source = tmp_path / "source.csv"
    source.write_text(
        'region,amount\n" North ","$1,200"\nNorth,$800\nSouth,N/A\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        interactive_chart_service, "get_dataset_file_path", lambda _: source
    )

    result = interactive_chart_service.build_interactive_chart_from_source(
        "unused.csv",
        "csv",
        {
            "chart_type": "bar",
            "category_column": "region",
            "measure_column": "amount",
            "aggregation": "sum",
            "top_n": 10,
        },
    )

    north = next(point for point in result["points"] if point["label"] == "North")
    assert result["total_rows"] == 3
    assert result["filtered_rows"] == 3
    assert north["value"] == 2000.0
    assert north["count"] == 2


def test_streamed_line_chart_uses_one_date_format_across_all_batches(tmp_path, monkeypatch):
    batches = [
        pd.DataFrame(
            {
                "event_date": ["01/02/2025", "03/04/2025"],
                "value": [1, 2],
            }
        ),
        pd.DataFrame(
            {
                "event_date": ["13/02/2025", "14/03/2025"],
                "value": [3, 4],
            }
        ),
    ]
    monkeypatch.setattr(
        interactive_chart_service, "get_dataset_file_path", lambda _: tmp_path / "source.csv"
    )
    monkeypatch.setattr(
        interactive_chart_service, "_source_batches", lambda *_: iter(batches)
    )

    result = interactive_chart_service.build_interactive_chart_from_source(
        "unused.csv",
        "csv",
        {
            "chart_type": "line",
            "category_column": "event_date",
            "measure_column": "value",
            "aggregation": "sum",
        },
    )

    assert result["filtered_rows"] == 4
    assert [point["label"] for point in result["points"]] == [
        "2025-02-01",
        "2025-02-13",
        "2025-03-14",
        "2025-04-03",
    ]
    assert result["warnings"] == []


def test_streamed_line_chart_warns_and_skips_an_ambiguous_date_column(tmp_path, monkeypatch):
    batches = [
        pd.DataFrame(
            {
                "event_date": ["01/02/2025", "03/04/2025"],
                "value": [1, 2],
            }
        )
    ]
    monkeypatch.setattr(
        interactive_chart_service, "get_dataset_file_path", lambda _: tmp_path / "source.csv"
    )
    monkeypatch.setattr(
        interactive_chart_service, "_source_batches", lambda *_: iter(batches)
    )

    result = interactive_chart_service.build_interactive_chart_from_source(
        "unused.csv",
        "csv",
        {
            "chart_type": "line",
            "category_column": "event_date",
            "measure_column": "value",
            "aggregation": "sum",
        },
    )

    assert result["empty"]
    assert result["points"] == []
    assert any("event_date" in warning for warning in result["warnings"])
