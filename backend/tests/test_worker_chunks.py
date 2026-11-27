import pandas as pd
import pyarrow as pa
import pyarrow.feather as feather
import pyarrow.orc as orc
import pyarrow.parquet as parquet
import pyarrow.ipc as ipc
import pytest

from app.workers.tasks import _chunks


@pytest.mark.parametrize("file_type", ["csv", "parquet", "feather", "orc"])
def test_supported_readers_yield_all_rows_in_frames(tmp_path, file_type):
    frame = pd.DataFrame({"id": [1, 2, 3], "name": ["north", "south", "west"]})
    path = tmp_path / f"sample.{file_type}"

    if file_type == "csv":
        frame.to_csv(path, index=False)
    else:
        table = pa.Table.from_pandas(frame)
        if file_type == "parquet":
            parquet.write_table(table, path, row_group_size=2)
        elif file_type == "feather":
            with pa.OSFile(str(path), "wb") as sink:
                with ipc.new_file(sink, table.schema) as writer:
                    writer.write_table(table, max_chunksize=2)
        else:
            orc.write_table(table, path, stripe_size=64)

    chunks = list(_chunks(path, file_type))

    assert chunks
    assert all(isinstance(chunk, pd.DataFrame) for chunk in chunks)
    assert sum(len(chunk) for chunk in chunks) == 3
    assert list(chunks[0].columns) == ["id", "name"]
