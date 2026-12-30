"""Descriptive statistics and inferred column types."""

import re

import numpy as np
import pandas as pd

from app.services.processing_service import (
    DateFormatInference,
    has_column_name_term,
    infer_datetime_format,
    parse_numeric_value,
    parse_datetime_series,
)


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
                date_format = infer_datetime_format(data[column]).date_format
                dates = parse_datetime_series(filtered[column], date_format)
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
        or has_column_name_term(
            name,
            (
                "id", "uuid", "guid", "hash", "key", "identifier", "code",
                "ip", "addr", "address", "mac",
            ),
        )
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
    text = values.astype(str).str.strip().str.casefold()
    if _looks_like_identifier_name(name):
        return "identifier"
    if has_column_name_term(
        name, ("currency", "amount", "revenue", "sales", "price", "cost", "profit", "income")
    ):
        return "currency"
    if has_column_name_term(name, ("percent", "percentage", "rate", "ratio")) or (
        len(text) and text.str.endswith("%").all()
    ):
        return "percentage"
    if has_column_name_term(
        name, ("duration", "elapsed", "time_taken", "latency", "seconds", "minutes", "hours")
    ):
        return "duration"
    if has_column_name_term(
        name,
        ("country", "state", "province", "city", "latitude", "longitude", "postal", "zipcode", "zip_code"),
    ):
        return "geographic"
    ordinal_levels = {"very low", "low", "medium", "high", "very high", "poor", "fair", "good", "excellent", "small", "medium", "large"}
    if inferred_type == "categorical" and len(text) >= 2 and text.nunique() <= 7 and set(text.unique()).issubset(ordinal_levels):
        return "ordinal"
    return inferred_type


def _is_identifier(name: str, series: pd.Series) -> bool:
    if _looks_like_identifier_name(name):
        return True
    values = series.dropna()
    numeric = _numeric_values(values)
    parsed_values = values.map(parse_numeric_value).dropna()
    if (
        (len(numeric) and (numeric % 1 != 0).any())
        or (len(parsed_values) and (parsed_values % 1 != 0).any())
    ):
        return False
    return len(values) > 0 and values.nunique(dropna=True) == len(values) and len(values) >= 20


def _is_calendar_year(name: str, values: pd.Series) -> bool:
    """Calendar years are dimensions, not quantities to average or sum."""
    if not has_column_name_term(name, ("year", "yr")):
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


_PREFERRED_TARGET_TERMS = {
    "depression", "depressed", "attack", "outcome", "target", "label", "class", "response"
}
_POSITIVE_LABELS = {
    "yes", "true", "1", "positive", "depressed", "at risk", "attack", "attacked",
    "malicious", "ddos", "dos", "malware", "intrusion", "exploit", "phishing",
    "ransomware", "portscan", "heartbleed", "infiltration", "brute force", "bot",
}


def _positive_label(values: pd.Series) -> str | None:
    for value in values.unique():
        normalized = " ".join(re.findall(r"[a-z0-9]+", str(value).casefold()))
        if normalized in _POSITIVE_LABELS:
            return str(value)
    return None


def _detect_target(
    data: pd.DataFrame,
    columns: list[dict],
    selected_target_column: str | None = None,
) -> tuple[str | None, str | None]:
    if selected_target_column:
        column = next((item for item in columns if item["name"] == selected_target_column), None)
        if column is None:
            raise ValueError("The selected classification column is not in this dataset.")
        if column["classification"] == "identifier" or not 2 <= column["unique_count"] <= 20:
            raise ValueError("Choose a non-identifier column with 2 to 20 distinct values.")
        values = data[selected_target_column].dropna().astype(str).str.strip()
        positive_label = _positive_label(values) if column["unique_count"] == 2 else None
        return selected_target_column, positive_label

    for column in columns:
        name = column["name"]
        if (
            has_column_name_term(name, tuple(_PREFERRED_TARGET_TERMS))
            and column["classification"] != "identifier"
            and 2 <= column["unique_count"] <= 20
        ):
            values = data[name].dropna().astype(str).str.strip()
            if column["unique_count"] > 2:
                return name, None
            return name, _positive_label(values)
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


def _column_type(
    series: pd.Series,
) -> tuple[str, pd.Series | None, DateFormatInference]:
    values = series.loc[~_missing_mask(series)]
    if values.empty:
        return "empty", None, DateFormatInference(None)

    lowered = values.astype(str).str.strip().str.casefold()
    if lowered.isin({"true", "false", "yes", "no"}).all():
        return "boolean", None, DateFormatInference(None)

    numeric = pd.to_numeric(values, errors="coerce")
    if numeric.notna().all():
        return "numeric", numeric.where(np.isfinite(numeric)).dropna(), DateFormatInference(None)

    date_inference = infer_datetime_format(values)
    if date_inference.date_format is not None or date_inference.is_datetime:
        return "datetime", None, date_inference

    return "categorical", None, date_inference


def build_classification_model(
    data: pd.DataFrame,
    columns: list[dict],
    target_column: str | None,
    feature_columns: list[str] | None = None,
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

    metadata_by_name = {column["name"]: column for column in columns}
    if feature_columns is None:
        feature_columns = [
            column["name"]
            for column in columns
            if column["name"] != target_column
            and column["classification"] != "identifier"
            and column["inferred_type"] != "empty"
            and column["name"] in data.columns
        ]
    else:
        feature_columns = [
            name
            for name in feature_columns
            if name != target_column
            and name in data.columns
            and name in metadata_by_name
            and metadata_by_name[name]["classification"] != "identifier"
            and metadata_by_name[name]["inferred_type"] != "empty"
        ]
    if not feature_columns:
        return {**unavailable, "reason": "No supported comparison columns were available."}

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
        encoder = OneHotEncoder(handle_unknown="ignore", sparse_output=True)
    except TypeError:
        encoder = OneHotEncoder(handle_unknown="ignore", sparse=True)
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
    data: pd.DataFrame,
    *,
    type_overrides: dict[str, str] | None = None,
    target_column: str | None = None,
) -> dict:
    columns = []
    numeric_data: dict[str, pd.Series] = {}
    datetime_data: dict[str, pd.Series] = {}
    missing_cells = 0
    date_warnings: list[str] = []

    for column in data.columns:
        series = data[column]
        missing_mask = _missing_mask(series)
        missing_count = int(missing_mask.sum())
        missing_cells += missing_count
        non_missing = series.loc[~missing_mask]
        inferred_type, numeric, date_inference = _column_type(series)
        if type_overrides and str(column) in type_overrides:
            inferred_type = type_overrides[str(column)]
            numeric = (
                _numeric_values(series)
                if pd.api.types.is_numeric_dtype(series)
                else series.map(parse_numeric_value).dropna()
            ) if inferred_type == "numeric" else None
            if inferred_type == "datetime" and not (
                date_inference.date_format is not None or date_inference.is_datetime
            ):
                inferred_type = "categorical"
                date_inference = DateFormatInference(None, ambiguous=True)
        classification = _semantic_classification(column, non_missing, inferred_type)

        if inferred_type == "datetime":
            datetime_data[str(column)] = parse_datetime_series(
                series, date_inference.date_format
            )
        elif date_inference.ambiguous:
            date_warnings.append(
                f"Column '{column}' contains ambiguous or inconsistent date formats and was kept categorical."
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
                "count": int(len(numeric)),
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
                "date_format": date_inference.date_format,
                "date_format_ambiguous": date_inference.ambiguous,
                "missing_count": missing_count,
                "missing_percentage": round(missing_count / len(data) * 100, 2) if len(data) else 0,
                "unique_count": int(non_missing.nunique()),
                "statistics": statistics,
                "histogram": histogram,
                "top_values": top_values,
            }
        )

    target_column, positive_label = _detect_target(data, columns, target_column)
    year_columns = {
        name for name, values in numeric_data.items()
        if _is_calendar_year(name, values)
    }
    visual_numeric_columns = [
        name for name in numeric_data
        if not _looks_like_identifier_name(name) and name != target_column and name not in year_columns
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
    measure_metadata_by_name = {column["name"]: column for column in columns}
    measure_column = next(
        (
            name for name in visual_numeric_columns
            if measure_metadata_by_name[name]["classification"]
            in {"currency", "percentage", "duration"}
            or has_column_name_term(name, measure_terms)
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
        if measure_column and (
            measure_classification in {"percentage", "duration"}
            or has_column_name_term(
                measure_column,
                (
                    "average", "mean", "score", "rating", "temperature",
                    "temp", "age", "latency",
                ),
            )
        ):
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
            if not has_column_name_term(
                str(name),
                ("id", "uuid", "guid", "hash", "key", "identifier", "code"),
            ):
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
    analytical_warnings = date_warnings.copy()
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
    for metric_name, terms, statistic in (
        ("average", ("cgpa", "score", "rating", "grade"), "mean"),
        ("median", ("cost", "amount", "price", "income", "revenue"), "median"),
    ):
        candidate = next(
            (
                column for column in columns
                if column["inferred_type"] == "numeric"
                and has_column_name_term(column["name"], terms)
            ),
            None,
        )
        if candidate is None:
            numeric_candidates = [column for column in columns if column["inferred_type"] == "numeric" and column["classification"] != "identifier" and column["name"] not in year_columns]
            candidate = numeric_candidates[0 if metric_name == "average" else min(1, len(numeric_candidates) - 1)] if numeric_candidates else None
        if candidate and candidate.get("statistics"):
            supporting_metrics[metric_name] = {"column": candidate["name"], "value": candidate["statistics"].get(statistic)}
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
        segment_charts, segment_warnings = _build_segment_charts(
            data, columns, target_column, positive_label
        )
        analytical_warnings.extend(segment_warnings)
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
    classification_model = build_classification_model(data, columns, target_column)
    duplicate_rows = int(data.duplicated().sum())
    insights = _build_insights(data, columns, measure_column, date_column, duplicate_rows, missing_cells)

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
                measure = grouped[measure_name].dropna(subset=["count"])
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
        "duplicate_rows": duplicate_rows,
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
        "target": target_summary,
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
