"""Prepare an analysis-only copy of a dataset without changing its source file."""

import math
import re

import pandas as pd


DEFAULT_MISSING_MARKERS = {
    "", "n/a", "n.a.", "not available", "missing", "null", "none", "nan", "<na>",
}
_IDENTIFIER_NAME = re.compile(
    r"(^|[_\s-])(id|uuid|guid|hash|key|identifier|code|phone|mobile|postal|postcode|zip)([_\s-]|$)|"
    r"(id|uuid|guid|hash|key|identifier|code|phone|mobile|postal|postcode|zip)$",
    re.IGNORECASE,
)
_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+(\.\d+)?([eE][+-]?\d+)?$")


def parse_numeric_value(value: object) -> float | None:
    """Parse an unambiguous numeric scalar without guessing locale formats."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        return number if math.isfinite(number) else None
    if not isinstance(value, str):
        return None

    text = value.strip().replace("\u00a0", " ")
    if not text or text.casefold() in DEFAULT_MISSING_MARKERS:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    text = re.sub(r"\s*%\s*$", "", text)
    text = re.sub(r"^[\$€£₹]\s*", "", text)
    text = re.sub(r"\s*[\$€£₹]$", "", text)
    if "," in text:
        if not _THOUSANDS.fullmatch(text):
            return None
        text = text.replace(",", "")
    try:
        number = float(text)
    except ValueError:
        return None
    if negative:
        number = -number
    return number if math.isfinite(number) else None


def _looks_like_identifier(name: str, values: pd.Series) -> bool:
    if _IDENTIFIER_NAME.search(name):
        return True
    # Preserve values such as 00127; these commonly encode postal codes or IDs.
    return values.map(
        lambda value: isinstance(value, str) and bool(re.fullmatch(r"0\d+", value.strip()))
    ).any()


def prepare_dataframe_with_report(
    data: pd.DataFrame, *, infer_numeric: bool = True
) -> tuple[pd.DataFrame, dict]:
    """Trim labels and text, and normalize known missing markers to null.

    The original upload remains untouched. ``NA`` is deliberately preserved
    because it may be a valid category, for example a region abbreviation.
    Entirely blank rows are retained so quality analysis can report them.
    """
    if not isinstance(data, pd.DataFrame):
        raise TypeError("Dataset preparation expects a pandas DataFrame.")

    prepared = data.copy()
    original_headers = [str(column) for column in prepared.columns]
    headers = [column.strip() for column in original_headers]
    if any(not header for header in headers):
        raise ValueError("Every dataset column needs a non-empty name.")
    if len({header.casefold() for header in headers}) != len(headers):
        raise ValueError("Dataset column names must be unique after trimming whitespace.")
    prepared.columns = headers

    report = {
        "trimmed_headers": [
            {"from": before, "to": after}
            for before, after in zip(original_headers, headers)
            if before != after
        ],
        "trimmed_text_values": {},
        "normalized_missing_values": {},
        "numeric_parseable_values": {},
        "numeric_populated_values": {},
        "numeric_columns": [],
        "partially_numeric_columns": [],
        "preserved_identifier_columns": [],
    }

    for column in prepared.columns:
        if not (
            pd.api.types.is_object_dtype(prepared[column])
            or pd.api.types.is_string_dtype(prepared[column])
        ):
            continue
        original = prepared[column]
        cleaned = original.map(
            lambda value: value.replace("\u00a0", " ").strip() if isinstance(value, str) else value
        )
        trimmed_count = sum(
            isinstance(before, str) and before != after
            for before, after in zip(original, cleaned)
        )
        report["trimmed_text_values"][column] = int(trimmed_count)
        is_missing = cleaned.map(
            lambda value: isinstance(value, str)
            and value.casefold() in DEFAULT_MISSING_MARKERS
        )
        report["normalized_missing_values"][column] = int(is_missing.sum())
        prepared[column] = cleaned.mask(is_missing, pd.NA)

        remaining = prepared[column].dropna()
        if remaining.empty:
            continue
        if _looks_like_identifier(str(column), remaining):
            report["preserved_identifier_columns"].append(column)
            continue
        parsed = remaining.map(parse_numeric_value)
        report["numeric_parseable_values"][column] = int(parsed.notna().sum())
        report["numeric_populated_values"][column] = int(len(remaining))
        # Convert only when every populated value is understood. Mixed or
        # ambiguous values stay intact for review rather than being discarded.
        if infer_numeric and parsed.notna().all():
            prepared[column] = prepared[column].map(parse_numeric_value).astype("Float64")
            report["numeric_columns"].append(column)
        elif parsed.notna().any():
            report["partially_numeric_columns"].append(column)

    return prepared, report


def prepare_dataframe(data: pd.DataFrame) -> pd.DataFrame:
    """Compatibility helper returning only the prepared copy."""
    return prepare_dataframe_with_report(data)[0]
