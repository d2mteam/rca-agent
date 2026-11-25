"""RED per component: rate, errors and duration minute by minute, from the telemetry each component leaves.

The RED method (Tom Wilkie, 2015) checks every service for its request Rate, Errors and Duration. Traces cover only
part of a system. A web server, a database or a cache often leaves logs and metrics but no spans, so views built on the
traces alone never look at it; Bi et al. (2026) show call-chain agents missing a service that stopped receiving calls
this way. Here each component gets the series its own telemetry allows:

  lines/min <log>      log lines per minute, for each log of the component
  5xx lines/min <log>  lines of that log carrying an HTTP 5xx status, for logs whose lines carry a status (access logs)
  spans/min            spans per minute (traced components)
  error spans/min      spans that ended in error, when the store records it (trace column `error`)
  span ms              mean span duration per minute
Each business entry point in metric_app adds requests/min, error % (100 - success %) and mean response.

The HTTP status is the one meaning read out of log text, and it is HTTP's own: 5xx is a server error in any system.
A duration written in log lines has no standard place, so it is left to `logs --value`, which extracts the number
the agent points at. A minute in which the store holds no log line at all (or no span at all) is a gap in the data,
not a zero, and is left out; any other minute without lines or spans counts 0.

Deviations use onset's test (severity levels against the 15 samples before, 2+ consecutive samples at warning or
above) in both directions, since traffic that drops is as much a change as traffic that rises. A count that falls to
zero is a drop too, a component going silent, when that many zero minutes in a row would have a chance under 1 in
1000 at the baseline's median rate (Poisson: median x minutes > ln 1000); the levels cannot see it when counts are
small, since a drop from about 5 a minute to 0 is less than 2 standard deviations of such a baseline.
"""

import math
from collections import defaultdict
from dataclasses import dataclass

import duckdb

from rca.core import onset
from rca.core.store import Window, has_view

# An HTTP status after the protocol, as access logs write it (Apache, Tomcat, Nginx, Envoy): `HTTP/1.1" 503 ...`.
HTTP_STATUS = r'HTTP/[0-9.]+"? +[1-5][0-9][0-9] '
HTTP_5XX = r'HTTP/[0-9.]+"? +5[0-9][0-9] '

SILENCE = math.log(1000)  # zero minutes in a row at rate r have chance exp(-r * minutes)
# Counts that go silent when a component stops working; errors falling to zero are not a symptom.
TRAFFIC = ("lines/min", "spans/min", "requests/min")


@dataclass(frozen=True)
class Series:
    component: str
    signal: str
    points: tuple[tuple[int, float], ...]  # (minute, value), the hour before the range included

    @property
    def name(self) -> str:
        return f"{self.component} {self.signal}"


def _minute(column: str = "ts") -> str:
    return f"CAST(floor({column} / 60) * 60 AS BIGINT)"


def _columns(con: duckdb.DuckDBPyConnection, view: str) -> set[str]:
    return {row[0] for row in con.execute(f"DESCRIBE {view}").fetchall()}


def _filled(rows, minutes: list[int]) -> dict[tuple[str, str], list[tuple[int, float]]]:
    """Counts per (component, signal), with 0 for the minutes of `minutes` they have no row in."""
    found: dict[tuple[str, str], dict[int, float]] = defaultdict(dict)
    for component, signal, minute, value in rows:
        found[(component, signal)][minute] = value
    return {key: [(m, by_minute.get(m, 0.0)) for m in minutes] for key, by_minute in found.items()}


def series(con: duckdb.DuckDBPyConnection, start: int, end: int, component: str | None = None) -> list[Series]:
    """Every RED series over [start, end), or only those of `component`; sorted by component and signal."""
    only, args = ("AND cmdb_id = ?", [component]) if component else ("AND cmdb_id IS NOT NULL", [])
    out: dict[tuple[str, str], list] = {}
    if has_view(con, "log"):
        minutes = [r[0] for r in con.execute(
            f"SELECT DISTINCT {_minute()} FROM log WHERE ts >= ? AND ts < ? ORDER BY 1", [start, end]).fetchall()]
        rows = con.execute(
            f"""SELECT cmdb_id, log_name, {_minute()}, count(*), count(*) FILTER (WHERE regexp_matches(value, ?)),
                       bool_or(regexp_matches(value, ?))
                FROM log WHERE ts >= ? AND ts < ? {only} GROUP BY ALL""",
            [HTTP_5XX, HTTP_STATUS, start, end, *args]).fetchall()
        with_status = {(c, n) for c, n, _, _, _, has in rows if has}
        out |= _filled([(c, f"lines/min {n}", m, k) for c, n, m, k, _, _ in rows], minutes)
        out |= _filled([(c, f"5xx lines/min {n}", m, e) for c, n, m, _, e, _ in rows if (c, n) in with_status], minutes)
    if has_view(con, "trace"):
        minutes = [r[0] for r in con.execute(
            f"SELECT DISTINCT {_minute()} FROM trace WHERE ts >= ? AND ts < ? ORDER BY 1", [start, end]).fetchall()]
        error = "count(*) FILTER (WHERE error)" if "error" in _columns(con, "trace") else "NULL"
        rows = con.execute(
            f"""SELECT cmdb_id, {_minute()}, count(*), {error}, avg(duration)
                FROM trace WHERE ts >= ? AND ts < ? {only} GROUP BY ALL""", [start, end, *args]).fetchall()
        out |= _filled([(c, "spans/min", m, k) for c, m, k, _, _ in rows], minutes)
        if error != "NULL":
            out |= _filled([(c, "error spans/min", m, e) for c, m, _, e, _ in rows], minutes)
        durations: dict[tuple[str, str], list] = defaultdict(list)
        for c, m, _, _, d in rows:
            durations[(c, "span ms")].append((m, d))
        out |= durations
    if component is None and has_view(con, "metric_app"):
        for tc, m, cnt, err, mrt in con.execute(
            f"""SELECT tc, {_minute()}, sum(cnt), avg(100 - sr), avg(mrt) FROM metric_app
                WHERE ts >= ? AND ts < ? GROUP BY ALL""", [start, end]).fetchall():
            for signal, value in (("requests/min", cnt), ("error %", err), ("mean response", mrt)):
                out.setdefault((f"service {tc}", signal), []).append((m, value))
    return [Series(c, s, tuple(sorted(p))) for (c, s), p in sorted(out.items()) if p]


@dataclass(frozen=True)
class Change:
    series: Series
    runs: tuple[onset.Deviation, ...]  # its rises and drops inside the range, by onset
    normal: float | None  # median over the hour before the range
    mean: float | None  # mean over the range


def changes(con: duckdb.DuckDBPyConnection, window: Window, component: str | None = None) -> list[Change]:
    """Every RED series with its rises and drops in the range: deviating ones first by first onset, then the others."""
    out = []
    for s in series(con, window.start - 3600, window.end, component):
        before = sorted(v for t, v in s.points if t < window.start and v is not None)
        inside = [v for t, v in s.points if t >= window.start and v is not None]
        normal = before[len(before) // 2] if before else None
        mean = sum(inside) / len(inside) if inside else None
        found = onset.runs_both_ways(s.name, list(s.points), window.start, window.end)
        if s.signal.startswith(TRAFFIC):
            found = sorted(found + _silences(s, window, found), key=lambda d: d.onset)
        out.append(Change(s, tuple(found), normal, mean))
    return sorted(out, key=lambda c: (not c.runs, c.runs[0].onset if c.runs else 0, c.series.name))


def _silences(s: Series, window: Window, found: list[onset.Deviation]) -> list[onset.Deviation]:
    """Runs of 2+ zero minutes inside the range that the baseline's rate makes unlikely, not already a drop."""
    covered = [(d.onset, d.last) for d in found if d.direction < 0]
    points = [(t, v) for t, v in s.points if v is not None]
    out, i = [], 0
    while i < len(points):
        t, v = points[i]
        j = i
        while j < len(points) and points[j][1] == 0 and points[j][0] < window.end:
            j += 1
        base = sorted(v for _, v in points[max(0, i - onset.BASELINE):i])
        rate = base[len(base) // 2] if len(base) >= onset.MIN_BASELINE else 0
        if (t >= window.start and j - i >= 2 and rate * (j - i) > SILENCE
                and not any(a <= t <= b for a, b in covered)):
            out.append(onset.Deviation(s.name, t, j - i, 3, float(base[len(base) // 2]), 0.0, False,
                                       points[j - 1][0], -1))
        i = max(j, i + 1)
    return out
