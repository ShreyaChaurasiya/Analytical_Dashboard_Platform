"""Missing-value, duplicate-row, and numeric-outlier checks."""

import pandas as pd

from app.services.analysis_service import _is_identifier, _missing_mask, _numeric_values
from app.services.processing_service import _looks_like_identifier, parse_numeric_value


def find_quality_issues(data: pd.DataFrame) -> list[dict]:
    issues: list[dict] = []

    for column in data.columns:
        missing_count = int(_missing_mask(data[column]).sum())
        if missing_count:
            percentage = round(missing_count / len(data) * 100, 2)
            issues.append(
                {
                    "issue_type": "missing_values",
                    "column_name": str(column),
                    "severity": "high" if percentage >= 50 else "medium",
                    "affected_rows": missing_count,
                    "description": (
                        f"{missing_count} of {len(data)} rows "
                        f"({percentage}%) have a missing value."
                    ),
                    "details": {
                        "missing_count": missing_count,
                        "row_count": len(data),
                        "percentage": percentage,
                    },
                }
            )

    duplicate_count = int(data.duplicated().sum())
    if duplicate_count:
        issues.append(
            {
                "issue_type": "duplicate_rows",
                "column_name": None,
                "severity": "medium",
                "affected_rows": duplicate_count,
                "description": f"{duplicate_count} duplicate rows were found.",
                "details": {"duplicate_rows": duplicate_count},
            }
        )

    for column in data.columns:
        series = data[column]
        missing = _missing_mask(series)
        if pd.api.types.is_numeric_dtype(series):
            numeric_for_check = pd.to_numeric(series, errors="coerce")
            non_finite_count = int(numeric_for_check.isin([float("inf"), float("-inf")]).sum())
            if non_finite_count:
                issues.append(
                    {
                        "issue_type": "non_finite_numeric_values",
                        "column_name": str(column),
                        "severity": "medium",
                        "affected_rows": non_finite_count,
                        "description": f"{non_finite_count} values are infinite and cannot be plotted or used in numeric summaries.",
                        "details": {"non_finite_values": non_finite_count},
                    }
                )
        populated = series.loc[~missing]
        if (
            len(populated) >= 2
            and not pd.api.types.is_numeric_dtype(series)
            and not _looks_like_identifier(str(column), populated)
        ):
            parsed = populated.map(parse_numeric_value)
            parsed_count = int(parsed.notna().sum())
            if 0 < parsed_count < len(populated):
                unreadable_examples = [
                    str(value)[:120]
                    for value in populated.loc[parsed.isna()].drop_duplicates().head(5)
                ]
                issues.append(
                    {
                        "issue_type": "inconsistent_numeric_values",
                        "column_name": str(column),
                        "severity": "medium",
                        "affected_rows": len(populated) - parsed_count,
                        "description": (
                            f"{len(populated) - parsed_count} populated values could not be read "
                            "as numbers; the original column was kept unchanged for review."
                        ),
                        "details": {
                            "numeric_values": parsed_count,
                            "unparsed_values": len(populated) - parsed_count,
                            "populated_values": len(populated),
                            "unreadable_examples": unreadable_examples,
                            "suggested_action": "Confirm numeric conversion to analyze parseable values; unreadable values are excluded.",
                        },
                    }
                )
        values = _numeric_values(series)
        if (
            values.empty
            or values.isna().any()
            or len(values) < 4
            or _is_identifier(str(column), series)
        ):
            continue

        first_quartile = float(values.quantile(0.25))
        third_quartile = float(values.quantile(0.75))
        interquartile_range = third_quartile - first_quartile
        if interquartile_range <= 0:
            continue

        lower_bound = first_quartile - 1.5 * interquartile_range
        upper_bound = third_quartile + 1.5 * interquartile_range
        numeric_series = pd.to_numeric(series, errors="coerce").replace(
            [float("inf"), float("-inf")], pd.NA
        )
        outlier_mask = ~missing & (
            numeric_series.lt(lower_bound)
            | numeric_series.gt(upper_bound)
        ).fillna(False)
        outlier_count = int(outlier_mask.sum())
        if outlier_count:
            issues.append(
                {
                    "issue_type": "numeric_outliers",
                    "column_name": str(column),
                    "severity": "low",
                    "affected_rows": outlier_count,
                    "description": (
                        f"{outlier_count} values fall outside the 1.5×IQR range."
                    ),
                    "details": {
                        "lower_bound": round(lower_bound, 6),
                        "upper_bound": round(upper_bound, 6),
                        "method": "1.5 times the interquartile range",
                    },
                }
            )

    return issues
