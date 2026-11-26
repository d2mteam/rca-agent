"""Ingest adapters: each turns one source's data into a store the core reads (rca.core.store).

  csv_days  the shared step: CSV files laid out by day become a store's Parquet files and store.json
  openrca   OpenRCA's Bank, Telecom and Market telemetry
  otlp      a self-run system whose OpenTelemetry collector writes OTLP files: they become CSV days, then a store;
            one Spec per system (oteldemo, selfrun)

A new source (ITBench snapshots, a live system) gets its own adapter; nothing in rca.core changes.
"""

from rca.ingest import openrca, otlp, oteldemo, selfrun

# Self-run systems: their spec for rca.ingest.otlp.
SPECS = {"OtelDemo": oteldemo.SPEC, **selfrun.SPECS}
LAYOUTS = {**openrca.LAYOUTS, **{name: otlp.LAYOUT for name in SPECS}}
# Where each system's source data and store live, under data/openrca/ and data/parquet/.
DIRECTORIES = {**openrca.DIRECTORIES, **{name: name for name in SPECS}}


def layout(system: str):
    if system not in LAYOUTS:
        raise SystemExit(f"no ingest adapter for {system!r}; choose from {', '.join(LAYOUTS)}")
    return LAYOUTS[system]
