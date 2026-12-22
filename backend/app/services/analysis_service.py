"""Descriptive statistics and inferred column types."""

import numpy as np
import pandas as pd
from app.services.processing_service import parse_numeric_value


def _missing_mask(series: pd.Series) -> pd.Series:
    return series.isna() | series.map(
        lambda value: isinstance(value, str) and not value.strip()
    )


def _numeric_values(series: pd.Series) -> pd.Series:
    values = series.loc[~_missing_mask(series)]
    numeric = pd.to_numeric(values, errors="coerce")
    return numeric.where(np.isfinite(numeric)).dropna()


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


def _semantic_classification(name: str, values: pd.Series, inferred_type: str) -> str:
    """Describe a column's meaning while preserving its inferred data type."""
    lowered_name = str(name).strip().casefold().replace(" ", "_")
    text = values.astype(str).str.strip().str.casefold()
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
    ordinal_levels = {"very low", "low", "medium", "high", "very high", "poor", "fair", "good", "excellent", "small", "large"}
    if inferred_type == "categorical" and len(text) >= 2 and text.nunique() <= 7 and set(text.unique()).issubset(ordinal_levels):
        return "ordinal"
    return inferred_type


def _is_identifier(name: str, series: pd.Series) -> bool:
    if _looks_like_identifier_name(name):
        return True
    values = series.dropna()
    return len(values) > 0 and values.nunique(dropna=True) == len(values) and len(values) >= 20


def _is_calendar_year(name: str, values: pd.Series) -> bool:
    """Calendar years are dimensions, not quantities to average or sum."""
    if not any(term in str(name).casefold() for term in ("year", "yr")):
        return False
    numeric = pd.to_numeric(values, errors="coerce").dropna()
    return bool(
        len(numeric)
        and numeric.between(1800, 2200).all()
        and (numeric % 1 == 0).all()
    )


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


def _column_type(series: pd.Series) -> tuple[str, pd.Series | None]:
    values = series.loc[~_missing_mask(series)]
    if values.empty:
        return "empty", None

    lowered = values.astype(str).str.strip().str.casefold()
    if lowered.isin({"true", "false", "yes", "no"}).all():
        return "boolean", None

    numeric = pd.to_numeric(values, errors="coerce")
    if numeric.notna().all():
        return "numeric", numeric.where(np.isfinite(numeric)).dropna()

    dates = pd.to_datetime(values, errors="coerce", format="mixed", utc=True)
    if dates.notna().all():
        return "datetime", None

    return "categorical", None


def build_classification_model(
    data: pd.DataFrame,
    columns: list[dict],
    target_column: str | None,
) -> dict:
    """Train a bounded backend classifier for a detected categorical target."""
    unavailable = {"available": False, "target_column": target_column}
    if not target_column or target_column not in data.columns:
        return {**unavailable, "reason": "No suitable target column was detected."}

    target = data[target_column].astype("string").str.strip().replace("", pd.NA)
    labeled = target.notna()
    target = target[labeled]
    class_counts = target.value_counts()
    if len(class_counts) < 2:
        return {**unavailable, "reason": "The target needs at least two classes."}
    if class_counts.min() < 4:
        return {**unavailable, "reason": "Each target class needs at least four records for a reliable split."}

    feature_columns = [
        column["name"]
        for column in columns
        if column["name"] != target_column
        and column["classification"] != "identifier"
        and column["inferred_type"] != "empty"
        and column["name"] in data.columns
    ]
    if not feature_columns:
        return {**unavailable, "reason": "No non-identifier feature columns were available."}

    try:
        from sklearn.compose import ColumnTransformer
        from sklearn.ensemble import RandomForestClassifier
        from sklearn.impute import SimpleImputer
        from sklearn.metrics import (
            accuracy_score,
            confusion_matrix,
            precision_score,
            recall_score,
        )
        from sklearn.model_selection import train_test_split
        from sklearn.pipeline import Pipeline
        from sklearn.preprocessing import OneHotEncoder
    except ImportError:
        return {**unavailable, "reason": "scikit-learn is not installed on the backend."}

    numeric_columns = [
        column["name"]
        for column in columns
        if column["name"] in feature_columns and column["inferred_type"] == "numeric"
    ]
    categorical_columns = [column for column in feature_columns if column not in numeric_columns]
    working = data.loc[labeled, feature_columns].copy()
    for column in numeric_columns:
        working[column] = pd.to_numeric(working[column], errors="coerce")
    for column in categorical_columns:
        working[column] = working[column].astype("string")

    numeric_pipeline = Pipeline([("imputer", SimpleImputer(strategy="median"))])
    try:
        encoder = OneHotEncoder(handle_unknown="ignore", sparse_output=False)
    except TypeError:
        encoder = OneHotEncoder(handle_unknown="ignore", sparse=False)
    categorical_pipeline = Pipeline([
        ("imputer", SimpleImputer(strategy="most_frequent")),
        ("encoder", encoder),
    ])
    transformers = []
    if numeric_columns:
        transformers.append(("numeric", numeric_pipeline, numeric_columns))
    if categorical_columns:
        transformers.append(("categorical", categorical_pipeline, categorical_columns))
    if not transformers:
        return {**unavailable, "reason": "No model-compatible features were available."}

    preprocessor = ColumnTransformer(transformers=transformers, remainder="drop")
    model = Pipeline([
        ("preprocessor", preprocessor),
        ("classifier", RandomForestClassifier(
            n_estimators=160,
            random_state=42,
            class_weight="balanced",
            n_jobs=-1,
        )),
    ])
    try:
        train_data, test_data, train_target, test_target = train_test_split(
            working,
            target,
            test_size=0.25,
            random_state=42,
            stratify=target,
        )
        model.fit(train_data, train_target)
        predictions = model.predict(test_data)
        labels = [str(value) for value in class_counts.index]
        matrix = confusion_matrix(test_target, predictions, labels=class_counts.index)
        report = {
            "accuracy": round(float(accuracy_score(test_target, predictions)), 4),
            "precision_weighted": round(float(precision_score(test_target, predictions, average="weighted", zero_division=0)), 4),
            "recall_weighted": round(float(recall_score(test_target, predictions, average="weighted", zero_division=0)), 4),
            "precision_macro": round(float(precision_score(test_target, predictions, average="macro", zero_division=0)), 4),
            "recall_macro": round(float(recall_score(test_target, predictions, average="macro", zero_division=0)), 4),
            "train_records": int(len(train_data)),
            "test_records": int(len(test_data)),
            "classes": labels,
            "confusion_matrix": matrix.tolist(),
        }
        transformed_names = model.named_steps["preprocessor"].get_feature_names_out()
        importances = model.named_steps["classifier"].feature_importances_
        grouped_importance = {name: 0.0 for name in feature_columns}
        for transformed_name, importance in zip(transformed_names, importances):
            feature_name = str(transformed_name).split("__", 1)[-1]
            source_name = next(
                (name for name in sorted(feature_columns, key=len, reverse=True)
                 if feature_name == name or feature_name.startswith(f"{name}_")),
                feature_name,
            )
            grouped_importance[source_name] = grouped_importance.get(source_name, 0.0) + float(importance)
        report["feature_importance"] = [
            {"column": name, "importance": round(value, 6)}
            for name, value in sorted(grouped_importance.items(), key=lambda item: item[1], reverse=True)
            if value > 0
        ][:15]
        return {"available": True, "target_column": target_column, **report}
    except (TypeError, ValueError) as error:
        return {**unavailable, "reason": f"The classification model could not be trained: {error}"}


def analyze_dataframe(
    data: pd.DataFrame, *, type_overrides: dict[str, str] | None = None
) -> dict:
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
        detected_type = inferred_type
        if type_overrides and str(column) in type_overrides:
            inferred_type = type_overrides[str(column)]
            if inferred_type == "numeric":
                numeric = pd.to_numeric(non_missing.map(parse_numeric_value), errors="coerce")
                numeric = numeric.where(np.isfinite(numeric)).dropna()
            elif inferred_type != "datetime":
                numeric = None
        classification = _semantic_classification(str(column), non_missing, inferred_type)

        if inferred_type == "datetime":
            datetime_data[str(column)] = pd.to_datetime(
                series, errors="coerce", format="mixed", utc=True
            )

        statistics = None
        histogram = None
        if numeric is not None and not numeric.empty:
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
            for value, count in value_counts.head(10).items()
        ]
        remaining_count = int(value_counts.iloc[10:].sum())
        if remaining_count:
            top_values.append({"value": "Other values", "count": remaining_count})
        columns.append(
            {
                "name": str(column),
                "inferred_type": inferred_type,
                "detected_type": detected_type,
                "classification": classification,
                "missing_count": missing_count,
                "missing_percentage": round(missing_count / len(data) * 100, 2) if len(data) else 0,
                "unique_count": int(non_missing.nunique()),
                "statistics": statistics,
                "histogram": histogram,
                "top_values": top_values,
            }
        )

    # Keep chart selection in the guided dashboard instead of guessing an
    # outcome column during analysis.
    year_columns = {
        name for name, values in numeric_data.items()
        if _is_calendar_year(name, values)
    }
    visual_numeric_columns = [
        name for name in numeric_data
        if not _looks_like_identifier_name(name) and name not in year_columns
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
    trend_aggregation = "sum"
    if date_column:
        measure_metadata = next(
            (column for column in columns if column["name"] == measure_column), {}
        )
        measure_classification = measure_metadata.get("classification")
        if measure_column and (measure_classification in {"percentage", "duration"} or any(
            term in measure_column.casefold()
            for term in ("average", "mean", "score", "rating", "temperature", "temp", "age", "latency")
        )):
            trend_aggregation = "mean"
        trend_frame = pd.DataFrame({"date": datetime_data[date_column]})
        if measure_column:
            trend_frame["value"] = numeric_data[measure_column]
            trend_frame = trend_frame.dropna(subset=["date", "value"])
        else:
            trend_frame = trend_frame.dropna(subset=["date"])
        if not trend_frame.empty:
            span_days = (trend_frame["date"].max() - trend_frame["date"].min()).days
            frequency = "MS" if span_days > 120 else "D"
            if measure_column:
                grouped = (
                    trend_frame.set_index("date")["value"]
                    .resample(frequency)
                    .agg([trend_aggregation, "count"])
                    .tail(12)
                )
            else:
                grouped = trend_frame.set_index("date").resample(frequency).size().tail(12)
                trend_aggregation = "count"
            if measure_column:
                trend = [
                    {
                        "period": index.strftime("%Y-%m-%d"),
                        "value": round(float(row[trend_aggregation]), 4),
                        "count": int(row["count"]),
                    }
                    for index, row in grouped.iterrows() if row["count"]
                ]
            else:
                trend = [
                {
                    "period": index.strftime("%Y-%m-%d"),
                    "value": int(count),
                    "count": int(count),
                }
                    for index, count in grouped.items() if count
                ]

    categorical_candidates = []
    for name, series in data.items():
        inferred_type = next((item["inferred_type"] for item in columns if item["name"] == str(name)), None)
        unique_count = int(series.dropna().nunique())
        if inferred_type in {"categorical", "boolean"} and 2 <= unique_count <= min(100, max(2, len(data) // 2)):
            lowered_name = str(name).casefold()
            if not any(term in lowered_name for term in ("id", "uuid", "guid", "hash", "key", "identifier", "code")):
                categorical_candidates.append(str(name))

    stacked_chart = None
    if len(categorical_candidates) >= 2 and measure_column:
        category_column, series_column = categorical_candidates[:2]
        stack_frame = pd.DataFrame({
            "category": data[category_column].astype("string"),
            "series": data[series_column].astype("string"),
            "value": pd.to_numeric(data[measure_column], errors="coerce").replace([np.inf, -np.inf], np.nan),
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
    # Keep legacy response keys empty for clients that still read them, but do
    # not auto-generate feature or segment charts in the guided flow.
    if measure_column:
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
    for metric_name, terms, statistic in (
        ("average", ("cgpa", "score", "rating", "grade"), "mean"),
        ("median", ("cost", "amount", "price", "income", "revenue"), "median"),
    ):
        candidate = next((column for column in columns if column["inferred_type"] == "numeric" and any(term in column["name"].casefold() for term in terms)), None)
        if candidate is None:
            numeric_candidates = [column for column in columns if column["inferred_type"] == "numeric" and column["classification"] != "identifier" and column["name"] not in year_columns]
            candidate = numeric_candidates[0 if metric_name == "average" else min(1, len(numeric_candidates) - 1)] if numeric_candidates else None
        if candidate and candidate.get("statistics"):
            supporting_metrics[metric_name] = {"column": candidate["name"], "value": candidate["statistics"].get(statistic)}
    filters = _build_filters(data, columns)
    recommendations = _recommend_charts(columns, date_column, measure_column, correlations)
    # The guided dashboard uses detected column types for chart selection and
    # does not guess a prediction target during general dataset analysis.
    classification_model = build_classification_model(data, columns, None)
    insights = _build_insights(data, columns, measure_column, date_column, int(data.duplicated().sum()), missing_cells)

    # Pre-aggregate category/measure pairs in the backend so the dashboard can
    # change its X and Y fields without calculating statistics in the browser.
    # Aggregate all selected numeric columns together to avoid rescanning the
    # full dataset once for every X/Y pair. Keep the output bounded.
    axis_charts = {}
    axis_measure_columns = visual_numeric_columns[:8]
    if measure_column in axis_measure_columns:
        axis_measure_columns = [measure_column] + [
            name for name in axis_measure_columns if name != measure_column
        ]
    for category_column in categorical_candidates[:6]:
        category_values = data[category_column].astype("string").fillna("(Missing)")
        category_counts = category_values.value_counts()
        has_other_categories = len(category_counts) > 12
        categories = [str(value) for value in category_counts.head(11 if has_other_categories else 12).index]
        category_set = set(categories)
        chart_categories = category_values.where(
            category_values.isin(category_set), "Other categories"
        ) if has_other_categories else category_values
        measures = {}
        grouped_data = pd.DataFrame({"category": chart_categories})
        for measure_name in axis_measure_columns:
            grouped_data[measure_name] = pd.to_numeric(
                data[measure_name], errors="coerce"
            ).replace([np.inf, -np.inf], np.nan)
        grouped_data = grouped_data.dropna(subset=axis_measure_columns, how="all")
        grouped = grouped_data.groupby("category", sort=False)[axis_measure_columns].agg(
            ["sum", "mean", "count", "min", "max"]
        ) if axis_measure_columns and not grouped_data.empty else None
        if grouped is not None and not grouped.empty:
            for measure_name in axis_measure_columns:
                measure = grouped[measure_name]
                measure = measure.loc[measure["count"] > 0]
                if measure.empty:
                    continue
                measures[measure_name] = {
                    "sum": [
                        {"category": str(category), "value": round(float(row["sum"]), 4), "records": int(row["count"])}
                        for category, row in measure.sort_values("sum", ascending=False).iterrows()
                    ],
                    "average": [
                        {"category": str(category), "value": round(float(row["mean"]), 4), "records": int(row["count"])}
                        for category, row in measure.sort_values("mean", ascending=False).iterrows()
                    ],
                    "count": [
                        {"category": str(category), "value": int(row["count"]), "records": int(row["count"])}
                        for category, row in measure.sort_values("count", ascending=False).iterrows()
                    ],
                    "min": [
                        {"category": str(category), "value": float(row["min"]), "records": int(row["count"])}
                        for category, row in measure.sort_values("min", ascending=False).iterrows()
                    ],
                    "max": [
                        {"category": str(category), "value": float(row["max"]), "records": int(row["count"])}
                        for category, row in measure.sort_values("max", ascending=False).iterrows()
                    ],
                }
        if measures:
            axis_charts[category_column] = {
                "measures": measures,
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
        "trend_aggregation": trend_aggregation if trend else None,
        "stacked_chart": stacked_chart,
        "chart_recommendations": recommendations,
        "filters": filters,
        "insights": insights,
        "dataset_summary": insights[0]["text"],
        "target": None,
        "segment_charts": segment_charts,
        "measure_summary": measure_summary,
        "measure_segment_charts": measure_segment_charts,
        "feature_distribution_charts": feature_distribution_charts,
        "class_feature_charts": class_feature_charts,
        "analytical_warnings": analytical_warnings,
        "supporting_metrics": supporting_metrics,
        "classification_model": classification_model,

        "axis_charts": axis_charts,
    }
