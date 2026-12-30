"""Shared loading and preparation for analysis, charting, and previews."""

import csv
import math
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Callable, Iterator, Literal, overload

import pandas as pd

from app.services.processing_service import (
    _looks_like_identifier,
    parse_numeric_value,
    prepare_dataframe_with_report,
)
from app.services.validation_service import MAX_DATASET_ROWS, load_dataset_dataframe

MAX_NON_STREAMING_ANALYSIS_SIZE = 8 * 1024 * 1024
MAX_API_REQUEST_FILE_SIZE = MAX_NON_STREAMING_ANALYSIS_SIZE
STREAMING_ANALYSIS_FILE_TYPES = frozenset({"csv", "tsv", "txt", "parquet", "orc"})
API_REQUEST_FILE_SIZE_ERROR = (
    "Interactive analysis queries and charts are limited to files up to 8 MB."
)
MAX_ANALYSIS_FILE_SIZE = 1024 * 1024 * 1024
MAX_WORKBOOK_EXPANDED_SIZE = 128 * 1024 * 1024
MAX_WORKBOOK_COMPRESSION_RATIO = 40
MAX_SAMPLE_CELLS = 2_000_000
MAX_SAMPLE_ROWS = 50_000
TARGET_CHUNK_CELLS = 1_000_000


@dataclass(frozen=True)
class AnalysisInput:
    dataframe: pd.DataFrame
    row_count: int
    exact_missing_cells: int
    exact_missing_by_column: dict[str, int]
    sampled: bool
    type_overrides: dict[str, str]
    preparation_summary: dict


def validate_analysis_file_size(file_type: str, file_size: int) -> None:
    normalized_type = file_type.lower().lstrip(".")
    if file_size > MAX_ANALYSIS_FILE_SIZE:
        raise ValueError("Analysis supports files up to 1 GiB.")
    if (
        normalized_type not in STREAMING_ANALYSIS_FILE_TYPES
        and file_size > MAX_NON_STREAMING_ANALYSIS_SIZE
    ):
        raise ValueError(
            f"{normalized_type.upper()} files larger than 8 MB cannot be processed safely yet. "
            "Use CSV, TSV, TXT, Parquet, or ORC for larger files, or upload a smaller file."
        )


@dataclass(frozen=True)
class PreparedBatch:
    dataframe: pd.DataFrame
    preparation_summary: dict


def _text_delimiter(path: Path, file_type: str) -> str:
    if file_type == "tsv":
        return "\t"
    if file_type == "txt":
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            sample = source.read(65536)
        try:
            return csv.Sniffer().sniff(sample, delimiters=",\t;|").delimiter
        except csv.Error as error:
            raise ValueError(
                "Delimited text needs comma, tab, semicolon, or pipe separators."
            ) from error
    return ","


def _estimate_delimited_rows(path: Path) -> int:
    """Estimate rows without retaining file contents; quoted newlines can skew it."""
    physical_lines = 0
    last_byte = b"\n"
    with path.open("rb") as source:
        while block := source.read(1024 * 1024):
            physical_lines += block.count(b"\n")
            last_byte = block[-1:]
    if last_byte != b"\n":
        physical_lines += 1
    return max(0, physical_lines - 1)  # Exclude the header line.


def _check_workbook_archive(path: Path | bytes, file_type: str | None = None) -> None:
    if isinstance(path, bytes):
        if file_type not in {"xlsx", "ods"}:
            return
        source = BytesIO(path)
    else:
        if path.suffix.lower() not in {".xlsx", ".ods"}:
            return
        source = path
    if not zipfile.is_zipfile(source):
        return
    with zipfile.ZipFile(source) as archive:
        entries = archive.infolist()
    expanded_size = sum(entry.file_size for entry in entries)
    compressed_size = max(1, sum(entry.compress_size for entry in entries))
    if (
        expanded_size > MAX_WORKBOOK_EXPANDED_SIZE
        or expanded_size / compressed_size > MAX_WORKBOOK_COMPRESSION_RATIO
    ):
        raise ValueError(
            "This workbook expands beyond the safe analysis limit. Save it as CSV or reduce its size before analysis."
        )


def _iter_batches(path: Path, file_type: str, batch_rows: int) -> Iterator[pd.DataFrame]:
    if file_type in {"csv", "tsv", "txt"}:
        yield from pd.read_csv(
            path,
            sep=_text_delimiter(path, file_type),
            dtype=str,
            keep_default_na=False,
            chunksize=batch_rows,
            encoding="utf-8-sig",
        )
        return

    if file_type == "parquet":
        import pyarrow.parquet as parquet

        reader = parquet.ParquetFile(path)
        for batch in reader.iter_batches(batch_size=batch_rows):
            yield batch.to_pandas()
        return

    if file_type == "orc":
        import pyarrow.orc as orc

        reader = orc.ORCFile(path)
        for stripe in reader.iter_stripes():
            for batch in stripe.to_batches(max_chunksize=batch_rows):
                yield batch.to_pandas()
        return

    raise ValueError(
        f"{file_type.upper()} files larger than 8 MB cannot be analyzed safely yet. "
        "Use CSV, TSV, TXT, Parquet, or ORC for large files, or upload a smaller file."
    )


def _streaming_column_count(path: Path, file_type: str) -> int:
    if file_type in {"csv", "tsv", "txt"}:
        return len(
            pd.read_csv(
                path,
                sep=_text_delimiter(path, file_type),
                nrows=0,
                encoding="utf-8-sig",
            ).columns
        )
    if file_type == "parquet":
        import pyarrow.parquet as parquet

        return parquet.ParquetFile(path).metadata.num_columns
    import pyarrow.orc as orc

    return len(orc.ORCFile(path).schema.names)


def _expected_stream_rows(path: Path, file_type: str) -> int:
    if file_type in {"csv", "tsv", "txt"}:
        return _estimate_delimited_rows(path)
    if file_type == "parquet":
        import pyarrow.parquet as parquet

        return parquet.ParquetFile(path).metadata.num_rows
    import pyarrow.orc as orc

    return orc.ORCFile(path).metadata.nrows


def _iter_prepared_batches(
    source: Path | bytes,
    file_type: str,
    *,
    max_batch_rows: int,
) -> Iterator[PreparedBatch]:
    normalized_type = file_type.lower().lstrip(".")
    if isinstance(source, bytes):
        if not source:
            raise ValueError("The selected file is empty.")
        validate_analysis_file_size(normalized_type, len(source))
        _check_workbook_archive(source, normalized_type)
        prepared, preparation_summary = prepare_dataframe_with_report(
            load_dataset_dataframe(source, normalized_type)
        )
        yield PreparedBatch(prepared, preparation_summary)
        return

    path = source
    size = path.stat().st_size
    if size <= 0:
        raise ValueError("The selected file is empty.")
    validate_analysis_file_size(normalized_type, size)

    if normalized_type not in STREAMING_ANALYSIS_FILE_TYPES:
        _check_workbook_archive(path)
        prepared, preparation_summary = prepare_dataframe_with_report(
            load_dataset_dataframe(path.read_bytes(), normalized_type)
        )
        yield PreparedBatch(prepared, preparation_summary)
        return

    column_count = _streaming_column_count(path, normalized_type)
    if column_count < 1 or column_count > 500:
        raise ValueError("Files must contain between 1 and 500 columns.")
    batch_rows = max(
        1_000,
        min(max_batch_rows, TARGET_CHUNK_CELLS // column_count),
    )
    row_count = 0
    expected_columns = None
    batches = _iter_batches(path, normalized_type, batch_rows)
    try:
        for batch in batches:
            prepared, preparation_summary = prepare_dataframe_with_report(
                batch, infer_numeric=False
            )
            names = list(map(str, prepared.columns))
            if len(names) != column_count:
                raise ValueError(
                    "The file has inconsistent columns between data batches."
                )
            if expected_columns is None:
                expected_columns = names
            elif names != expected_columns:
                raise ValueError(
                    "The file has inconsistent column names between data batches."
                )
            row_count += len(prepared)
            if row_count > MAX_DATASET_ROWS:
                raise ValueError(
                    f"Files may contain at most {MAX_DATASET_ROWS:,} data rows."
                )
            yield PreparedBatch(prepared, preparation_summary)
    finally:
        close = getattr(batches, "close", None)
        if close:
            close()
    if row_count == 0:
        raise ValueError("Add at least one data row after the column headings.")


def _sample_limit(column_count: int) -> int:
    return max(1, min(MAX_SAMPLE_ROWS, MAX_SAMPLE_CELLS // max(1, column_count)))


def _numeric_values(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        values = pd.to_numeric(series, errors="coerce").dropna()
        return values[values.map(lambda value: math.isfinite(float(value)))]
    return series.map(parse_numeric_value).dropna()


def _numeric_aggregates(
    data: pd.DataFrame,
    preserved_identifiers: set[str] | None = None,
) -> dict[str, dict[str, int | float]]:
    aggregates = {}
    identifiers = preserved_identifiers or set()
    for column in data.columns:
        name = str(column)
        if name in identifiers or _looks_like_identifier(name, data[column].dropna()):
            continue
        values = _numeric_values(data[column])
        if values.size:
            aggregates[name] = {
                "count": len(values),
                "sum": math.fsum(float(value) for value in values),
            }
    return aggregates


def _sample_batch(
    previous: pd.DataFrame | None,
    batch: pd.DataFrame,
    seen_rows: int,
    limit: int,
    seed: int,
) -> pd.DataFrame:
    if seen_rows <= limit:
        return batch.copy() if previous is None else pd.concat([previous, batch], ignore_index=True)

    previous_count = len(previous) if previous is not None else 0
    new_count = min(len(batch), max(0, round(limit * len(batch) / seen_rows)))
    old_count = min(previous_count, limit - new_count)
    # Keep a non-empty sample from both earlier and later file regions when possible.
    if new_count == 0 and len(batch):
        new_count = 1
        old_count = min(previous_count, limit - 1)
    old_sample = previous.sample(n=old_count, random_state=seed) if previous is not None and old_count else None
    new_sample = batch.sample(n=new_count, random_state=seed + 1) if new_count else batch.head(0)
    if old_sample is None:
        return new_sample.reset_index(drop=True)
    if new_count == 0:
        return old_sample.reset_index(drop=True)
    return pd.concat([old_sample, new_sample], ignore_index=True)


def _collect_analysis_input(
    source: Path | bytes,
    file_type: str,
    *,
    report_progress: Callable[[int], None] | None = None,
    max_batch_rows: int = 100_000,
) -> AnalysisInput:
    """Stream supported large-file formats and cap formats without batch readers.

    Large-file summaries use a bounded, evenly maintained sample. Row and missing
    counts remain exact; distributional statistics and outlier checks use the sample.
    """
    normalized_type = file_type.lower().lstrip(".")

    if (
        isinstance(source, bytes)
        or normalized_type not in STREAMING_ANALYSIS_FILE_TYPES
    ):
        batch = next(
            _iter_prepared_batches(
                source, normalized_type, max_batch_rows=max_batch_rows
            )
        )
        prepared = batch.dataframe
        batch.preparation_summary["numeric_aggregates"] = _numeric_aggregates(
            prepared,
            set(batch.preparation_summary.get("preserved_identifier_columns", [])),
        )
        missing_by_column = {
            str(column): int(prepared[column].isna().sum()) for column in prepared.columns
        }
        return AnalysisInput(
            dataframe=prepared,
            row_count=len(prepared),
            exact_missing_cells=sum(missing_by_column.values()),
            exact_missing_by_column=missing_by_column,
            sampled=False,
            type_overrides={},
            preparation_summary=batch.preparation_summary,
        )

    # Bound both the parser batch and the retained sample by approximate cell count.
    path = source
    columns = _streaming_column_count(path, normalized_type)
    if columns < 1 or columns > 500:
        raise ValueError("Files must contain between 1 and 500 columns.")

    batch_rows = max(1000, min(max_batch_rows, TARGET_CHUNK_CELLS // columns))
    sample_limit = _sample_limit(columns)
    sample: pd.DataFrame | None = None
    row_count = 0
    missing_by_column: dict[str, int] = {}
    numeric_parseable: dict[str, int] = {}
    numeric_populated: dict[str, int] = {}
    numeric_counts: dict[str, int] = {}
    numeric_sums: dict[str, float] = {}
    preparation_summary = {
        "trimmed_headers": [],
        "trimmed_text_values": {},
        "normalized_missing_values": {},
        "numeric_parseable_values": {},
        "numeric_populated_values": {},
        "numeric_unparseable_examples": {},
        "numeric_aggregates": {},
        "numeric_columns": [],
        "partially_numeric_columns": [],
        "preserved_identifier_columns": [],
    }
    last_progress = 0
    expected_rows = _expected_stream_rows(path, normalized_type)
    batches = _iter_prepared_batches(
        path, normalized_type, max_batch_rows=batch_rows
    )
    try:
        for index, prepared_batch in enumerate(batches):
            prepared = prepared_batch.dataframe
            batch_summary = prepared_batch.preparation_summary
            if not missing_by_column:
                missing_by_column = {str(column): 0 for column in prepared.columns}
                preparation_summary["trimmed_headers"] = batch_summary["trimmed_headers"]
            if list(map(str, prepared.columns)) != list(missing_by_column):
                raise ValueError("The file has inconsistent column names between data batches.")

            row_count += len(prepared)
            if row_count > MAX_DATASET_ROWS:
                raise ValueError(
                    f"Files may contain at most {MAX_DATASET_ROWS:,} data rows."
                )
            for column in prepared.columns:
                column_name = str(column)
                missing_by_column[column_name] += int(prepared[column].isna().sum())
                numeric_parseable[column_name] = (
                    numeric_parseable.get(column_name, 0)
                    + batch_summary["numeric_parseable_values"].get(column_name, 0)
                )
                numeric_populated[column_name] = (
                    numeric_populated.get(column_name, 0)
                    + batch_summary["numeric_populated_values"].get(column_name, 0)
                )
                numeric_values = _numeric_values(prepared[column])
                numeric_counts[column_name] = (
                    numeric_counts.get(column_name, 0) + len(numeric_values)
                )
                numeric_sums[column_name] = math.fsum(
                    (
                        numeric_sums.get(column_name, 0.0),
                        *(float(value) for value in numeric_values),
                    )
                )
                preparation_summary["trimmed_text_values"][column_name] = (
                    preparation_summary["trimmed_text_values"].get(column_name, 0)
                    + batch_summary["trimmed_text_values"].get(column_name, 0)
                )
                preparation_summary["normalized_missing_values"][column_name] = (
                    preparation_summary["normalized_missing_values"].get(column_name, 0)
                    + batch_summary["normalized_missing_values"].get(column_name, 0)
                )
                preparation_summary["numeric_parseable_values"][column_name] = numeric_parseable[column_name]
                preparation_summary["numeric_populated_values"][column_name] = numeric_populated[column_name]
                for value in batch_summary.get(
                    "numeric_unparseable_examples", {}
                ).get(column_name, []):
                    examples = preparation_summary["numeric_unparseable_examples"].setdefault(
                        column_name, []
                    )
                    if value not in examples and len(examples) < 5:
                        examples.append(value)
                if (
                    column_name in batch_summary["preserved_identifier_columns"]
                    and column_name not in preparation_summary["preserved_identifier_columns"]
                ):
                    preparation_summary["preserved_identifier_columns"].append(
                        column_name
                    )
            sample = _sample_batch(sample, prepared, row_count, sample_limit, index)

            if expected_rows:
                progress = min(65, 5 + int(60 * min(1, row_count / expected_rows)))
            else:
                progress = min(65, 5 + index * 2)
            if report_progress and progress - last_progress >= 3:
                report_progress(progress)
                last_progress = progress
    finally:
        close = getattr(batches, "close", None)
        if close:
            close()

    if row_count == 0 or sample is None:
        raise ValueError("Add at least one data row after the column headings.")
    type_overrides = {}
    preserved_identifiers = set(
        preparation_summary["preserved_identifier_columns"]
    )
    for column in sample.columns:
        name = str(column)
        populated = row_count - missing_by_column[name]
        if (
            numeric_counts.get(name, 0) > 0
            and name not in preserved_identifiers
            and not _looks_like_identifier(name, sample[column].dropna())
        ):
            preparation_summary["numeric_aggregates"][name] = {
                "count": numeric_counts[name],
                "sum": numeric_sums[name],
            }
    for column in sample.columns:
        name = str(column)
        populated = numeric_populated.get(name, 0)
        parseable = numeric_parseable.get(name, 0)
        if (
            not populated
            or name in preserved_identifiers
            or _looks_like_identifier(name, sample[column].dropna())
        ):
            continue
        if parseable == populated:
            sample[name] = sample[name].map(parse_numeric_value).astype("Float64")
            preparation_summary["numeric_columns"].append(name)
        elif parseable:
            type_overrides[name] = "categorical"
            preparation_summary["partially_numeric_columns"].append(name)
    if report_progress:
        report_progress(65)
    return AnalysisInput(
        dataframe=sample,
        row_count=row_count,
        exact_missing_cells=sum(missing_by_column.values()),
        exact_missing_by_column=missing_by_column,
        sampled=row_count > len(sample),
        type_overrides=type_overrides,
        preparation_summary=preparation_summary,
    )


@overload
def load_and_prepare(
    source: Path | bytes,
    file_type: str,
    *,
    as_batches: Literal[True],
    max_batch_rows: int = 100_000,
) -> Iterator[PreparedBatch]: ...


@overload
def load_and_prepare(
    source: Path | bytes,
    file_type: str,
    *,
    as_batches: Literal[False] = False,
    max_batch_rows: int = 100_000,
    report_progress: Callable[[int], None] | None = None,
) -> AnalysisInput: ...


def load_and_prepare(
    source: Path | bytes,
    file_type: str,
    *,
    as_batches: bool = False,
    max_batch_rows: int = 100_000,
    report_progress: Callable[[int], None] | None = None,
) -> AnalysisInput | Iterator[PreparedBatch]:
    if as_batches:
        return _iter_prepared_batches(
            source, file_type, max_batch_rows=max_batch_rows
        )
    return _collect_analysis_input(
        source,
        file_type,
        report_progress=report_progress,
        max_batch_rows=max_batch_rows,
    )
