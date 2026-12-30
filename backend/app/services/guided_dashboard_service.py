"""Build bounded-data comparisons for the guided dashboard."""

import math
from typing import Any

import numpy as np
import pandas as pd

from app.services.analysis_service import build_classification_model
from app.services.processing_service import (
    has_column_name_term,
    infer_datetime_format,
    parse_datetime_series,
)

MIN_COMBINED_GROUP_SIZE = 30
MAX_CATEGORICAL_VALUES = 12
AFFIRMATIVE_VALUES = {"1", "pass", "true", "yes"}
def _clean_strings(series: pd.Series) -> pd.Series:
    return series.astype("string").str.strip().replace("", pd.NA)


def _is_identifier(name: str, metadata: dict[str, Any]) -> bool:
    return (
        metadata.get("classification") == "identifier"
        or has_column_name_term(
            name, ("id", "uuid", "guid", "hash", "key", "identifier", "serial", "no")
        )
    )


def _column_kind(series: pd.Series, metadata: dict[str, Any]) -> str:
    inferred_type = metadata.get("inferred_type")
    if metadata.get("date_format_ambiguous"):
        return "categorical"
    if inferred_type in {"numeric", "datetime", "boolean", "categorical"}:
        return inferred_type

    values = _clean_strings(series).dropna()
    if values.empty:
        return "empty"
    lowered = values.str.casefold()
    if lowered.isin({"true", "false", "yes", "no"}).all():
        return "boolean"
    numeric = pd.to_numeric(values, errors="coerce")
    if numeric.notna().all():
        return "numeric"
    date_inference = infer_datetime_format(values)
    if date_inference.date_format is not None or date_inference.is_datetime:
        return "datetime"
    return "categorical"


def _numeric_series(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    return numeric.where(np.isfinite(numeric))


def _date_series(series: pd.Series, date_format: str | None = None) -> pd.Series:
    if date_format is None:
        date_format = infer_datetime_format(series).date_format
    return parse_datetime_series(series, date_format)


def _topic_groups(
    data: pd.DataFrame,
    name: str,
    kind: str,
    date_format: str | None = None,
) -> list[tuple[str, pd.Series]]:
    series = data[name]
    if kind in {"categorical", "boolean"}:
        values = _clean_strings(series)
        if values.nunique(dropna=True) > MAX_CATEGORICAL_VALUES:
            return []
        unique_values = sorted(values.dropna().unique().tolist(), key=str.casefold)
        return [
            (value, values.eq(value).fillna(False))
            for value in unique_values
        ]

    if kind == "numeric":
        numeric = _numeric_series(series)
        unique_values = sorted(numeric.dropna().unique().tolist())
        if len(unique_values) <= MAX_CATEGORICAL_VALUES:
            return [
                (format(value, "g"), numeric.eq(value).fillna(False))
                for value in unique_values
            ]

        boundaries = sorted({
            float(numeric.quantile(1 / 3)),
            float(numeric.quantile(2 / 3)),
        })
        if len(boundaries) == 1:
            low, high = boundaries[0], boundaries[0]
            definitions = [
                (f"Low (up to {low:g})", numeric.le(low)),
                (f"High (above {low:g})", numeric.gt(low)),
            ]
        else:
            low, high = boundaries
            definitions = [
                (f"Low (up to {low:g})", numeric.le(low)),
                (f"Middle (above {low:g} to {high:g})", numeric.gt(low) & numeric.le(high)),
                (f"High (above {high:g})", numeric.gt(high)),
            ]
        return [
            (label, mask.fillna(False))
            for label, mask in definitions
            if bool(mask.fillna(False).any())
        ]

    if kind == "datetime":
        dates = _date_series(series, date_format)
        months = dates.dt.strftime("%Y-%m")
        month_values = sorted(months.dropna().unique().tolist())
        if 2 <= len(month_values) <= 24:
            return [
                (value, months.eq(value).fillna(False))
                for value in month_values
            ]
        years = dates.dt.strftime("%Y")
        year_values = sorted(years.dropna().unique().tolist())
        if 2 <= len(year_values) <= MAX_CATEGORICAL_VALUES:
            return [
                (value, years.eq(value).fillna(False))
                for value in year_values
            ]
    return []


def _default_value(values: list[str]) -> str | None:
    return next(
        (value for value in values if value.casefold() in AFFIRMATIVE_VALUES),
        values[0] if values else None,
    )


def build_guided_dashboard_options(
    data: pd.DataFrame,
    columns: list[dict[str, Any]],
    analysis_scope: dict[str, Any],
) -> dict[str, Any]:
    metadata_by_name = {
        str(column.get("name")): column
        for column in columns
        if column.get("name") is not None
    }
    options = []
    for name in map(str, data.columns):
        metadata = metadata_by_name.get(name, {})
        kind = _column_kind(data[name], metadata)
        identifier = _is_identifier(name, metadata)
        numeric_values = _numeric_series(data[name]).dropna()
        if kind in {"categorical", "boolean"}:
            cleaned_values = _clean_strings(data[name])
            if cleaned_values.nunique(dropna=True) <= MAX_CATEGORICAL_VALUES:
                values = sorted(cleaned_values.dropna().unique().tolist(), key=str.casefold)
            else:
                values = []
        elif kind == "numeric" and numeric_values.nunique() == 2:
            values = sorted({format(float(value), "g") for value in numeric_values.unique()})
        else:
            values = []
        can_be_outcome = not identifier and (
            (kind in {"categorical", "boolean"} and 2 <= len(values) <= MAX_CATEGORICAL_VALUES)
            or (kind == "numeric" and numeric_values.nunique() >= 2)
        )
        can_be_topic = (
            not identifier
            and len(_topic_groups(data, name, kind, metadata.get("date_format"))) >= 2
        )
        outcome_values = values
        options.append(
            {
                "name": name,
                "kind": kind,
                "can_be_outcome": can_be_outcome,
                "can_be_topic": can_be_topic,
                "values": outcome_values,
                "default_value": _default_value(outcome_values),
            }
        )

    outcomes = [option for option in options if option["can_be_outcome"]]
    default_outcome = next(
        (
            option for option in outcomes
            if any(value.casefold() in AFFIRMATIVE_VALUES for value in option["values"])
        ),
        outcomes[0] if outcomes else None,
    )
    return {
        "columns": options,
        "default_outcome_column": default_outcome["name"] if default_outcome else None,
        "analysis_scope": analysis_scope,
    }


def _make_point(
    label: str,
    group_mask: pd.Series,
    outcome_valid: pd.Series,
    metric: str,
    outcome_values: pd.Series,
    selected_value: str | float | None,
) -> dict[str, Any] | None:
    valid_group = group_mask & outcome_valid
    records = int(valid_group.sum())
    if records == 0:
        return None
    if metric == "average":
        value = float(round(float(outcome_values.loc[valid_group].mean()), 2))
        outcome_count = None
    else:
        outcome_count = int(outcome_values.loc[valid_group].eq(selected_value).sum())
        value = math.floor((outcome_count * 100 / records * 10) + 0.5) / 10
    return {
        "label": label,
        "value": value,
        "records": records,
        "outcome_count": outcome_count,
    }


def _comparison(
    topic_names: list[str],
    topic_groups: list[list[tuple[str, pd.Series]]],
    outcome_column: str,
    outcome_values: pd.Series,
    outcome_valid: pd.Series,
    metric: str,
    selected_value: str | float | None,
    *,
    combined: bool = False,
) -> dict[str, Any]:
    points = []
    omitted_small_groups = 0
    if combined:
        for first_label, first_mask in topic_groups[0]:
            for second_label, second_mask in topic_groups[1]:
                point = _make_point(
                    f"{first_label} + {second_label}",
                    first_mask & second_mask,
                    outcome_valid,
                    metric,
                    outcome_values,
                    selected_value,
                )
                if point is None:
                    continue
                if point["records"] < MIN_COMBINED_GROUP_SIZE:
                    omitted_small_groups += 1
                else:
                    points.append(point)
        title = "Both topics together"
    else:
        topic_name = topic_names[0]
        for label, mask in topic_groups[0]:
            point = _make_point(
                label,
                mask,
                outcome_valid,
                metric,
                outcome_values,
                selected_value,
            )
            if point:
                points.append(point)
        title = f"{topic_name} and {outcome_column}"

    return {
        "title": title,
        "topic_columns": topic_names,
        "points": points,
        "omitted_small_groups": omitted_small_groups,
    }


def _reverse_comparison(
    topic_names: list[str],
    topic_groups: list[list[tuple[str, pd.Series]]],
    outcome_values: pd.Series,
    outcome_valid: pd.Series,
    *,
    minimum_group_size: int | None = None,
) -> dict[str, Any]:
    if len(topic_groups) == 1:
        comparison_groups = topic_groups[0]
    else:
        comparison_groups = [
            (f"{first_label} + {second_label}", first_mask & second_mask)
            for first_label, first_mask in topic_groups[0]
            for second_label, second_mask in topic_groups[1]
        ]
    omitted_small_groups = 0
    if minimum_group_size is not None:
        retained_groups = []
        for label, group_mask in comparison_groups:
            if int((group_mask & outcome_valid).sum()) < minimum_group_size:
                omitted_small_groups += 1
            else:
                retained_groups.append((label, group_mask))
        comparison_groups = retained_groups

    topic_valid = pd.Series(False, index=outcome_values.index)
    for _, group_mask in comparison_groups:
        topic_valid |= group_mask

    outcome_groups = []
    outcome_classes = sorted(
        outcome_values.dropna().unique().tolist(),
        key=lambda value: str(value).casefold(),
    )
    for outcome_class in outcome_classes:
        outcome_mask = outcome_values.eq(outcome_class).fillna(False) & topic_valid & outcome_valid
        records = int(outcome_mask.sum())
        if records == 0:
            continue
        points = []
        for label, comparison_mask in comparison_groups:
            group_records = int((outcome_mask & comparison_mask).sum())
            if group_records == 0:
                continue
            value = math.floor((group_records * 100 / records * 10) + 0.5) / 10
            points.append({
                "label": label,
                "value": value,
                "records": group_records,
            })
        label = (
            format(float(outcome_class), "g")
            if isinstance(outcome_class, (int, float, np.number))
            else str(outcome_class)
        )
        outcome_groups.append({
            "outcome_value": label,
            "records": records,
            "points": points,
        })

    return {
        "topic_columns": topic_names,
        "outcome_groups": outcome_groups,
        "omitted_small_groups": omitted_small_groups,
    }


def build_guided_dashboard(
    data: pd.DataFrame,
    columns: list[dict[str, Any]],
    *,
    outcome_column: str,
    outcome_value: str | None,
    topic_columns: list[str],
    chart_type: str,
    analysis_scope: dict[str, Any],
) -> dict[str, Any]:
    if not 1 <= len(topic_columns) <= 2 or len(set(topic_columns)) != len(topic_columns):
        raise ValueError("Choose one or two different topics to compare.")
    if outcome_column in topic_columns:
        raise ValueError("Choose comparison topics different from the selected outcome.")
    if outcome_column not in data.columns or any(name not in data.columns for name in topic_columns):
        raise ValueError("Choose columns that exist in the selected dataset.")

    metadata_by_name = {
        str(column.get("name")): column
        for column in columns
        if column.get("name") is not None
    }
    option_data = build_guided_dashboard_options(data, columns, analysis_scope)
    options_by_name = {option["name"]: option for option in option_data["columns"]}
    outcome_option = options_by_name.get(outcome_column)
    if not outcome_option or not outcome_option["can_be_outcome"]:
        raise ValueError("Choose a supported outcome column.")
    if any(
        not options_by_name.get(name, {}).get("can_be_topic")
        for name in topic_columns
    ):
        raise ValueError("Choose one or two supported comparison topics.")

    outcome_kind = outcome_option["kind"]
    outcome_value_display: str | None
    if outcome_kind == "numeric" and not outcome_option["values"]:
        outcome_values = _numeric_series(data[outcome_column])
        outcome_valid = outcome_values.notna()
        selected_value = None
        outcome_value_display = None
        metric = "average"
    else:
        outcome_value_display = str(outcome_value or "").strip()
        if outcome_value_display not in outcome_option["values"]:
            raise ValueError("Choose an available answer for the selected outcome.")
        if outcome_kind == "numeric":
            outcome_values = _numeric_series(data[outcome_column])
            selected_value = float(outcome_value_display)
        else:
            outcome_values = _clean_strings(data[outcome_column])
            selected_value = outcome_value_display
        outcome_valid = outcome_values.notna()
        metric = "percentage"

    topic_groups = []
    for name in topic_columns:
        kind = _column_kind(data[name], metadata_by_name.get(name, {}))
        groups = _topic_groups(
            data,
            name,
            kind,
            metadata_by_name.get(name, {}).get("date_format"),
        )
        if len(groups) < 2:
            raise ValueError(f"{name} does not have enough usable groups to compare.")
        topic_groups.append(groups)

    comparisons = [
        _comparison(
            [name],
            [groups],
            outcome_column,
            outcome_values,
            outcome_valid,
            metric,
            selected_value,
        )
        for name, groups in zip(topic_columns, topic_groups)
    ]
    if len(topic_columns) == 2:
        comparisons.append(
            _comparison(
                topic_columns,
                topic_groups,
                outcome_column,
                outcome_values,
                outcome_valid,
                metric,
                selected_value,
                combined=True,
            )
        )

    reverse_comparisons = []
    if metric == "percentage":
        reverse_specs = [
            ([name], [groups])
            for name, groups in zip(topic_columns, topic_groups)
        ]
        if len(topic_columns) == 2:
            reverse_specs.append((topic_columns, topic_groups))
        reverse_comparisons = [
            _reverse_comparison(
                names,
                groups,
                outcome_values,
                outcome_valid,
                minimum_group_size=MIN_COMBINED_GROUP_SIZE if len(names) > 1 else None,
            )
            for names, groups in reverse_specs
        ]

    classification_model = (
        build_classification_model(
            data,
            columns,
            outcome_column,
            feature_columns=topic_columns,
        )
        if metric == "percentage"
        else {
            "available": False,
            "target_column": outcome_column,
            "reason": "Classification needs a categorical result. This numeric result is shown as an average instead.",
        }
    )

    return {
        "outcome_column": outcome_column,
        "outcome_value": outcome_value_display,
        "outcome_kind": outcome_kind,
        "metric": metric,
        "chart_type": chart_type,
        "topic_columns": topic_columns,
        "comparisons": comparisons,
        "reverse_comparisons": reverse_comparisons,
        "classification_model": classification_model,
        "minimum_group_size": MIN_COMBINED_GROUP_SIZE,
        "analysis_scope": analysis_scope,
    }
