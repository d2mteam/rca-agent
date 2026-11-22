"""Ingest adapter for OpenRCA's telemetry: Bank, Telecom and Market (cloudbed-1 and cloudbed-2).

Each system's CSV files are read into the store's four views (rca.core.store):
- Bank: `is_call` marks a span whose id starts with 369-;
- Telecom: a CSF or JDBC span is a call; JDBC spans name their database in `call_target`, which leaves no span;
- Market: metric_container rows name `<node>.<pod>`, mesh rows `<pod>.<direction>.<peer>`, runtime rows
  `<app>.ts:<port>`; span durations are microseconds and are stored as milliseconds.
OpenRCA's day folders, queries and records use China Standard Time (UTC+8).
"""

from rca.ingest.csv_days import Layout, Source

# Explicit types: trace ids look numeric but overflow BIGINT, so they stay text.
# The dialect is explicit too: without escape = '"', a file whose sampled rows
# quote values but contain no "" fails at the first "" further down.
SOURCES = {
    "Bank": {
        "trace": Source(
            ("trace/trace_span.csv",),
            {
                "timestamp": "BIGINT",
                "cmdb_id": "VARCHAR",
                "parent_id": "VARCHAR",
                "span_id": "VARCHAR",
                "trace_id": "VARCHAR",
                "duration": "BIGINT",
            },
        ),
        "log": Source(
            ("log/log_service.csv",),
            {
                "log_id": "VARCHAR",
                "timestamp": "BIGINT",
                "cmdb_id": "VARCHAR",
                "log_name": "VARCHAR",
                "value": "VARCHAR",
            },
        ),
        "metric_container": Source(
            ("metric/metric_container.csv",),
            {"timestamp": "BIGINT", "cmdb_id": "VARCHAR", "kpi_name": "VARCHAR", "value": "DOUBLE"},
        ),
        "metric_app": Source(
            ("metric/metric_app.csv",),
            {"timestamp": "BIGINT", "rr": "DOUBLE", "sr": "DOUBLE", "cnt": "BIGINT", "mrt": "DOUBLE", "tc": "VARCHAR"},
        ),
    },
    "Telecom": {
        "trace": Source(
            ("trace/trace_span.csv",),
            {
                "callType": "VARCHAR",
                "startTime": "BIGINT",
                "elapsedTime": "DOUBLE",
                "success": "VARCHAR",
                "traceId": "VARCHAR",
                "id": "VARCHAR",
                "pid": "VARCHAR",
                "cmdb_id": "VARCHAR",
                "dsName": "VARCHAR",
                "serviceName": "VARCHAR",
            },
            select="cmdb_id, pid AS parent_id, id AS span_id, traceId AS trace_id, elapsedTime AS duration, "
            "callType AS call_type, CASE WHEN callType = 'JDBC' THEN dsName END AS call_target",
            timestamp="startTime",
        ),
        # Nodes (os_*), pods (docker_*), databases (db_*) and Redis share one long format.
        "metric_container": Source(
            tuple(f"metric/metric_{kind}.csv" for kind in ("node", "container", "service", "middleware")),
            {"itemid": "VARCHAR", "name": "VARCHAR", "bomc_id": "VARCHAR", "timestamp": "BIGINT", "value": "DOUBLE",
             "cmdb_id": "VARCHAR"},
            select="cmdb_id, name AS kpi_name, value",
        ),
        "metric_app": Source(
            ("metric/metric_app.csv",),
            {"serviceName": "VARCHAR", "startTime": "BIGINT", "avg_time": "DOUBLE", "num": "BIGINT",
             "succee_num": "BIGINT", "succee_rate": "DOUBLE"},
            select="100 * succee_rate AS sr, num AS cnt, avg_time AS mrt, serviceName AS tc",
            timestamp="startTime",
        ),
    },
}

# Market: metric_container rows name `<node>.<pod>`, mesh rows `<pod>.<direction>.<peer>`, runtime rows
# `<app>.ts:<port>`. Each lands on its pod, node or app; the node a pod ran on and the mesh peer stay in the
# KPI name. Span durations are microseconds and are stored as milliseconds.
_MARKET_METRIC_CMDB = """CASE WHEN filename LIKE '%metric_container.csv' THEN split_part(cmdb_id, '.', 2)
                              WHEN filename LIKE '%metric_node.csv' THEN cmdb_id
                              ELSE split_part(cmdb_id, '.', 1) END"""
_MARKET_METRIC_KPI = """CASE WHEN filename LIKE '%metric_container.csv' THEN kpi_name || ' (on ' || split_part(cmdb_id, '.', 1) || ')'
                             WHEN filename LIKE '%metric_mesh.csv' THEN kpi_name || ' (' || substr(cmdb_id, strpos(cmdb_id, '.') + 1) || ')'
                             ELSE kpi_name END"""
# A span is a call when one of its children runs on another pod; the trace has no field saying so.
_MARKET_CALLS = """
WITH calls AS (SELECT DISTINCT p.trace_id, p.span_id FROM raw p JOIN raw c
               ON c.trace_id = p.trace_id AND c.parent_id = p.span_id WHERE c.cmdb_id <> p.cmdb_id)
SELECT raw.*, calls.span_id IS NOT NULL AS is_call, CAST(NULL AS VARCHAR) AS call_target
FROM raw LEFT JOIN calls USING (trace_id, span_id)
"""
_MARKET = {
    "trace": Source(
        ("trace/trace_span.csv",),
        {"timestamp": "BIGINT", "cmdb_id": "VARCHAR", "span_id": "VARCHAR", "trace_id": "VARCHAR", "duration": "DOUBLE",
         "type": "VARCHAR", "status_code": "VARCHAR", "operation_name": "VARCHAR", "parent_span": "VARCHAR"},
        select="cmdb_id, parent_span AS parent_id, span_id, trace_id, duration / 1000.0 AS duration, type AS span_type, "
        "status_code, operation_name",
        derive=_MARKET_CALLS,
    ),
    "log": Source(
        ("log/log_service.csv", "log/log_proxy.csv"),
        {"log_id": "VARCHAR", "timestamp": "BIGINT", "cmdb_id": "VARCHAR", "log_name": "VARCHAR", "value": "VARCHAR"},
    ),
    "metric_container": Source(
        tuple(f"metric/metric_{kind}.csv" for kind in ("container", "mesh", "node", "runtime")),
        {"timestamp": "BIGINT", "cmdb_id": "VARCHAR", "kpi_name": "VARCHAR", "value": "DOUBLE"},
        select=f"{_MARKET_METRIC_CMDB} AS cmdb_id, {_MARKET_METRIC_KPI} AS kpi_name, value",
        filename=True,
    ),
    "metric_app": Source(
        ("metric/metric_service.csv",),
        {"service": "VARCHAR", "timestamp": "BIGINT", "rr": "DOUBLE", "sr": "DOUBLE", "mrt": "DOUBLE", "count": "BIGINT"},
        select="rr, sr, mrt, count AS cnt, service AS tc",
    ),
}
SOURCES["Market1"] = SOURCES["Market2"] = _MARKET

VIEWS = {
    "Bank": {"trace": "*, span_id LIKE '369-%' AS is_call, CAST(NULL AS VARCHAR) AS call_target"},
    "Telecom": {"trace": "*, call_type IN ('CSF', 'JDBC') AS is_call"},
    "Market1": {},
    "Market2": {},
}

LAYOUTS = {name: Layout(SOURCES[name], VIEWS[name], 480) for name in VIEWS}
# Under data/openrca/ (the extracted dataset) and data/parquet/ (the store).
DIRECTORIES = {"Bank": "Bank", "Telecom": "Telecom", "Market1": "Market/cloudbed-1", "Market2": "Market/cloudbed-2"}
