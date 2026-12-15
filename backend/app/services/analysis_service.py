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


def clean_dataframe(data: pd.DataFrame) -> pd.DataFrame:
    """Return a cleaned working copy without modifying or dropping source records."""
    cleaned = data.copy(deep=True)
    text_columns = cleaned.select_dtypes(include=["object", "string", "category"]).columns
    for column in text_columns:
        cleaned[column] = cleaned[column].astype(object).map(
            lambda value: (
                value.strip() or pd.NA
                if isinstance(value, str)
                else value
            )
        )
    return cleaned


def filter_dataframe(data: pd.DataFrame, filters: dict[str, object]) -> pd.DataFrame:
    """Apply validated, dataset-independent dashboard filters."""
    filtered = data.copy()
    for column, selection in filters.items():
        if column not in filtered.columns or selection in (None, "", [], {}):
            continue
        series = filtered[column]
        if isinstance(selection, list):
            values = {str(value) for value in selection}
            filtered = filtered[series.astype(str).isin(values)]
        elif isinstance(selection, dict):
            if "min" in selection:
                numeric = pd.to_numeric(series, errors="coerce")
                filtered = filtered[numeric >= float(selection["min"])]
            if "max" in selection:
                numeric = pd.to_numeric(filtered[column], errors="coerce")
                filtered = filtered[numeric <= float(selection["max"])]
            if "start" in selection or "end" in selection:
                dates = pd.to_datetime(filtered[column], errors="coerce", format="mixed", utc=True)
                if selection.get("start"):
                    filtered = filtered[dates >= pd.to_datetime(selection["start"], utc=True)]
                if selection.get("end"):
                    end_value = selection["end"]
                    end_date = pd.to_datetime(end_value, utc=True)
                    if isinstance(end_value, str) and len(end_value.strip()) == 10:
                        filtered = filtered[dates < end_date + pd.Timedelta(days=1)]
                    else:
                        filtered = filtered[dates <= end_date]
        else:
            filtered = filtered[series.astype(str) == str(selection)]
    if filtered.empty:
        raise ValueError("The selected filters do not match any records.")
    return filtered


def build_manual_chart(
    data: pd.DataFrame,
    dimension: str,
    measure: str | None,
    aggregation: str,
    chart_type: str,
) -> dict:
    if dimension not in data.columns:
        raise ValueError(f"Unknown dimension column: {dimension}")
    if measure and measure not in data.columns:
        raise ValueError(f"Unknown measure column: {measure}")
    if chart_type in {"scatter", "histogram"} and not measure:
        raise ValueError(f"A numeric measure is required for a {chart_type} chart.")

    dimension_values = data[dimension].astype("string").fillna("(blank)")
    if chart_type == "scatter":
        values = pd.to_numeric(data[measure], errors="coerce")
        points = [{"label": str(x), "value": float(y)} for x, y in zip(dimension_values, values) if pd.notna(y)]
        return {"chart_type": chart_type, "dimension": dimension, "measure": measure, "aggregation": aggregation, "points": points[:5000]}
    if chart_type == "histogram":
        values = pd.to_numeric(data[measure], errors="coerce").dropna()
        if values.empty:
            raise ValueError("The selected measure contains no numeric values.")
        counts, edges = np.histogram(values.to_numpy(dtype=float), bins=min(20, max(1, int(np.ceil(np.sqrt(len(values)))))))
        return {"chart_type": chart_type, "dimension": dimension, "measure": measure, "aggregation": aggregation, "points": [{"label": f"{edges[i]:g}–{edges[i + 1]:g}", "value": int(counts[i])} for i in range(len(counts))]}

    working = pd.DataFrame({"dimension": dimension_values})
    if measure:
        working["measure"] = pd.to_numeric(data[measure], errors="coerce")
        grouped = working.dropna(subset=["measure"]).groupby("dimension", sort=False)["measure"]
        aggregations = {"sum": grouped.sum, "average": grouped.mean, "count": grouped.count, "min": grouped.min, "max": grouped.max}
        values = aggregations[aggregation]().sort_values(ascending=False).head(50)
    else:
        values = working.groupby("dimension", sort=False).size().sort_values(ascending=False).head(50)
        aggregation = "count"
    return {"chart_type": chart_type, "dimension": dimension, "measure": measure, "aggregation": aggregation, "points": [{"label": str(label), "value": round(float(value), 4)} for label, value in values.items()]}


def _looks_like_identifier_name(name: str) -> bool:
    lowered = str(name).strip().casefold()
    return (
        not lowered
        or lowered.isdigit()
        or lowered.startswith("unnamed:")
        or any(term in lowered.replace("-", "_").replace(" ", "_").split("_") for term in (
            "id", "uuid", "guid", "hash", "key", "identifier", "code", "ip", "addr", "address", "mac",
        ))
        or lowered.endswith(("id", "uuid", "guid", "hash", "key", "identifier", "code"))
    )


def _is_discrete_feature_name(name: str) -> bool:
    tokens = str(name).strip().casefold().replace("-", "_").replace(" ", "_").split("_")
    return any(token in {"port", "protocol", "flag", "status", "type", "category"} for token in tokens)


def _categorical_feature_values(series: pd.Series, limit: int = 8) -> pd.Series:
    values = series.astype("string").fillna("(blank)")
    common_values = values.value_counts().head(limit).index
    return values.where(values.isin(common_values), "Other values")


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


def _is_identifier(name: str, series: pd.Series) -> bool:
    if _looks_like_identifier_name(name):
        return True
    values = series.dropna()
    return len(values) > 0 and values.nunique(dropna=True) == len(values) and len(values) >= 20


def _build_filters(
    data: pd.DataFrame,
    columns: list[dict],
    excluded_columns: set[str] | None = None,
) -> list[dict]:
    filters = []
    for column in columns:
        name = column["name"]
        if name in (excluded_columns or set()):
            continue
        series = data[name]
        if column["classification"] in {"categorical", "boolean", "ordinal", "geographic"} and 2 <= column["unique_count"] <= 50:
            filters.append({"column": name, "type": "multiselect", "options": [item["value"] for item in column["top_values"] if item["value"] != "Other values"]})
        elif column["inferred_type"] == "datetime":
            filters.append({"column": name, "type": "date_range"})
        elif column["inferred_type"] == "numeric" and not _is_identifier(name, series):
            numeric = pd.to_numeric(series, errors="coerce").dropna()
            if not numeric.empty:
                filters.append({"column": name, "type": "numeric_range", "minimum": float(numeric.min()), "maximum": float(numeric.max())})
    return filters


def _recommend_charts(columns: list[dict], date_column: str | None, measure_column: str | None, correlations: dict) -> list[dict]:
    numeric = [column for column in columns if column["inferred_type"] == "numeric" and column["classification"] not in {"identifier"}]
    categorical = [column for column in columns if column["inferred_type"] in {"categorical", "boolean"} and column["classification"] not in {"identifier"} and 2 <= column["unique_count"] <= 20]
    recommendations = []
    if categorical and measure_column:
        recommendations.append({"chart_type": "bar", "title": f"{measure_column} by {categorical[0]['name']}", "dimension": categorical[0]["name"], "measure": measure_column, "aggregation": "sum"})
    if numeric:
        recommendations.append({"chart_type": "histogram", "title": f"Distribution of {numeric[0]['name']}", "measure": numeric[0]["name"]})
    if len(numeric) >= 2:
        recommendations.append({"chart_type": "correlation_matrix", "title": "Relationships between numeric measures", "measures": [item["name"] for item in numeric[:12]]})
    if date_column and measure_column:
        recommendations.append({"chart_type": "line", "title": f"{measure_column} over time", "dimension": date_column, "measure": measure_column, "aggregation": "sum"})
    if categorical and len(categorical) >= 2 and measure_column:
        recommendations.append({"chart_type": "stacked_bar", "title": f"{measure_column} by {categorical[0]['name']} and {categorical[1]['name']}", "dimension": categorical[0]["name"], "series": categorical[1]["name"], "measure": measure_column, "aggregation": "sum"})
    return recommendations


def _build_insights(data: pd.DataFrame, columns: list[dict], measure_column: str | None, date_column: str | None, duplicate_rows: int, missing_cells: int) -> list[dict]:
    insights = [{"kind": "overview", "text": f"The dataset contains {len(data):,} records across {len(data.columns)} columns."}]
    if missing_cells:
        insights.append({"kind": "quality", "text": f"{missing_cells:,} cells are missing and should be reviewed before interpreting results."})
    if duplicate_rows:
        insights.append({"kind": "quality", "text": f"{duplicate_rows:,} duplicate records were detected."})
    if measure_column:
        column = next(item for item in columns if item["name"] == measure_column)
        stats = column.get("statistics") or {}
        if stats:
            insights.append({"kind": "measure", "column": measure_column, "text": f"{measure_column} ranges from {stats.get('minimum')} to {stats.get('maximum')}, with an average of {stats.get('mean')}.", "limitations": "This is descriptive analysis and does not establish causation."})
    if date_column:
        insights.append({"kind": "trend", "column": date_column, "text": f"Time-based analysis is available using {date_column}."})
    return insights


def _detect_target(data: pd.DataFrame, columns: list[dict]) -> tuple[str | None, str | None]:
    preferred_terms = ("depression", "depressed", "attack", "outcome", "target", "label", "class", "response")
    for column in columns:
        name = column["name"]
        if (
            any(term in name.casefold() for term in preferred_terms)
            and column["classification"] != "identifier"
            and 2 <= column["unique_count"] <= 20
        ):
            values = data[name].dropna().astype(str).str.strip()
            if column["unique_count"] > 2:
                return name, None
            positive = next(
                (
                    value for value in values.unique()
                    if value.casefold() in {"yes", "true", "1", "positive", "depressed", "at risk"}
                    or any(
                        term in value.casefold()
                        for term in (
                            "attack", "attacked", "malicious", "ddos", "dos",
                            "malware", "intrusion", "exploit", "phishing",
                            "ransomware", "portscan", "heartbleed", "infiltration",
                            "brute force", "bot",
                        )
                    )
                ),
                None,
            )
            return name, positive or str(values.value_counts().index[-1])
    return None, None


def _build_class_feature_charts(
    data: pd.DataFrame,
    columns: list[dict],
    target_column: str,
) -> list[dict]:
    target_values = data[target_column].astype("string").str.strip()
    target_values = target_values.mask(target_values.eq(""))
    target_counts = target_values.dropna().value_counts()
    common_classes = [str(value) for value in target_counts.head(8).index]
    target_groups = target_values.astype("string").where(
        target_values.isin(common_classes),
        "Other classes",
    )
    class_labels = common_classes + (
        ["Other classes"] if len(target_counts) > len(common_classes) else []
    )
    candidates = []

    for column in columns:
        name = column["name"]
        if name == target_column or column["classification"] == "identifier":
            continue
        unique_count = column["unique_count"]
        if column["inferred_type"] in {"categorical", "boolean"} and 2 <= unique_count <= 20:
            feature_values = data[name].astype("string").fillna("(blank)")
            feature_type = "category"
        elif column["inferred_type"] == "numeric" and (
            2 <= unique_count <= 12 or _is_discrete_feature_name(name)
        ):
            feature_values = data[name].astype("string").fillna("(blank)")
            feature_type = "category"
        elif column["inferred_type"] == "numeric" and unique_count > 12:
            numeric_values = pd.to_numeric(data[name], errors="coerce")
            try:
                feature_values = pd.qcut(
                    numeric_values,
                    q=min(5, int(numeric_values.nunique())),
                    duplicates="drop",
                ).astype("string")
            except ValueError:
                continue
            feature_type = "numeric_range"
        else:
            continue

        frame = pd.DataFrame({
            "feature": feature_values,
            "target": target_groups,
        }).dropna(subset=["feature", "target"])
        feature_counts = frame["feature"].value_counts()
        common_features = [str(value) for value in feature_counts.head(8).index]
        frame["feature"] = frame["feature"].astype(str).where(
            frame["feature"].astype(str).isin(common_features),
            "Other values",
        )
        counts = pd.crosstab(frame["feature"], frame["target"])
        if counts.empty:
            continue
        points = [
            {
                "label": str(label),
                "count": int(row.sum()),
                "class_counts": {
                    class_label: int(row.get(class_label, 0))
                    for class_label in class_labels
                },
            }
            for label, row in counts.iterrows()
        ]
        candidates.append({
            "dimension": name,
            "title": name.replace("_", " ").title(),
            "subtitle": f"{target_column} class mix by {name}",
            "dimension_type": feature_type,
            "target_column": target_column,
            "classes": class_labels,
            "points": points,
        })

    categorical_charts = [chart for chart in candidates if chart["dimension_type"] == "category"]
    numeric_charts = [chart for chart in candidates if chart["dimension_type"] == "numeric_range"]
    return (categorical_charts + numeric_charts)[:8]


def _build_segment_charts(data: pd.DataFrame, columns: list[dict], target_column: str, positive_label: str) -> tuple[list[dict], list[str]]:
    target = data[target_column].astype("string").str.strip().str.casefold()
    positive = target == positive_label.casefold()
    charts: list[dict] = []
    warnings: list[str] = []
    for column in columns:
        name = column["name"]
        if name == target_column or column["classification"] == "identifier":
            continue
        if (
            column["inferred_type"] in {"categorical", "boolean"}
            and 2 <= column["unique_count"] <= 12
        ) or (
            column["inferred_type"] == "numeric"
            and (
                2 <= column["unique_count"] <= 12
                or _is_discrete_feature_name(name)
            )
        ):
            frame = pd.DataFrame({"label": _categorical_feature_values(data[name]), "positive": positive, "target": target}).dropna(subset=["target"]).groupby("label", sort=False)["positive"].agg(["mean", "count"]).sort_values("mean", ascending=False).head(12)
        elif column["inferred_type"] == "numeric" and column["unique_count"] > 6:
            values = pd.to_numeric(data[name], errors="coerce")
            try:
                labels = pd.qcut(values, q=min(6, values.nunique()), duplicates="drop")
                frame = pd.DataFrame({"label": labels.astype(str), "positive": positive, "target": target}).dropna(subset=["target"]).groupby("label", sort=False)["positive"].agg(["mean", "count"])
            except ValueError:
                continue
        else:
            continue
        if frame.empty:
            continue
        points = [{"label": str(label), "rate": round(float(row["mean"] * 100), 1), "count": int(row["count"])} for label, row in frame.iterrows()]
        charts.append({"dimension": name, "title": name.replace("_", " ").title(), "subtitle": f"{positive_label} rate, scale 0 to 100%", "points": points})
        if any(point["count"] >= 30 and point["rate"] in {0, 100} for point in points):
            warnings.append(f"{name} contains a segment with an extreme {positive_label} rate; check this field for target leakage or data-entry bias.")
    return charts, warnings


def _build_measure_segment_charts(
    data: pd.DataFrame,
    columns: list[dict],
    measure_column: str,
) -> list[dict]:
    measure = pd.to_numeric(data[measure_column], errors="coerce")
    charts = []
    for column in columns:
        name = column["name"]
        if (
            name == measure_column
            or column["classification"] == "identifier"
        ):
            continue

        if (
            column["inferred_type"] in {"categorical", "boolean"}
            and 2 <= column["unique_count"] <= 12
        ) or (
            column["inferred_type"] == "numeric"
            and (
                2 <= column["unique_count"] <= 12
                or _is_discrete_feature_name(name)
            )
        ):
            frame = pd.DataFrame({
                "label": _categorical_feature_values(data[name]),
                "measure": measure,
            }).dropna(subset=["measure"])
            grouped = frame.groupby("label", sort=False)["measure"].agg(["mean", "count"])
            grouped = grouped.sort_values("mean", ascending=False).head(8)
            subtitle = f"Average {measure_column} by group"
            dimension_type = "categorical"
        elif (
            column["inferred_type"] == "numeric"
            and column["unique_count"] > 6
        ):
            dimension = pd.to_numeric(data[name], errors="coerce")
            try:
                bins = pd.qcut(
                    dimension,
                    q=min(6, int(dimension.nunique())),
                    duplicates="drop",
                )
            except ValueError:
                continue
            frame = pd.DataFrame({"label": bins, "measure": measure}).dropna()
            grouped = frame.groupby("label", sort=True, observed=True)["measure"].agg(["mean", "count"])
            subtitle = f"Average {measure_column} across {name} ranges"
            dimension_type = "numeric_range"
        else:
            continue

        if grouped.empty:
            continue
        charts.append({
            "dimension": name,
            "title": name.replace("_", " ").title(),
            "subtitle": subtitle,
            "dimension_type": dimension_type,
            "measure_column": measure_column,
            "aggregation": "mean",
            "points": [
                {
                    "label": str(label),
                    "value": round(float(row["mean"]), 4),
                    "count": int(row["count"]),
                }
                for label, row in grouped.iterrows()
            ],
        })
        if len(charts) >= 8:
            break
    return charts


def _build_feature_distribution_charts(
    data: pd.DataFrame,
    columns: list[dict],
) -> list[dict]:
    charts = []
    for column in columns:
        is_categorical = column["inferred_type"] in {"categorical", "boolean"}
        is_discrete_numeric = (
            column["inferred_type"] == "numeric"
            and (
                column["unique_count"] <= 12
                or _is_discrete_feature_name(column["name"])
            )
        )
        if (
            column["classification"] == "identifier"
            or not (is_categorical or is_discrete_numeric)
            or not 2 <= column["unique_count"] <= 100
        ):
            continue
        feature_values = _categorical_feature_values(data[column["name"]], limit=8)
        counts = feature_values.value_counts(sort=True)
        if counts.empty:
            continue
        charts.append({
            "dimension": column["name"],
            "title": column["name"].replace("_", " ").title(),
            "subtitle": f"Record counts by {column['name']}",
            "dimension_type": "categorical" if is_categorical else "discrete_numeric",
            "points": [
                {"label": str(label), "count": int(count)}
                for label, count in counts.items()
            ],
        })
        if len(charts) >= 8:
            break
    return charts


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
                "variance": round(float(numeric.var()), 4) if len(numeric) > 1 else 0,
                "first_quartile": round(float(numeric.quantile(0.25)), 4),
                "third_quartile": round(float(numeric.quantile(0.75)), 4),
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
                "missing_percentage": round(missing_count / len(data) * 100, 2) if len(data) else 0,
                "unique_count": int(non_missing.nunique()),
                "statistics": statistics,
                "histogram": histogram,
                "top_values": top_values,
            }
        )

    target_column, positive_label = _detect_target(data, columns)
    visual_numeric_columns = [
        name for name in numeric_data
        if not _looks_like_identifier_name(name) and name != target_column
    ]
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
    measure_terms = (
        "revenue", "sales", "amount", "total", "value", "price", "cost",
        "profit", "score", "rating", "grade", "cgpa", "age", "duration",
        "count", "packet", "byte", "size", "weight", "height", "quantity",
        "volume", "temperature", "latency", "frequency",
    )
    measure_column = next(
        (
            name for name in visual_numeric_columns
            if any(term in name.casefold() for term in measure_terms)
        ),
        None,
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

    segment_charts = []
    measure_segment_charts = []
    feature_distribution_charts = []
    class_feature_charts = []
    analytical_warnings = []
    target_summary = None
    measure_summary = None
    supporting_metrics = {}
    if not target_column:
        feature_distribution_charts = _build_feature_distribution_charts(data, columns)
    if measure_column and not target_column:
        measure_stats = next(
            (column["statistics"] for column in columns if column["name"] == measure_column),
            None,
        )
        if measure_stats:
            measure_values = pd.to_numeric(data[measure_column], errors="coerce")
            measure_summary = {
                "column": measure_column,
                "count": int(measure_values.notna().sum()),
                "mean": measure_stats["mean"],
                "median": measure_stats["median"],
                "minimum": measure_stats["minimum"],
                "maximum": measure_stats["maximum"],
                "sum": measure_stats["sum"],
            }
            measure_segment_charts = _build_measure_segment_charts(
                data,
                columns,
                measure_column,
            )
    if target_column and positive_label:
        target_values = data[target_column].astype("string").str.strip()
        target_values = target_values.mask(target_values.eq(""))
        observed_targets = target_values.dropna()
        positive_count = int((observed_targets.str.casefold() == positive_label.casefold()).sum())
        class_counts = {str(key): int(value) for key, value in observed_targets.value_counts().items()}
        target_summary = {
            "column": target_column,
            "positive_label": positive_label,
            "positive_count": positive_count,
            "positive_rate": round(positive_count / len(observed_targets) * 100, 1) if len(observed_targets) else 0,
            "class_counts": class_counts,
            "class_count": len(class_counts),
            "labeled_count": len(observed_targets),
        }
        segment_charts, analytical_warnings = _build_segment_charts(data, columns, target_column, positive_label)
    elif target_column:
        target_values = data[target_column].astype("string").str.strip()
        target_values = target_values.mask(target_values.eq(""))
        class_counts = {
            str(key): int(value)
            for key, value in target_values.dropna().value_counts().items()
        }
        target_summary = {
            "column": target_column,
            "class_counts": class_counts,
            "class_count": len(class_counts),
            "labeled_count": sum(class_counts.values()),
        }
        class_feature_charts = _build_class_feature_charts(data, columns, target_column)
    filters = _build_filters(
        data,
        columns,
        excluded_columns={target_column} if target_column else None,
    )
    recommendations = _recommend_charts(columns, date_column, measure_column, correlations)
    insights = _build_insights(data, columns, measure_column, date_column, int(data.duplicated().sum()), missing_cells)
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
        "chart_recommendations": recommendations,
        "filters": filters,
        "insights": insights,
        "dataset_summary": insights[0]["text"],
        "target": target_summary,
        "segment_charts": segment_charts,
        "measure_summary": measure_summary,
        "measure_segment_charts": measure_segment_charts,
        "feature_distribution_charts": feature_distribution_charts,
        "class_feature_charts": class_feature_charts,
        "analytical_warnings": analytical_warnings,
        "supporting_metrics": supporting_metrics,
    }
