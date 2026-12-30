import pandas as pd

from app.services.analysis_service import analyze_dataframe
from app.services.processing_service import (
    infer_datetime_format,
    parse_datetime_series,
)


def test_infers_one_explicit_day_month_format_for_the_column():
    values = pd.Series(["13/02/2025", "14/03/2025"])

    inference = infer_datetime_format(values)
    parsed = parse_datetime_series(values, inference.date_format)

    assert inference.date_format == "%d/%m/%Y"
    assert not inference.ambiguous
    assert parsed.dt.strftime("%Y-%m-%d").tolist() == ["2025-02-13", "2025-03-14"]


def test_does_not_guess_when_day_and_month_are_ambiguous():
    values = pd.Series(["01/02/2025", "03/04/2025"])

    inference = infer_datetime_format(values)
    parsed = parse_datetime_series(values, inference.date_format)

    assert inference.date_format is None
    assert inference.ambiguous
    assert parsed.isna().all()


def test_analysis_flags_ambiguous_date_columns_and_keeps_them_categorical():
    result = analyze_dataframe(
        pd.DataFrame(
            {
                "event_date": ["01/02/2025", "03/04/2025"],
                "value": [10, 20],
            }
        )
    )

    date_column = next(column for column in result["columns"] if column["name"] == "event_date")
    assert date_column["inferred_type"] == "categorical"
    assert date_column["date_format_ambiguous"]
    assert any("event_date" in warning for warning in result["analytical_warnings"])


def test_mixed_date_formats_are_flagged_instead_of_parsed_independently():
    values = pd.Series(["13/02/2025", "02/13/2025"])

    inference = infer_datetime_format(values)

    assert inference.date_format is None
    assert inference.ambiguous
