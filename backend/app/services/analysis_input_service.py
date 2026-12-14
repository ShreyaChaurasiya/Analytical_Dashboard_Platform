"""Bounded-memory readers used by background analysis jobs."""

import csv
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

import pandas as pd

from app.services.processing_service import (
    _looks_like_identifier,
    parse_numeric_value,
    prepare_dataframe_with_report,
)
from app.services.validation_service import MAX_DATASET_ROWS, load_dataset_dataframe

MAX_NON_STREAMING_ANALYSIS_SIZE = 8 * 1024 * 1024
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


def _check_workbook_archive(path: Path) -> None:
    if path.suffix.lower() not in {".xlsx", ".ods"} or not zipfile.is_zipfile(path):
        return
    with zipfile.ZipFile(path) as archive:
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


def _sample_limit(column_count: int) -> int:
    return max(1, min(MAX_SAMPLE_ROWS, MAX_SAMPLE_CELLS // max(1, column_count)))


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


def load_analysis_input(
    path: Path,
    file_type: str,
    *,
    report_progress: Callable[[int], None] | None = None,
) -> AnalysisInput:
    """Stream supported large-file formats and cap formats without batch readers.

    Large-file summaries use a bounded, evenly maintained sample. Row and missing
    counts remain exact; distributional statistics and outlier checks use the sample.
    """
    normalized_type = file_type.lower().lstrip(".")
    size = path.stat().st_size
    if size <= 0:
        raise ValueError("The selected file is empty.")
    if size > MAX_ANALYSIS_FILE_SIZE:
        raise ValueError("Analysis supports files up to 1 GiB.")

    streaming_types = {"csv", "tsv", "txt", "parquet", "orc"}
    if normalized_type not in streaming_types:
        if size > MAX_NON_STREAMING_ANALYSIS_SIZE:
            raise ValueError(
                f"{normalized_type.upper()} files larger than 8 MB cannot be analyzed safely yet. "
                "Use CSV, TSV, TXT, Parquet, or ORC for larger files, or upload a smaller file."
            )
        _check_workbook_archive(path)
        prepared, preparation_summary = prepare_dataframe_with_report(
            load_dataset_dataframe(path.read_bytes(), normalized_type)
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
            preparation_summary=preparation_summary,
        )

    # Bound both the parser batch and the retained sample by approximate cell count.
    if normalized_type in {"csv", "tsv", "txt"}:
        columns = len(
            pd.read_csv(
                path,
                sep=_text_delimiter(path, normalized_type),
                nrows=0,
                encoding="utf-8-sig",
            ).columns
        )
    elif normalized_type == "parquet":
        import pyarrow.parquet as parquet

        columns = parquet.ParquetFile(path).metadata.num_columns
    else:
        import pyarrow.orc as orc

        columns = len(orc.ORCFile(path).schema.names)
    if columns < 1 or columns > 500:
        raise ValueError("Files must contain between 1 and 500 columns.")

    batch_rows = max(1000, min(100_000, TARGET_CHUNK_CELLS // columns))
    sample_limit = _sample_limit(columns)
    sample: pd.DataFrame | None = None
    row_count = 0
    missing_by_column: dict[str, int] = {}
    numeric_parseable: dict[str, int] = {}
    numeric_populated: dict[str, int] = {}
    preparation_summary = {
        "trimmed_headers": [],
        "trimmed_text_values": {},
        "normalized_missing_values": {},
        "numeric_parseable_values": {},
        "numeric_populated_values": {},
        "numeric_columns": [],
        "partially_numeric_columns": [],
        "preserved_identifier_columns": [],
    }
    last_progress = 0
    if normalized_type in {"csv", "tsv", "txt"}:
        expected_rows = _estimate_delimited_rows(path)
    elif normalized_type == "parquet":
        import pyarrow.parquet as parquet

        expected_rows = parquet.ParquetFile(path).metadata.num_rows
    else:
        import pyarrow.orc as orc

        expected_rows = orc.ORCFile(path).metadata.nrows
    batches = _iter_batches(path, normalized_type, batch_rows)
    try:
        for index, batch in enumerate(batches):
            prepared, batch_summary = prepare_dataframe_with_report(
                batch, infer_numeric=False
            )
            if len(prepared.columns) != columns:
                raise ValueError("The file has inconsistent columns between data batches.")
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
