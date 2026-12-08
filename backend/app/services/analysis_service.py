"""Descriptive statistics and inferred column types."""

import numpy as np
import pandas as pd


def _missing_mask(series: pd.Series) -> pd.Series:
    return series.isna() | series.map(
        lambda value: isinstance(value, str) and not value.strip()
    )


def _numeric_values(series: pd.Series) -> pd.Series:
    values = series.loc[~_missing_mask(series)]
    return pd.to_numeric(values, errors="coerce")


def _looks_like_identifier_name(name: str) -> bool:
    lowered = str(name).strip().casefold()
    return (
        not lowered
        or lowered.isdigit()
        or lowered.startswith("unnamed:")
        or any(term in lowered.split("_") for term in ("id", "uuid", "guid", "hash", "key", "identifier", "code"))
        or lowered.endswith(("id", "uuid", "guid", "hash", "key", "identifier", "code"))
    )


def _semantic_classification(name: str, values: pd.Series, inferred_type: str) -> str:
    """Add dashboard-oriented meaning without changing the base inferred type."""
    lowered_name = str(name).strip().casefold().replace(" ", "_")
    text = values.astype(str).str.strip().str.casefold()
    identifier_terms = ("id", "uuid", "guid", "hash", "key", "identifier", "code")
    if _looks_like_identifier_name(name):
        return "identifier"
    if any(term in lowered_name for term in ("currency", "amount", "revenue", "sales", "price", "cost", "profit", "income")):
        return "currency"
    if any(term in lowered_name for term in ("percent", "percentage", "rate", "ratio")) or (
        len(text) and text.str.endswith("%").all()
    ):
        return "percentage"
    if any(term in lowered_name for term in ("duration", "elapsed", "time_taken", "latency", "seconds", "minutes", "hours")):
        return "duration"
    if any(term in lowered_name for term in ("country", "state", "province", "city", "latitude", "longitude", "postal", "zipcode", "zip_code")):
        return "geographic"
    ordinal_levels = {"very low", "low", "medium", "high", "very high", "poor", "fair", "good", "excellent", "small", "medium", "large"}
    if inferred_type == "categorical" and len(text) >= 2 and text.nunique() <= 7 and set(text.unique()).issubset(ordinal_levels):
        return "ordinal"
    return inferred_type


def _column_type(series: pd.Series) -> tuple[str, pd.Series | None]:
    values = series.loc[~_missing_mask(series)]
    if values.empty:
        return "empty", None

    lowered = values.astype(str).str.strip().str.casefold()
    if lowered.isin({"true", "false", "yes", "no"}).all():
        return "boolean", None

    numeric = pd.to_numeric(values, errors="coerce")
    if numeric.notna().all():
        return "numeric", numeric

    dates = pd.to_datetime(values, errors="coerce", format="mixed", utc=True)
    if dates.notna().all():
        return "datetime", None

    return "categorical", None


def analyze_dataframe(data: pd.DataFrame) -> dict:
    columns = []
    numeric_data: dict[str, pd.Series] = {}
    datetime_data: dict[str, pd.Series] = {}
    missing_cells = 0

    for column in data.columns:
        series = data[column]
        missing_mask = _missing_mask(series)
        missing_count = int(missing_mask.sum())
        missing_cells += missing_count
        non_missing = series.loc[~missing_mask]
        inferred_type, numeric = _column_type(series)
        classification = _semantic_classification(column, non_missing, inferred_type)

        if inferred_type == "datetime":
            datetime_data[str(column)] = pd.to_datetime(
                series, errors="coerce", format="mixed", utc=True
            )

        statistics = None
        histogram = None
        if numeric is not None:
            numeric_data[str(column)] = numeric
            bin_count = min(10, max(1, int(np.ceil(np.sqrt(len(numeric))))))
            counts, edges = np.histogram(numeric.to_numpy(dtype=float), bins=bin_count)
            histogram = [
                {
                    "start": float(edges[index]),
                    "end": float(edges[index + 1]),
                    "count": int(count),
                }
                for index, count in enumerate(counts)
            ]
            statistics = {
                "mean": round(float(numeric.mean()), 4),
                "median": round(float(numeric.median()), 4),
                "minimum": float(numeric.min()),
                "maximum": float(numeric.max()),
                "sum": round(float(numeric.sum()), 4),
            }
            standard_deviation = numeric.std()
            if pd.notna(standard_deviation):
                statistics["standard_deviation"] = round(
                    float(standard_deviation), 4
                )

        value_counts = non_missing.value_counts()
        top_values = [
            {"value": str(value), "count": int(count)}
            for value, count in value_counts.head(5).items()
        ]
        remaining_count = int(value_counts.iloc[5:].sum())
        if remaining_count:
            top_values.append({"value": "Other values", "count": remaining_count})
        columns.append(
            {
                "name": str(column),
                "inferred_type": inferred_type,
                "classification": classification,
                "missing_count": missing_count,
                "unique_count": int(non_missing.nunique()),
                "statistics": statistics,
                "histogram": histogram,
                "top_values": top_values,
            }
        )

    visual_numeric_columns = [name for name in numeric_data if not _looks_like_identifier_name(name)]
    correlation_columns = visual_numeric_columns[:20]
    correlations: dict[str, dict[str, float | None]] = {}
    if len(correlation_columns) > 1:
        numeric_frame = pd.DataFrame(
            {name: numeric_data[name] for name in correlation_columns}
        )
        matrix = numeric_frame.corr(min_periods=2)
        correlations = {
            column: {
                other: (
                    round(float(value), 4) if pd.notna(value) else None
                )
                for other, value in matrix[column].items()
            }
            for column in correlation_columns
        }

    date_column = next(iter(datetime_data), None)
    measure_column = None
    if numeric_data:
        measure_column = next(
            (
                name for name in visual_numeric_columns
                if any(term in name.casefold() for term in (
                    "revenue", "sales", "amount", "total", "value", "price", "cost", "profit"
                ))
            ),
            (visual_numeric_columns[0] if visual_numeric_columns else None),
        )

    trend = []
    if date_column and measure_column:
        trend_frame = pd.DataFrame(
            {
                "date": datetime_data[date_column],
                "value": numeric_data[measure_column],
            }
        ).dropna()
        if not trend_frame.empty:
            span_days = (trend_frame["date"].max() - trend_frame["date"].min()).days
            frequency = "MS" if span_days > 120 else "D"
            grouped = (
                trend_frame.set_index("date")["value"]
                .resample(frequency)
                .agg(["sum", "count"])
                .tail(12)
            )
            trend = [
                {
                    "period": index.strftime("%Y-%m-%d"),
                    "value": round(float(row["sum"]), 4),
                    "count": int(row["count"]),
                }
                for index, row in grouped.iterrows()
                if row["count"]
            ]

    categorical_candidates = []
    for name, series in data.items():
        inferred_type = next((item["inferred_type"] for item in columns if item["name"] == str(name)), None)
        unique_count = int(series.dropna().nunique())
        if inferred_type in {"categorical", "boolean"} and 2 <= unique_count <= min(12, max(2, len(data) // 2)):
            lowered_name = str(name).casefold()
            if not any(term in lowered_name for term in ("id", "uuid", "guid", "hash", "key", "identifier", "code")):
                categorical_candidates.append(str(name))

    stacked_chart = None
    if len(categorical_candidates) >= 2 and measure_column:
        category_column, series_column = categorical_candidates[:2]
        stack_frame = pd.DataFrame({
            "category": data[category_column].astype("string"),
            "series": data[series_column].astype("string"),
            "value": pd.to_numeric(data[measure_column], errors="coerce"),
        }).dropna()
        if not stack_frame.empty:
            grouped = stack_frame.groupby(["category", "series"], sort=False)["value"].sum().reset_index()
            categories = grouped["category"].drop_duplicates().head(12).tolist()
            series_values = grouped["series"].drop_duplicates().head(8).tolist()
            points = []
            for category in categories:
                row = grouped[grouped["category"] == category]
                segments = {
                    str(series_value): round(float(row.loc[row["series"] == series_value, "value"].sum()), 4)
                    for series_value in series_values
                }
                points.append({"category": str(category), "segments": segments})
            stacked_chart = {
                "category_column": category_column,
                "series_column": series_column,
                "measure_column": measure_column,
                "aggregation": "sum",
                "series": [str(value) for value in series_values],
                "points": points,
            }

    return {
        "row_count": len(data),
        "column_count": len(data.columns),
        "missing_cells": missing_cells,
        "duplicate_rows": int(data.duplicated().sum()),
        "columns": columns,
        "correlations": correlations,
        "date_column": date_column,
        "measure_column": measure_column,
        "trend": trend,
        "stacked_chart": stacked_chart,
    }
