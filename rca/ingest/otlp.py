"""Ingest adapter for a self-run system whose telemetry an OpenTelemetry collector writes as OTLP-JSON files.

    python -m rca.ingest.otlp <system> <otlp dir> <out dir> [--containers containers.tsv]
    python -m rca --system <system> prepare        # the CSV days under data/openrca/<system>/telemetry -> the store

The collector writes traces.jsonl, metrics.jsonl and logs.jsonl (and their rotated backups). This module turns them
into <out>/telemetry/<YYYY_MM_DD>/{metric,trace,log}/*.csv (UTC+8 days):
- trace/trace_span.csv: one span per row; duration in ms; kind is the OTLP span kind (3 client, 4 producer);
  call_target names the component a client span calls: the database or cache it reaches (db.system), else the
  peer its attributes name (peer.service, server.address, net.peer.name), so a callee that records no span is known;
- metric/metric_container.csv: timestamp, cmdb_id, kpi_name, value. Gauges and non-monotonic sums as is;
  monotonic cumulative sums become per-second rates between consecutive points; histograms give a mean;
- metric/metric_app.csv: requests at the entry per minute, from the entry service's server spans (requests,
  success %, mean duration ms);
- log/log_service.csv: one log record per row.

What differs between systems is a Spec: which service is the entry, which components form a fault-injection
plane that must stay out of the telemetry, and how metrics without a service name are owned. Telemetry read from
docker (container stats, container log files) names containers, not services; `containers` maps a container's id
or name to its compose service.
"""

import csv
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from rca.ingest.csv_days import Layout, Source

CST = timezone(timedelta(hours=8))
NEVER = re.compile(r"(?!x)x")  # matches nothing
ANSI = re.compile(r"\x1b\[[0-9;]*m")  # terminal colour codes some services write into their logs


@dataclass(frozen=True)
class Spec:
    entry: str  # the service whose server spans are the system's entry (metric_app)
    plane: frozenset = frozenset()  # services of the fault-injection plane, left out
    plane_names: re.Pattern = NEVER  # names, URLs and lines that address the plane
    prefix_owner: dict = field(default_factory=dict)  # metric name prefix -> owner, for metrics with no service name
    db_target: dict = field(default_factory=dict)  # db.system of a client span -> the component it reaches
    skip_containers: frozenset = frozenset()  # containers that are not part of the system
    outside: frozenset = frozenset()  # services run beside the system (its collector, its load generator), left out
    # When the entry leaves no spans: a regex over its log lines with groups `status` (HTTP) and `ms`, one per request.
    entry_log: re.Pattern | None = None


class Run:
    """One conversion: the spec, the container map, and what was left out."""

    def __init__(self, spec: Spec, containers: dict | None = None):
        self.spec, self.containers = spec, containers or {}
        self.dropped = defaultdict(int)

    def service_of_container(self, ref: str | None) -> str | None:
        """A compose service from a container name, a full id or a path holding the id; None when unknown."""
        if not ref:
            return None
        if ref in self.containers:
            return self.containers[ref]
        m = re.search(r"[0-9a-f]{64}", ref)
        return next((s for c, s in self.containers.items() if m and len(c) >= 12 and m.group(0).startswith(c)), None)

    def addressed_to_plane(self, name: str, span_attrs: dict) -> bool:
        """A span calling or serving the plane: named after it, or with a URL, route or peer that names it.
        Attributes OpenFeature adds about an evaluation (feature_flag.*) do not make a span part of the plane."""
        p = self.spec.plane_names
        return bool(p.search(name)) or any(
            isinstance(v, str) and p.search(v) for k, v in span_attrs.items() if not k.startswith("feature_flag"))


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


def callee(a: dict, service: str, spec: "Spec") -> str | None:
    """The component a client span calls, as its own attributes name it (OpenTelemetry's peer.service,
    server.address or the older net.peer.name, without a port). Tracing tools draw such a callee as a node even when
    it leaves no span itself; the core tools read it only for a call with no child span on another component."""
    name = a.get("peer.service") or a.get("server.address") or a.get("net.peer.name")
    if not name:
        return None
    name = str(name).rsplit(":", 1)[0] if str(name).count(":") == 1 else str(name)
    return None if name == service or name in spec.outside or name in spec.plane else name


def convert_traces(src: Path, w: Writers, run: Run):
    spec = run.spec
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
                    if service in spec.outside:
                        continue
                    if service in spec.plane or run.addressed_to_plane(s.get("name", ""), a):
                        run.dropped["spans"] += 1
                        continue
                    target = (spec.db_target.get(a.get("db.system.name") or a.get("db.system")) or callee(a, service, spec)
                              if kind == 3 else None)
                    w.row(ts, "trace/trace_span.csv", header,
                          [start // 1_000_000, service, s["spanId"], s["traceId"], s.get("parentSpanId") or "",
                           f"{ms:.3f}", kind, status, s.get("name", ""), target or ""])
                    if service == spec.entry and kind == 2:
                        code = a.get("http.response.status_code") or a.get("http.status_code") or 0
                        ok = status != "2" and int(code or 0) < 500
                        m = app[int(ts // 60 * 60)]
                        m[0] += 1; m[1] += ok; m[2] += ms
    for minute, (n, ok, total) in sorted(app.items()):
        w.row(minute, "metric/metric_app.csv", ["timestamp", "tc", "sr", "mrt", "cnt"],
              [minute, spec.entry, f"{100 * ok / n:.2f}", f"{total / n:.3f}", n])


def series_name(name: str, point_attrs: dict) -> str:
    keep = {k: v for k, v in point_attrs.items() if k not in ("http.url",)}
    return name + ("{" + ",".join(f"{k}={keep[k]}" for k in sorted(keep)) + "}" if keep else "")


def convert_metrics(src: Path, w: Writers, run: Run):
    spec = run.spec
    header = ["timestamp", "cmdb_id", "kpi_name", "value"]
    last = {}  # (owner, series) -> (ts, cumulative value)
    for doc in otlp_lines(src, "metrics"):
        for rm in doc.get("resourceMetrics", []):
            ra = attrs(rm["resource"].get("attributes"))
            container = ra.get("container.name")
            if container in spec.skip_containers:
                continue
            # With a container map, docker's stats of containers outside it belong to other things on the machine.
            if container and run.containers and run.service_of_container(container) is None:
                run.dropped["metric points of containers outside the system"] += 1
                continue
            for sm in rm.get("scopeMetrics", []):
                for m in sm.get("metrics", []):
                    name = m["name"]
                    owner = ra.get("service.name") or run.service_of_container(container) or container or next(
                        (o for p, o in spec.prefix_owner.items() if name.startswith(p)), "host")
                    if owner in spec.outside:
                        continue
                    if owner in spec.plane:
                        run.dropped["metric points"] += sum(len(m[k].get("dataPoints", [])) for k in m if isinstance(m[k], dict))
                        continue
                    kind = next(k for k in ("gauge", "sum", "histogram", "exponentialHistogram", "summary") if k in m)
                    body = m[kind]
                    cumulative = body.get("aggregationTemporality") == 2
                    for dp in body.get("dataPoints", []):
                        ts = int(dp["timeUnixNano"]) / 1e9
                        key = series_name(name, attrs(dp.get("attributes")))
                        if spec.plane_names.search(key):
                            run.dropped["metric points"] += 1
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


def convert_logs(src: Path, w: Writers, run: Run):
    spec = run.spec
    header = ["log_id", "timestamp", "cmdb_id", "log_name", "value"]
    app = defaultdict(lambda: [0, 0, 0.0])  # minute -> requests, successes, total ms (entry_log only)
    n = 0
    for doc in otlp_lines(src, "logs"):
        for rl in doc.get("resourceLogs", []):
            ra = attrs(rl["resource"].get("attributes"))
            for sl in rl.get("scopeLogs", []):
                for r in sl.get("logRecords", []):
                    a = attrs(r.get("attributes"))
                    # A container's log file names the container by id; its records carry no service name.
                    service = ra.get("service.name") or run.service_of_container(a.get("log.file.path"))
                    if service is None and a.get("log.file.path"):
                        run.dropped["log lines of containers outside the system"] += 1
                        continue
                    if service in spec.outside:
                        continue
                    ts = int(r.get("timeUnixNano") or r.get("observedTimeUnixNano")) / 1e9
                    body = r.get("body", {})
                    text = value(body) if not isinstance(value(body), (dict, list)) else json.dumps(value(body))
                    if service in spec.plane or spec.plane_names.search(str(text)):
                        run.dropped["log lines"] += 1
                        continue
                    n += 1
                    name = r.get("severityText") or a.get("log.iostream") or "log"
                    if a.get("log.file.path"):  # a log file line ends in \n, and may carry terminal colours
                        text = ANSI.sub("", str(text)).rstrip("\n")
                    text = str(text)
                    w.row(ts, "log/log_service.csv", header, [f"l{n}", int(ts), service, name, text[:1000]])
                    if spec.entry_log and service == spec.entry and (m := spec.entry_log.search(text)):
                        minute = app[int(ts // 60 * 60)]
                        minute[0] += 1; minute[1] += int(m.group("status")) < 500; minute[2] += float(m.group("ms"))
    for minute, (k, ok, total) in sorted(app.items()):
        w.row(minute, "metric/metric_app.csv", ["timestamp", "tc", "sr", "mrt", "cnt"],
              [minute, spec.entry, f"{100 * ok / k:.2f}", f"{total / k:.3f}", k])


# As converted from the collector's OTLP files: span durations already in ms, `kind` is the OTLP span kind,
# call_target the database or cache a client span reaches without a span of its own.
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


def read_containers(path: Path | None) -> dict:
    """containers.tsv (id, name, service per line, as the env scripts write it) -> {id or name: service}."""
    out = {}
    if path and path.exists():
        for line in path.read_text().splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                out[parts[0]] = out[parts[1]] = parts[2]
    return out


def convert(spec: Spec, src: Path, out: Path, containers: dict | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    w, run = Writers(out), Run(spec, containers)
    try:
        convert_traces(src, w, run)
        convert_metrics(src, w, run)
        convert_logs(src, w, run)
    finally:
        w.close()
    return dict(run.dropped)


def main():
    from rca.ingest import SPECS

    args = sys.argv[1:]
    containers = None
    if "--containers" in args:
        i = args.index("--containers")
        containers = read_containers(Path(args[i + 1]))
        del args[i:i + 2]
    system, src, out = args[0], Path(args[1]), Path(args[2])
    if system not in SPECS:
        raise SystemExit(f"no spec for {system!r}; choose from {', '.join(SPECS)}")
    dropped = convert(SPECS[system], src, out, containers)
    if dropped:
        print("left out: " + ", ".join(f"{n:,} {k}" for k, n in dropped.items()), file=sys.stderr)


if __name__ == "__main__":
    main()
