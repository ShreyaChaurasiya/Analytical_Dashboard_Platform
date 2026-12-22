"""Apply dashboard filters and build a single guided chart in one pass."""

import math
import random
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.analysis_input_service import (
    MAX_ANALYSIS_FILE_SIZE,
    MAX_DATASET_ROWS,
    MAX_NON_STREAMING_ANALYSIS_SIZE,
    _iter_batches,
    _text_delimiter,
)
from app.services.processing_service import prepare_dataframe_with_report
from app.services.processing_service import parse_numeric_value
from app.services.storage_service import get_dataset_file_path
from app.services.validation_service import load_dataset_dataframe


_STREAMING_TYPES = {"csv", "tsv", "txt", "parquet", "orc"}
_CHART_BATCH_ROWS = 25_000
_MAX_CATEGORY_GROUPS = 25_000


def _numeric(series: pd.Series) -> pd.Series:
    parsed = pd.to_numeric(series.map(parse_numeric_value), errors="coerce")
    return parsed.where(np.isfinite(parsed))


def _filtered_frame(data: pd.DataFrame, request: dict, overrides: dict[str, str]) -> tuple[pd.DataFrame, list[str]]:
    filtered = data.copy()
    selected_columns = [
        request.get(key)
        for key in ("category_column", "series_column", "date_column", "measure_column", "x_column", "y_column", "z_column")
        if request.get(key)
    ]
    for column, selection in (request.get("filters") or {}).items():
        if column not in filtered.columns or not selection:
            continue
        series = filtered[column]
        if isinstance(selection, list):
            filtered = filtered[series.astype("string").isin([str(value) for value in selection])]
        elif isinstance(selection, dict):
            if "values" in selection:
                filtered = filtered[series.astype("string").isin([str(value) for value in selection["values"]])]
            if "min" in selection and selection["min"] not in (None, ""):
                numeric = _numeric(filtered[column])
                filtered = filtered[numeric >= float(selection["min"])]
            if "max" in selection and selection["max"] not in (None, ""):
                numeric = _numeric(filtered[column])
                filtered = filtered[numeric <= float(selection["max"])]
            if selection.get("start"):
                dates = pd.to_datetime(filtered[column], errors="coerce", format="mixed", utc=True)
                filtered = filtered[dates >= pd.to_datetime(selection["start"], utc=True)]
            if selection.get("end"):
                dates = pd.to_datetime(filtered[column], errors="coerce", format="mixed", utc=True)
                end = pd.to_datetime(selection["end"], utc=True)
                if isinstance(selection["end"], str) and len(selection["end"].strip()) == 10:
                    filtered = filtered[dates < end + pd.Timedelta(days=1)]
                else:
                    filtered = filtered[dates <= end]
        else:
            filtered = filtered[series.astype("string") == str(selection)]

    if request.get("exclude_missing"):
        for column in selected_columns:
            values = filtered[column]
            if overrides.get(column) == "numeric" or column in {request.get("measure_column"), request.get("x_column"), request.get("y_column"), request.get("z_column")}:
                filtered = filtered[_numeric(values).notna()]
            elif overrides.get(column) == "datetime" or column == request.get("date_column"):
                filtered = filtered[pd.to_datetime(values, errors="coerce", format="mixed", utc=True).notna()]
            else:
                filtered = filtered[values.notna() & values.astype("string").str.strip().ne("")]
    return filtered, selected_columns


def _aggregate(series: pd.Series, aggregation: str) -> float:
    values = _numeric(series).dropna()
    if aggregation == "average":
        return float(values.mean()) if len(values) else 0.0
    if aggregation == "sum":
        return float(values.sum())
    return float(len(values))


def _limit_and_sort(points: list[dict], request: dict) -> list[dict]:
    descending = request.get("sort_direction", "descending") == "descending"
    sort_key = "value" if request.get("sort_by", "value") == "value" else "label"
    points.sort(key=lambda item: item.get(sort_key, 0), reverse=descending)
    top_n = int(request.get("top_n", 10))
    if len(points) <= top_n:
        return points
    visible = points[:top_n]
    if request.get("include_other", True):
        rest = points[top_n:]
        other_count = sum(int(item.get("count", 0)) for item in rest)
        average_weight = sum(int(item.get("aggregation_count", item.get("count", 0))) for item in rest)
        if request.get("aggregation") == "average" and average_weight:
            other_value = sum(
                float(item.get("value", 0)) * int(item.get("aggregation_count", item.get("count", 0)))
                for item in rest
            ) / average_weight
        else:
            other_value = sum(float(item.get("value", 0)) for item in rest)
        visible.append({
            "label": "Other",
            "value": round(other_value, 4),
            "count": other_count,
        })
    return visible


def build_interactive_chart(
    data: pd.DataFrame,
    request: dict,
    *,
    type_overrides: dict[str, str] | None = None,
) -> dict:
    """Return chart data and row counts, including an empty result without error."""
    overrides = type_overrides or {}
    chart_type = request["chart_type"]
    total_rows = len(data)
    filtered, chart_columns = _filtered_frame(data, request, overrides)
    filtered_rows = len(filtered)
    result = {
        "chart_type": chart_type,
        "title": request.get("title") or "",
        "total_rows": total_rows,
        "filtered_rows": filtered_rows,
        "empty": filtered_rows == 0,
        "points": [],
        "columns": chart_columns,
        "aggregation": request.get("aggregation", "count"),
        "warnings": [],
    }
    if filtered.empty:
        return result

    if chart_type == "histogram":
        measure = request.get("measure_column")
        if not measure or measure not in data.columns:
            raise ValueError("Choose a numeric column for the histogram.")
        values = _numeric(filtered[measure]).dropna()
        if not len(values):
            result["empty"] = True
            return result
        bins = min(20, max(1, int(math.ceil(math.sqrt(len(values))))))
        counts, edges = np.histogram(values.to_numpy(dtype=float), bins=bins)
        result["points"] = [
            {"label": f"{edges[index]:g}–{edges[index + 1]:g}", "value": int(count), "count": int(count)}
            for index, count in enumerate(counts)
        ]
        result["measure_column"] = measure
        return result

    if chart_type == "scatter":
        x_column, y_column, z_column = request.get("x_column"), request.get("y_column"), request.get("z_column")
        if not x_column or not y_column or x_column not in data.columns or y_column not in data.columns:
            raise ValueError("Choose two numeric columns for the scatter plot.")
        x, y = _numeric(filtered[x_column]), _numeric(filtered[y_column])
        coordinates = {"x": x, "y": y}
        if z_column:
            if z_column not in data.columns:
                raise ValueError("Choose a numeric Z-axis column from this dataset.")
            coordinates["z"] = _numeric(filtered[z_column])
        valid = pd.DataFrame(coordinates).dropna()
        if len(valid) > 5000:
            valid = valid.iloc[np.linspace(0, len(valid) - 1, 5000, dtype=int)]
        result.update({"x_column": x_column, "y_column": y_column, "z_column": z_column, "points": valid.to_dict("records"), "empty": valid.empty})
        return result

    category = request.get("category_column") or request.get("date_column")
    if not category or category not in data.columns:
        raise ValueError("Choose a column that matches this chart type.")
    series_column = request.get("series_column") if chart_type == "bar" else None
    if series_column and (series_column not in data.columns or series_column == category):
        raise ValueError("Choose a different valid column for the chart breakdown.")
    if chart_type == "donut":
        unique_count = int(filtered[category].nunique(dropna=True))
        if unique_count > 6:
            raise ValueError("Share of total works best with six categories or fewer. Choose another column.")
        measure = None
    elif chart_type == "bar":
        unique_count = int(filtered[category].nunique(dropna=True))
        if unique_count >= 1000:
            result["warnings"].append(
                f"{category} has thousands of categories. The chart groups the remaining categories as Other."
            )
            request = {**request, "include_other": True}

    measure = request.get("measure_column")
    if measure and measure not in data.columns:
        raise ValueError("Choose a numeric measure from this dataset.")
    working = filtered.copy()
    if chart_type == "line":
        dates = pd.to_datetime(working[category], errors="coerce", format="mixed", utc=True)
        working = working.assign(__chart_date=dates).dropna(subset=["__chart_date"])
        if working.empty:
            result["empty"] = True
            return result
        span = (working["__chart_date"].max() - working["__chart_date"].min()).days
        frequency = "MS" if span > 90 else "D"
        grouper = working["__chart_date"].dt.tz_localize(None).dt.to_period("M" if frequency == "MS" else "D")
        working = working.assign(__chart_period=grouper.astype(str))
        group_column = "__chart_period"
    else:
        working["__chart_category"] = working[category].astype("string").fillna("(blank)")
        group_column = "__chart_category"

    points = []
    group_fields = [group_column]
    if series_column:
        working["__chart_series"] = working[series_column].astype("string").fillna("(blank)")
        group_fields.append("__chart_series")
    for group_key, group in working.groupby(group_fields if len(group_fields) > 1 else group_column, sort=False):
        label, series_label = group_key if isinstance(group_key, tuple) else (group_key, None)
        if measure:
            value = _aggregate(group[measure], request.get("aggregation", "sum"))
            aggregation_count = int(_numeric(group[measure]).notna().sum())
        else:
            value = float(len(group))
            aggregation_count = len(group)
        point = {"label": str(label), "value": round(value, 4), "count": int(len(group)), "aggregation_count": aggregation_count}
        if series_label is not None:
            point["series"] = str(series_label)
        points.append(point)
    if chart_type == "line":
        points.sort(key=lambda item: item["label"])
    else:
        points = _limit_and_sort(points, request)
    if chart_type == "donut" and len(points) > 6:
        points = points[:5] + [{"label": "Other", "value": sum(point["value"] for point in points[5:]), "count": sum(point["count"] for point in points[5:])}]
    result.update({"category_column": category, "measure_column": measure, "points": points, "empty": not points})
    return result


def _source_batches(path: Path, file_type: str):
    normalized_type = file_type.lower().lstrip(".")
    size = path.stat().st_size
    if size <= 0:
        raise ValueError("The selected file is empty.")
    if size > MAX_ANALYSIS_FILE_SIZE:
        raise ValueError("Charting supports files up to 1 GiB.")
    if normalized_type in _STREAMING_TYPES:
        if normalized_type in {"csv", "tsv", "txt"}:
            columns = len(pd.read_csv(path, sep=_text_delimiter(path, normalized_type), nrows=0, encoding="utf-8-sig").columns)
        elif normalized_type == "parquet":
            import pyarrow.parquet as parquet

            columns = parquet.ParquetFile(path).metadata.num_columns
        else:
            import pyarrow.orc as orc

            columns = len(orc.ORCFile(path).schema.names)
        if not 1 <= columns <= 500:
            raise ValueError("Files must contain between 1 and 500 columns.")
        batch_rows = max(1_000, min(_CHART_BATCH_ROWS, 1_000_000 // columns))
        batches = _iter_batches(path, normalized_type, batch_rows)
    else:
        if size > MAX_NON_STREAMING_ANALYSIS_SIZE:
            raise ValueError(
                f"{normalized_type.upper()} files larger than 8 MB cannot be charted safely yet. "
                "Save the file as CSV or Parquet first."
            )
        batches = iter([load_dataset_dataframe(path.read_bytes(), normalized_type)])

    expected_columns = None
    rows_seen = 0
    for batch in batches:
        prepared, _ = prepare_dataframe_with_report(batch, infer_numeric=False)
        names = list(map(str, prepared.columns))
        if expected_columns is None:
            expected_columns = names
        elif names != expected_columns:
            raise ValueError("The file has inconsistent column names between data batches.")
        rows_seen += len(prepared)
        if rows_seen > MAX_DATASET_ROWS:
            raise ValueError(f"Files may contain at most {MAX_DATASET_ROWS:,} data rows.")
        yield prepared


def _empty_stream_result(request: dict, total_rows: int, filtered_rows: int, columns: list[str]) -> dict:
    return {
        "chart_type": request["chart_type"],
        "title": request.get("title") or "",
        "total_rows": total_rows,
        "filtered_rows": filtered_rows,
        "empty": True,
        "points": [],
        "columns": columns,
        "aggregation": request.get("aggregation", "count"),
        "warnings": [],
    }


def _value_from_totals(row_count: int, total: float, numeric_count: int, request: dict, measure: str | None) -> float:
    if not measure:
        return float(row_count)
    aggregation = request.get("aggregation", "count")
    if aggregation == "average":
        return total / numeric_count if numeric_count else 0.0
    if aggregation == "sum":
        return total
    return float(numeric_count)


def build_interactive_chart_from_source(
    file_path: str,
    file_type: str,
    request: dict,
    *,
    type_overrides: dict[str, str] | None = None,
) -> dict:
    """Stream the source file and retain only chart aggregates and a bounded sample."""
    path = get_dataset_file_path(file_path)
    overrides = type_overrides or {}
    chart_type = request["chart_type"]
    selected_columns = [
        request.get(key)
        for key in ("category_column", "series_column", "date_column", "measure_column", "x_column", "y_column", "z_column")
        if request.get(key)
    ]
    total_rows = 0
    filtered_rows = 0
    columns: list[str] = []
    warnings: list[str] = []

    if chart_type == "histogram":
        measure = request.get("measure_column")
        if not measure:
            raise ValueError("Choose a numeric column for the histogram.")
        minimum, maximum, numeric_count = math.inf, -math.inf, 0
        for batch in _source_batches(path, file_type):
            total_rows += len(batch)
            if not columns:
                columns = list(map(str, batch.columns))
            filtered, _ = _filtered_frame(batch, request, overrides)
            filtered_rows += len(filtered)
            values = _numeric(filtered[measure]).dropna()
            if len(values):
                minimum = min(minimum, float(values.min()))
                maximum = max(maximum, float(values.max()))
                numeric_count += len(values)
        if not numeric_count:
            return _empty_stream_result(request, total_rows, filtered_rows, selected_columns)
        bin_count = min(20, max(1, int(math.ceil(math.sqrt(numeric_count)))) )
        edges = np.histogram_bin_edges(np.array([minimum, maximum]), bins=bin_count)
        counts = np.zeros(len(edges) - 1, dtype=np.int64)
        for batch in _source_batches(path, file_type):
            filtered, _ = _filtered_frame(batch, request, overrides)
            values = _numeric(filtered[measure]).dropna()
            if len(values):
                counts += np.histogram(values.to_numpy(dtype=float), bins=edges)[0]
        points = [
            {"label": f"{edges[index]:g}–{edges[index + 1]:g}", "value": int(count), "count": int(count)}
            for index, count in enumerate(counts)
        ]
        return {
            **_empty_stream_result(request, total_rows, filtered_rows, selected_columns),
            "empty": False,
            "points": points,
            "measure_column": measure,
        }

    category = request.get("category_column") or request.get("date_column")
    if chart_type in {"bar", "line", "donut"} and not category:
        raise ValueError("Choose a column that matches this chart type.")
    measure = request.get("measure_column") if chart_type in {"bar", "line"} else None
    series_column = request.get("series_column") if chart_type == "bar" else None
    if series_column == category:
        raise ValueError("Choose a different valid column for the chart breakdown.")
    if chart_type in {"bar", "donut"}:
        group_totals: dict[str, list[float | int]] = {}
        overflow = [0, 0.0, 0]
        unique_count = 0
    elif chart_type == "line":
        group_totals = {}
        overflow = [0, 0.0, 0]
        earliest = latest = None
        line_monthly = False

        def add_line_total(key: str, row_count: int, total: float, numeric_count: int) -> None:
            state = group_totals.setdefault(key, [0, 0.0, 0])
            state[0] += row_count
            state[1] += total
            state[2] += numeric_count
    elif chart_type == "scatter":
        reservoir = []
        seen_points = 0
        rng = random.Random(1729)
    else:
        raise ValueError("Choose a supported chart type.")

    for batch in _source_batches(path, file_type):
        total_rows += len(batch)
        if not columns:
            columns = list(map(str, batch.columns))
        if series_column and series_column not in columns:
            raise ValueError("Choose a valid column for the chart breakdown.")
        filtered, _ = _filtered_frame(batch, request, overrides)
        filtered_rows += len(filtered)
        if filtered.empty:
            continue

        if chart_type == "scatter":
            x_column, y_column, z_column = request.get("x_column"), request.get("y_column"), request.get("z_column")
            if not x_column or not y_column:
                raise ValueError("Choose two numeric columns for the scatter plot.")
            coordinates = {"x": _numeric(filtered[x_column]), "y": _numeric(filtered[y_column])}
            if z_column:
                if z_column not in filtered.columns:
                    raise ValueError("Choose a numeric Z-axis column from this dataset.")
                coordinates["z"] = _numeric(filtered[z_column])
            valid = pd.DataFrame(coordinates).dropna()
            for point_values in valid.itertuples(index=False, name=None):
                seen_points += 1
                point = {"x": float(point_values[0]), "y": float(point_values[1])}
                if z_column:
                    point["z"] = float(point_values[2])
                if len(reservoir) < 5_000:
                    reservoir.append(point)
                else:
                    replace_at = rng.randrange(seen_points)
                    if replace_at < 5_000:
                        reservoir[replace_at] = point
            continue

        if chart_type == "line":
            dates = pd.to_datetime(filtered[category], errors="coerce", format="mixed", utc=True)
            numeric = _numeric(filtered[measure]) if measure else pd.Series([np.nan] * len(filtered), index=filtered.index)
            rows = list(zip(dates.tolist(), numeric.tolist()))
            for date_value, numeric_value in rows:
                if pd.isna(date_value):
                    continue
                day = date_value.date()
                earliest = day if earliest is None else min(earliest, day)
                latest = day if latest is None else max(latest, day)
                if not line_monthly and (latest - earliest).days > 90:
                    collapsed: dict[str, list[float | int]] = {}
                    for old_key, state in group_totals.items():
                        month_key = old_key[:7]
                        current = collapsed.setdefault(month_key, [0, 0.0, 0])
                        current[0] += state[0]
                        current[1] += state[1]
                        current[2] += state[2]
                    group_totals = collapsed
                    line_monthly = True
                key = day.strftime("%Y-%m") if line_monthly else day.isoformat()
                valid_number = not pd.isna(numeric_value)
                add_line_total(key, 1, float(numeric_value) if valid_number else 0.0, int(valid_number))
            continue

        if chart_type == "donut":
            categories = filtered[category].astype("string").fillna("(blank)")
            for label in categories.unique():
                if str(label) not in group_totals:
                    unique_count += 1
                    if unique_count > 6:
                        raise ValueError("Share of total works best with six categories or fewer. Choose another column.")

        categories = filtered[category].astype("string").fillna("(blank)")
        values = _numeric(filtered[measure]) if measure else None
        grouped_data = {"category": categories}
        if series_column:
            grouped_data["series"] = filtered[series_column].astype("string").fillna("(blank)")
        grouped = pd.DataFrame(grouped_data)
        if values is not None:
            grouped["value"] = values
            grouped_stats = grouped.groupby(["category", *(["series"] if series_column else [])], sort=False)["value"].agg(["sum", "count", "size"])
        else:
            grouped_stats = grouped.groupby(["category", *(["series"] if series_column else [])], sort=False).size().to_frame("size")
        for group_label, row in grouped_stats.iterrows():
            label, series_label = group_label if isinstance(group_label, tuple) else (group_label, None)
            key = f"{label}\u0000{series_label}" if series_label is not None else str(label)
            if key in group_totals or len(group_totals) < _MAX_CATEGORY_GROUPS:
                state = group_totals.setdefault(key, [0, 0.0, 0])
            else:
                state = overflow
            row_count = int(row["size"])
            state[0] += row_count
            if values is not None:
                state[1] += float(row["sum"]) if pd.notna(row["sum"]) else 0.0
                state[2] += int(row["count"])
            else:
                state[1] += row_count
                state[2] += row_count

    if chart_type == "scatter":
        result = _empty_stream_result(request, total_rows, filtered_rows, selected_columns)
        result.update({"points": reservoir, "empty": not reservoir, "x_column": request.get("x_column"), "y_column": request.get("y_column"), "z_column": request.get("z_column")})
        return result

    states = group_totals
    if chart_type in {"bar", "donut"} and overflow[0]:
        states = {**group_totals, "Other categories": overflow}
        warnings.append("This file has more categories than can be held in memory at once; untracked categories were grouped as Other.")
    if chart_type == "bar" and len(group_totals) >= 1_000:
        warnings.append(f"{category} has thousands of categories. The chart groups remaining categories as Other.")
        request = {**request, "include_other": True}

    points = []
    for label, state in states.items():
        point = {
            "label": label.split("\u0000", 1)[0] if series_column else label,
            "value": round(_value_from_totals(int(state[0]), float(state[1]), int(state[2]), request, measure), 4),
            "count": int(state[0]),
            "aggregation_count": int(state[2]),
        }
        if series_column:
            pair = label.split("\u0000", 1)
            point["series"] = pair[1] if len(pair) == 2 else "Other"
        points.append(point)
    if chart_type == "line":
        points.sort(key=lambda item: item["label"])
    else:
        points = _limit_and_sort(points, request)
    if chart_type == "donut" and len(points) > 6:
        points = points[:5] + [{"label": "Other", "value": sum(point["value"] for point in points[5:]), "count": sum(point["count"] for point in points[5:])}]
    result = _empty_stream_result(request, total_rows, filtered_rows, selected_columns)
    result.update({"points": points, "empty": not points, "category_column": category, "measure_column": measure, "warnings": warnings})
    if chart_type == "line":
        result["date_column"] = category
    return result
