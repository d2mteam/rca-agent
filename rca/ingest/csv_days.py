"""The ingest step adapters share: one day of CSV files becomes Parquet in a store, with the store's store.json.

Every row gets `ts` in epoch seconds. Some files give milliseconds (Bank trace timestamps are milliseconds on
2021-03-05 and 2021-03-09 but seconds on 2021-03-24 and 2021-03-25), so the unit is read from the magnitude.
"""

from dataclasses import dataclass
from pathlib import Path

import duckdb

from rca.core.store import write_manifest


@dataclass(frozen=True)
class Source:
    csv_paths: tuple[str, ...]  # files of one day read into the table; several share one schema
    columns: dict[str, str]
    select: str = "* EXCLUDE (timestamp)"  # columns kept after ts
    timestamp: str = "timestamp"
    filename: bool = False  # expose the CSV path of each row as `filename` to `select`
    derive: str | None = None  # query over the selected rows, named `raw`, giving the stored table


@dataclass(frozen=True)
class Layout:
    """How a source's CSV days become a store."""
    sources: dict[str, Source]  # view name -> the CSV files that fill it
    views: dict[str, str]  # view name -> columns the view adds to the stored rows (store.json)
    utc_offset_minutes: int  # the clock of the source's day folders and of its people


# Epoch seconds are ~1.6e9 and epoch milliseconds ~1.6e12 for these dates.
TS_SECONDS = "CASE WHEN {0} >= 100000000000 THEN {0} / 1000.0 ELSE {0} END"


def _sql_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _sql_columns(columns: dict[str, str]) -> str:
    return "{" + ", ".join(f"{_sql_str(k)}: {_sql_str(v)}" for k, v in columns.items()) + "}"


def prepare_day(telemetry_dir: Path, store_dir: Path, day: str, system: str, layout: Layout,
                memory_limit: str = "3GB") -> dict[str, int]:
    """Convert telemetry/<day>/*.csv into <store>/<day>/<view>.parquet, sorted by ts, and write store.json.

    Returns the row count written per view. An existing Parquet file is kept, so an interrupted run resumes where
    it stopped.
    """
    write_manifest(store_dir, system, layout.utc_offset_minutes, layout.views)
    out_dir = store_dir / day
    out_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(f"SET memory_limit = {_sql_str(memory_limit)}")
    con.execute(f"SET temp_directory = {_sql_str(str(store_dir / '.tmp'))}")
    counts = {}
    for name, source in layout.sources.items():
        target = out_dir / f"{name}.parquet"
        if not target.exists():
            partial = target.with_suffix(".parquet.part")
            files = "[" + ", ".join(_sql_str(str(telemetry_dir / day / p)) for p in source.csv_paths) + "]"
            rows = f"""
                SELECT CAST({TS_SECONDS.format(source.timestamp)} AS DOUBLE) AS ts, {source.select}
                FROM read_csv({files}, header = true, columns = {_sql_columns(source.columns)},
                              delim = ',', quote = '"', escape = '"'{", filename = true" if source.filename else ""})
            """
            if source.derive:
                con.execute(f"CREATE OR REPLACE TEMP TABLE raw AS {rows}")
                rows = source.derive
            con.execute(f"COPY ({rows} ORDER BY ts) TO {_sql_str(str(partial))} (FORMAT parquet, COMPRESSION zstd)")
            con.execute("DROP TABLE IF EXISTS raw")
            partial.rename(target)
        counts[name] = con.execute(f"SELECT count(*) FROM read_parquet({_sql_str(str(target))})").fetchone()[0]
    con.close()
    return counts
