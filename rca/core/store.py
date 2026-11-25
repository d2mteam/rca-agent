"""The telemetry store the core reads: four views over Parquet files, opened with DuckDB.

This is the contract between the core and the data. An ingest adapter (rca.ingest) turns a source's data into a
store; the core opens a store and never knows which source it came from.

A store is a directory holding store.json and Parquet files <day>/<view>.parquet. Every view has `ts`, epoch seconds,
and `cmdb_id`, the component a row belongs to:
  trace             ts, cmdb_id, parent_id, span_id, trace_id, duration (ms), is_call, call_target, ...
                    `is_call` marks a span that calls another component; `call_target` names the component called
                    when the callee leaves no span of its own (a database); an optional boolean `error` marks a
                    span that ended in error, when the source records it
  log               ts, log_id, cmdb_id, log_name, value                          (a system may have no logs)
  metric_container  ts, cmdb_id, kpi_name, value                                  one row per sample of a KPI
  metric_app        ts, tc, sr, mrt, cnt                                          requests at the system's entry,
                    per minute and entry point (tc): success % (sr), mean response time (mrt), requests (cnt)

store.json says what the core needs to read the files:
  system              the system's name
  utc_offset_minutes  the clock the system's people read times in (times are shown and parsed in it)
  views               per view, the columns the view adds to the stored rows, e.g. how `is_call` is derived
"""

import json
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path

import duckdb

VIEWS = ("trace", "log", "metric_container", "metric_app")
MANIFEST = "store.json"


@dataclass(frozen=True)
class Window:
    """A time range, epoch seconds, start included and end excluded."""
    start: int
    end: int


@dataclass
class Store:
    name: str
    tz: timezone
    con: duckdb.DuckDBPyConnection

    @property
    def tz_label(self) -> str:
        """The clock as written in tool output, e.g. UTC+8."""
        minutes = int(self.tz.utcoffset(None) / timedelta(minutes=1))
        hours, rest = divmod(abs(minutes), 60)
        return f"UTC{'+' if minutes >= 0 else '-'}{hours}" + (f":{rest:02d}" if rest else "")


def _sql_str(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def write_manifest(store_dir: Path, system: str, utc_offset_minutes: int, views: dict[str, str]) -> None:
    store_dir.mkdir(parents=True, exist_ok=True)
    (store_dir / MANIFEST).write_text(json.dumps(
        {"system": system, "utc_offset_minutes": utc_offset_minutes, "views": views}, indent=2) + "\n")


def find(root: Path, system: str) -> Path:
    """The store directory of a system: the one under `root` whose store.json names it."""
    for manifest in sorted(root.glob(f"**/{MANIFEST}")):
        if json.loads(manifest.read_text())["system"] == system:
            return manifest.parent
    raise SystemExit(f"no store of {system!r} under {root}: prepare its data first")


def connect(store_dir: Path, memory_limit: str = "2GB") -> duckdb.DuckDBPyConnection:
    """DuckDB with one view per source spanning every day in the store."""
    return open_store(store_dir, memory_limit).con


def open_store(store_dir: Path, memory_limit: str = "2GB") -> Store:
    path = store_dir / MANIFEST
    if not path.exists():
        raise SystemExit(f"{store_dir} has no {MANIFEST}: prepare its data again")
    manifest = json.loads(path.read_text())
    con = duckdb.connect()
    con.execute(f"SET memory_limit = {_sql_str(memory_limit)}")
    for name in VIEWS:
        files = sorted(store_dir.glob(f"*/{name}.parquet"))
        if files:
            file_list = "[" + ", ".join(_sql_str(str(f)) for f in files) + "]"
            columns = manifest["views"].get(name, "*")
            con.execute(f"CREATE VIEW {name} AS SELECT {columns} FROM read_parquet({file_list})")
    return Store(manifest["system"], timezone(timedelta(minutes=manifest["utc_offset_minutes"])), con)


def has_view(con: duckdb.DuckDBPyConnection, name: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM duckdb_views() WHERE NOT internal AND view_name = ?", [name]).fetchone()[0])


def window_counts(con: duckdb.DuckDBPyConnection, start: int, end: int) -> dict[str, int]:
    """Rows per source with start <= ts < end."""
    return {
        name: con.execute(f"SELECT count(*) FROM {name} WHERE ts >= ? AND ts < ?", [start, end]).fetchone()[0]
        for name in VIEWS
        if has_view(con, name)
    }
