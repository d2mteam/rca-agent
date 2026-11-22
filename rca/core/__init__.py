"""The core: investigation tools and the analyses behind them, over a telemetry store (rca.core.store).

It knows neither where the data came from (rca.ingest) nor how answers are scored (rca.openrca): a tool takes a
store and a time range, and prints what it finds.
"""
