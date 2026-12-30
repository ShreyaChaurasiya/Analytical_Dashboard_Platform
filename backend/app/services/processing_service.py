"""Prepare an analysis-only copy of a dataset without changing its source file."""

import math
import re
from dataclasses import dataclass
from datetime import datetime

import pandas as pd


DEFAULT_MISSING_MARKERS = {
    "", "n/a", "n.a.", "not available", "missing", "null", "none", "nan", "<na>",
}
_IDENTIFIER_NAME = re.compile(
    r"unnamed:",
    re.IGNORECASE,
)
_IDENTIFIER_TERMS = (
    "id", "uuid", "guid", "hash", "key", "identifier", "code",
    "phone", "mobile", "postal", "postcode", "zip",
)
_THOUSANDS = re.compile(
    r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})+,\d{3})"
    r"(\.\d+)?([eE][+-]?\d+)?$"
)
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y.%m.%d",
    "%Y%m%d",
    "%m/%d/%Y",
    "%d/%m/%Y",
    "%m-%d-%Y",
    "%d-%m-%Y",
    "%m/%d/%y",
    "%d/%m/%y",
    "%m-%d-%y",
    "%d-%m-%y",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S.%f",
    "%Y-%m-%dT%H:%M:%S.%f",
    "%Y-%m-%d %I:%M:%S %p",
    "%Y-%m-%dT%I:%M:%S %p",
    "%Y-%m-%d %H:%M:%S%z",
    "%Y-%m-%dT%H:%M:%S%z",
    "%Y-%m-%d %H:%M:%S.%f%z",
    "%Y-%m-%dT%H:%M:%S.%f%z",
    "%m/%d/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M:%S",
    "%m-%d-%Y %H:%M:%S",
    "%d-%m-%Y %H:%M:%S",
)


@dataclass(frozen=True)
class DateFormatInference:
    date_format: str | None
    ambiguous: bool = False
    is_datetime: bool = False


def infer_datetime_format(series: pd.Series) -> DateFormatInference:
    """Infer one consistent strptime format, refusing ambiguous day/month data."""
    if pd.api.types.is_datetime64_any_dtype(series):
        return DateFormatInference(None, is_datetime=True)

    values = series.dropna().astype("string").str.strip()
    values = values[values.ne("")]
    if values.empty:
        return DateFormatInference(None)

    def matching_formats(value: str) -> list[str]:
        matches = []
        for date_format in _DATE_FORMATS:
            try:
                datetime.strptime(value, date_format)
            except ValueError:
                continue
            matches.append(date_format)
        return matches

    first_candidates = matching_formats(str(values.iloc[0]))

    complete_matches = {}
    for date_format in first_candidates:
        parsed = pd.to_datetime(
            values, format=date_format, errors="coerce", utc=True
        )
        if parsed.notna().all():
            complete_matches[date_format] = parsed
    if complete_matches:
        parsed_values = list(complete_matches.values())
        if any(not parsed_values[0].equals(other) for other in parsed_values[1:]):
            return DateFormatInference(None, ambiguous=True)
        return DateFormatInference(next(iter(complete_matches)))

    valid_values = pd.Series(False, index=values.index)
    used_formats = set()
    for date_format in first_candidates:
        parsed = pd.to_datetime(
            values, format=date_format, errors="coerce", utc=True
        )
        valid = parsed.notna()
        if valid.any():
            used_formats.add(date_format)
            valid_values |= valid

    while not valid_values.all():
        remaining = values.loc[~valid_values]
        candidates = matching_formats(str(remaining.iloc[0]))
        if not candidates:
            return DateFormatInference(
                None,
                ambiguous=len(used_formats) > 1,
            )
        best_parsed = None
        best_format = None
        best_count = 0
        for date_format in candidates:
            parsed = pd.to_datetime(
                remaining, format=date_format, errors="coerce", utc=True
            )
            count = int(parsed.notna().sum())
            if count > best_count:
                best_parsed = parsed
                best_format = date_format
                best_count = count
        if best_parsed is None or best_format is None:
            return DateFormatInference(None, ambiguous=len(used_formats) > 1)
        used_formats.add(best_format)
        valid_values.loc[best_parsed.index[best_parsed.notna()]] = True
    if len(used_formats) > 1:
        return DateFormatInference(None, ambiguous=True)
    return DateFormatInference(None)


def parse_datetime_series(
    series: pd.Series, date_format: str | None
) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.to_datetime(series, errors="coerce", utc=True)
    if date_format is None:
        return pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns, UTC]")
    values = series.astype("string").str.strip().replace("", pd.NA)
    return pd.to_datetime(values, format=date_format, errors="coerce", utc=True)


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
    explicit_negative = text.startswith("-")
    if text.startswith(("-", "+")):
        text = text[1:].strip()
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
    if negative or explicit_negative:
        number = -number
    return number if math.isfinite(number) else None


def _column_name_words(name: str) -> tuple[str, ...]:
    separated = re.sub(
        r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])",
        " ",
        str(name),
    )
    return tuple(re.findall(r"[a-z0-9]+", separated.casefold()))


def has_column_name_term(name: str, terms: tuple[str, ...]) -> bool:
    words = _column_name_words(name)
    for term in terms:
        term_words = _column_name_words(term)
        if any(
            words[index:index + len(term_words)] == term_words
            for index in range(len(words) - len(term_words) + 1)
        ):
            return True
    return False


def _looks_like_identifier(name: str, values: pd.Series) -> bool:
    if _IDENTIFIER_NAME.search(name) or has_column_name_term(
        name, _IDENTIFIER_TERMS
    ):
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
        "numeric_unparseable_examples": {},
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
        if parsed.isna().any():
            report["numeric_unparseable_examples"][column] = [
                str(value)[:120]
                for value in remaining.loc[parsed.isna()].drop_duplicates().head(5)
            ]

    return prepared, report


def prepare_dataframe(data: pd.DataFrame) -> pd.DataFrame:
    """Compatibility helper returning only the prepared copy."""
    return prepare_dataframe_with_report(data)[0]
