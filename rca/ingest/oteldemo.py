"""Ingest adapter for a self-run OpenTelemetry Demo: the collector's OTLP-JSON files become CSV days, then a store.

    python -m rca.ingest.oteldemo <otlp dir> <out dir>
    python -m rca --system OtelDemo prepare        # the CSV days under data/openrca/OtelDemo/telemetry -> the store

Writes <out>/telemetry/<YYYY_MM_DD>/{metric,trace,log}/*.csv (UTC+8 days):
- trace/trace_span.csv: one span per row; duration in ms; kind is the OTLP span kind (3 client, 4 producer);
  call_target names the database or cache a client span calls when that callee records no span;
- metric/metric_container.csv: timestamp, cmdb_id, kpi_name, value. Gauges and non-monotonic sums as is;
  monotonic cumulative sums become per-second rates between consecutive points; histograms give a mean;
- metric/metric_app.csv: requests at the entry per minute, from frontend-proxy's server spans (requests,
  success %, mean duration ms);
- log/log_service.csv: one log record per row.
The demo injects its faults through its feature-flag service, so that plane is left out of the telemetry: its own
spans, metrics and logs, the spans and log lines addressed to it, and OpenFeature's feature_flag.* metrics, which
name each flag and the variant it is on. An agent then has the symptoms to go by, not the switch that caused them.
Which faults were injected is not telemetry: rca.openrca.oteldemo turns the injector's labels into cases.
"""

import csv
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rca.ingest.csv_days import Layout, Source

CST = timezone(timedelta(hours=8))
SKIP_CONTAINERS = {"portainer"}
# Metrics of receivers that carry no service.name, by name prefix.
PREFIX_OWNER = {"redis.": "valkey-cart", "postgresql.": "astronomy-db", "nginx.": "image-provider",
                "httpcheck.": "frontend-proxy", "system.": "host", "scrape_": "ad", "up": "ad"}
DB_TARGET = {"redis": "valkey-cart", "postgresql": "astronomy-db"}
# The fault-injection plane: the flag service, its UI, the proxy route to it ("flagservice") and OpenFeature's names.
INJECTION_PLANE = {"flagd", "flagd-ui"}
PLANE_NAMES = re.compile(r"(?i)\b(flagd|flagd-ui|flagservice)\b|feature_flag|openfeature")
dropped = defaultdict(int)  # what was left out, by kind, reported at the end


def addressed_to_plane(name: str, span_attrs: dict) -> bool:
    """A span calling or serving the plane: named after it, or with a URL, route or peer that names it. Attributes
    OpenFeature adds about an evaluation (feature_flag.*) do not make a span part of the plane."""
    return bool(PLANE_NAMES.search(name)) or any(
        isinstance(v, str) and PLANE_NAMES.search(v) for k, v in span_attrs.items() if not k.startswith("feature_flag"))


def value(v: dict):
    return next(iter(v.values())) if v else None


def attrs(items) -> dict:
    return {a["key"]: value(a["value"]) for a in items or []}


def day_of(ts: float) -> str:
    return datetime.fromtimestamp(ts, CST).strftime("%Y_%m_%d")


class Writers:
    def __init__(self, out: Path):
        self.out, self.files = out, {}

    def row(self, ts: float, kind: str, header: list[str], row: list):
        key = (day_of(ts), kind)
        if key not in self.files:
            path = self.out / "telemetry" / key[0] / kind
            path.parent.mkdir(parents=True, exist_ok=True)
            f = open(path, "w", newline="")
            w = csv.writer(f)
            w.writerow(header)
            self.files[key] = (f, w)
        self.files[key][1].writerow(row)

    def close(self):
        for f, _ in self.files.values():
            f.close()


def otlp_lines(directory: Path, signal: str):
    # Rotated backups (traces-<time>.jsonl) sort before the live file.
    files = sorted(directory.glob(f"{signal}-*.jsonl")) + [directory / f"{signal}.jsonl"]
    for path in files:
        if path.exists():
            with open(path) as f:
                for line in f:
                    if not line.strip():
                        continue
                    try:
                        doc = json.loads(line)
                    except json.JSONDecodeError:
                        if line.endswith("\n"):
                            raise
                        break  # the collector is still writing this last line
                    yield doc


def convert_traces(src: Path, w: Writers):
    app = defaultdict(lambda: [0, 0, 0.0])  # minute -> requests, successes, total ms
    header = ["timestamp", "cmdb_id", "span_id", "trace_id", "parent_id", "duration", "kind", "status", "name", "call_target"]
    for doc in otlp_lines(src, "traces"):
        for rs in doc.get("resourceSpans", []):
            service = attrs(rs["resource"].get("attributes")).get("service.name")
            for ss in rs.get("scopeSpans", []):
                for s in ss.get("spans", []):
                    start, end = int(s["startTimeUnixNano"]), int(s["endTimeUnixNano"])
                    ms, ts = (end - start) / 1e6, start / 1e9
                    kind, status = int(s.get("kind", 0)), str(s.get("status", {}).get("code", 0))
                    a = attrs(s.get("attributes"))
                    if service in INJECTION_PLANE or addressed_to_plane(s.get("name", ""), a):
                        dropped["spans"] += 1
                        continue
                    target = DB_TARGET.get(a.get("db.system.name") or a.get("db.system")) if kind == 3 else None
                    w.row(ts, "trace/trace_span.csv", header,
                          [start // 1_000_000, service, s["spanId"], s["traceId"], s.get("parentSpanId") or "",
                           f"{ms:.3f}", kind, status, s.get("name", ""), target or ""])
                    if service == "frontend-proxy" and kind == 2:
                        code = a.get("http.response.status_code") or a.get("http.status_code") or 0
                        ok = status != "2" and int(code or 0) < 500
                        m = app[int(ts // 60 * 60)]
                        m[0] += 1; m[1] += ok; m[2] += ms
    for minute, (n, ok, total) in sorted(app.items()):
        w.row(minute, "metric/metric_app.csv", ["timestamp", "tc", "sr", "mrt", "cnt"],
              [minute, "frontend-proxy", f"{100 * ok / n:.2f}", f"{total / n:.3f}", n])


def series_name(name: str, point_attrs: dict) -> str:
    keep = {k: v for k, v in point_attrs.items() if k not in ("http.url",)}
    return name + ("{" + ",".join(f"{k}={keep[k]}" for k in sorted(keep)) + "}" if keep else "")


def convert_metrics(src: Path, w: Writers):
    header = ["timestamp", "cmdb_id", "kpi_name", "value"]
    last = {}  # (owner, series) -> (ts, cumulative value)
    for doc in otlp_lines(src, "metrics"):
        for rm in doc.get("resourceMetrics", []):
            ra = attrs(rm["resource"].get("attributes"))
            if ra.get("container.name") in SKIP_CONTAINERS:
                continue
            for sm in rm.get("scopeMetrics", []):
                for m in sm.get("metrics", []):
                    name = m["name"]
                    owner = ra.get("service.name") or ra.get("container.name") or next(
                        (o for p, o in PREFIX_OWNER.items() if name.startswith(p)), "host")
                    if owner in INJECTION_PLANE:
                        dropped["metric points"] += sum(len(m[k].get("dataPoints", [])) for k in m if isinstance(m[k], dict))
                        continue
                    kind = next(k for k in ("gauge", "sum", "histogram", "exponentialHistogram", "summary") if k in m)
                    body = m[kind]
                    cumulative = body.get("aggregationTemporality") == 2
                    for dp in body.get("dataPoints", []):
                        ts = int(dp["timeUnixNano"]) / 1e9
                        key = series_name(name, attrs(dp.get("attributes")))
                        if PLANE_NAMES.search(key):
                            dropped["metric points"] += 1
                            continue
                        if kind in ("histogram", "exponentialHistogram", "summary"):
                            count, total = float(dp.get("count", 0)), float(dp.get("sum", 0) or 0)
                            if cumulative:
                                prev = last.get((owner, key))
                                last[(owner, key)] = (ts, count, total)
                                if prev is None or count < prev[1]:
                                    continue
                                count, total = count - prev[1], total - prev[2]
                            if count > 0:
                                w.row(ts, "metric/metric_container.csv", header, [int(ts), owner, key + ".mean", total / count])
                            w.row(ts, "metric/metric_container.csv", header, [int(ts), owner, key + ".count", count])
                            continue
                        v = float(dp.get("asDouble", dp.get("asInt", 0)))
                        if kind == "sum" and cumulative and body.get("isMonotonic"):
                            prev = last.get((owner, key))
                            last[(owner, key)] = (ts, v)
                            if prev is None or ts <= prev[0] or v < prev[1]:
                                continue
                            v, key = (v - prev[1]) / (ts - prev[0]), key + ".rate"
                        w.row(ts, "metric/metric_container.csv", header, [int(ts), owner, key, v])


def convert_logs(src: Path, w: Writers):
    header = ["log_id", "timestamp", "cmdb_id", "log_name", "value"]
    n = 0
    for doc in otlp_lines(src, "logs"):
        for rl in doc.get("resourceLogs", []):
            service = attrs(rl["resource"].get("attributes")).get("service.name")
            for sl in rl.get("scopeLogs", []):
                for r in sl.get("logRecords", []):
                    ts = int(r.get("timeUnixNano") or r.get("observedTimeUnixNano")) / 1e9
                    body = r.get("body", {})
                    text = value(body) if not isinstance(value(body), (dict, list)) else json.dumps(value(body))
                    if service in INJECTION_PLANE or PLANE_NAMES.search(str(text)):
                        dropped["log lines"] += 1
                        continue
                    n += 1
                    w.row(ts, "log/log_service.csv", header,
                          [f"l{n}", int(ts), service, r.get("severityText") or "log", str(text)[:1000]])


# OpenTelemetry Demo, as converted from the collector's OTLP files: span durations already in ms, `kind` is
# the OTLP span kind, call_target the database or cache a client span reaches without a span of its own.
SOURCES = {
    "trace": Source(
        ("trace/trace_span.csv",),
        {"timestamp": "BIGINT", "cmdb_id": "VARCHAR", "span_id": "VARCHAR", "trace_id": "VARCHAR",
         "parent_id": "VARCHAR", "duration": "DOUBLE", "kind": "INTEGER", "status": "VARCHAR", "name": "VARCHAR",
         "call_target": "VARCHAR"},
        select="cmdb_id, span_id, trace_id, parent_id, duration, kind, status, name, nullif(call_target, '') AS call_target",
    ),
    "log": Source(
        ("log/log_service.csv",),
        {"log_id": "VARCHAR", "timestamp": "BIGINT", "cmdb_id": "VARCHAR", "log_name": "VARCHAR", "value": "VARCHAR"},
    ),
    "metric_container": Source(
        ("metric/metric_container.csv",),
        {"timestamp": "BIGINT", "cmdb_id": "VARCHAR", "kpi_name": "VARCHAR", "value": "DOUBLE"},
    ),
    "metric_app": Source(
        ("metric/metric_app.csv",),
        {"timestamp": "BIGINT", "tc": "VARCHAR", "sr": "DOUBLE", "mrt": "DOUBLE", "cnt": "BIGINT"},
    ),
}

# Client and producer spans call another component; OTLP status code 2 is STATUS_CODE_ERROR.
LAYOUT = Layout(SOURCES, {"trace": "*, kind IN (3, 4) AS is_call, status = '2' AS error"}, 480)


def main():
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    w = Writers(out)
    try:
        convert_traces(src, w)
        convert_metrics(src, w)
        convert_logs(src, w)
    finally:
        w.close()
    print("left out, as the fault-injection plane: " + ", ".join(f"{n:,} {k}" for k, n in dropped.items()), file=sys.stderr)


if __name__ == "__main__":
    main()
