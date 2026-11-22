"""Ingest adapters: each turns one source's data into a store the core reads (rca.core.store).

  csv_days  the shared step: CSV files laid out by day become a store's Parquet files and store.json
  openrca   OpenRCA's Bank, Telecom and Market telemetry
  oteldemo  a self-run OpenTelemetry Demo: the collector's OTLP files become CSV days, then a store

A new source (ITBench snapshots, a live system) gets its own adapter; nothing in rca.core changes.
"""

from rca.ingest import openrca, oteldemo

LAYOUTS = {**openrca.LAYOUTS, "OtelDemo": oteldemo.LAYOUT}
# Where each system's source data and store live, under data/openrca/ and data/parquet/.
DIRECTORIES = {**openrca.DIRECTORIES, "OtelDemo": "OtelDemo"}


def layout(system: str):
    if system not in LAYOUTS:
        raise SystemExit(f"no ingest adapter for {system!r}; choose from {', '.join(LAYOUTS)}")
    return LAYOUTS[system]
