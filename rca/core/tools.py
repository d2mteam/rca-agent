"""Investigation tools: what an agent can look at in a system's telemetry, over a time range it picks.

None of them knows the answer, the answer space or how the answer is scored. They hold no knowledge of what a
signal means either: raw ones show the data, statistical ones rank what departed from normal. Reading meaning into
metric names and log lines is left to the agent. A tool takes the hour before the range as the normal level and
reads every day in the store and every component found in its data. Times are shown on the store's clock.

  overview   business KPIs per minute, trace coverage, RED changes per component   (raw)
  red        rate, errors, duration of every component minute by minute, from logs and traces   (raw)
  calls      caller -> callee pairs seen in the traces, vs normal          (raw)
  series     KPIs of one component minute by minute                        (raw)
  logs       log lines of one component, optionally grepped, per minute, or a number they carry   (raw)
  baro       metric series ranked by BARO (BOCPD + RobustScorer)   (statistical)
  exclusive  exclusive-time rises per component, from the traces   (statistical)
  traces     MicroRank ranking of traced components               (statistical)
  onset      when one component started to deviate, and when its callers did   (verification)
"""

from datetime import datetime

import duckdb

from rca.core import exclusive_time, microrank, onset, red
from rca.core.store import Store, Window, has_view


def _clock(store: Store):
    """Minute of a timestamp on the store's clock, e.g. 16:22."""
    return lambda ts: datetime.fromtimestamp(ts, store.tz).strftime("%H:%M")


def _day(store: Store, ts: float) -> str:
    return f"{datetime.fromtimestamp(ts, store.tz):%Y-%m-%d %H:%M}"


def _reference(con: duckdb.DuckDBPyConnection, window: Window) -> tuple[int, int, str]:
    rows = con.execute("SELECT count(*) FROM metric_app WHERE ts >= ? AND ts < ?", [window.start - 3600, window.start]).fetchone()[0]
    return window.start - 3600, window.start, "the hour before the start" + ("" if rows else " (no business KPIs there)")


def overview(store: Store, window: Window) -> None:
    con, hm = store.con, _clock(store)
    ref_start, ref_end, ref_name = _reference(con, window)
    scale = (window.end - window.start) / (ref_end - ref_start)
    print(f"Range: {_day(store, window.start)} to {_day(store, window.end)} ({store.tz_label})")
    print(f"Normal level: {ref_name}\n")

    print("Components with data in this range:")
    for view, label in (("metric_container", "metrics"), ("log", "logs"), ("trace", "traces")):
        if has_view(con, view):
            names = [r[0] for r in con.execute(
                f"SELECT DISTINCT cmdb_id FROM {view} WHERE ts >= ? AND ts < ? AND cmdb_id IS NOT NULL ORDER BY 1",
                [window.start, window.end]).fetchall()]
            print(f"  {label}: {', '.join(names) if names else 'none'}")
    print()

    ref = con.execute("SELECT avg(sr), avg(mrt), sum(cnt) * ? FROM metric_app WHERE ts >= ? AND ts < ?", [scale, ref_start, ref_end]).fetchone()
    if ref[0] is not None:
        minutes = (window.end - window.start) / 60
        print(f"Business KPIs, all services (normal: success {ref[0]:.1f}%, mean response {ref[1]:.4g}, {ref[2] / minutes:.0f} requests/min)")
    print("minute  success%  mean_response  requests")
    for ts, sr, mrt, cnt in con.execute(
        "SELECT ts, avg(sr), avg(mrt), sum(cnt) FROM metric_app WHERE ts >= ? AND ts < ? GROUP BY ts ORDER BY ts",
        [window.start, window.end],
    ).fetchall():
        print(f"{hm(ts)}   {sr:7.1f}  {mrt:13.4g}  {cnt:8d}")

    _coverage(store, window)
    _red_summary(store, window)


def _coverage(store: Store, window: Window) -> None:
    """Which components the traces do not cover, in the range or since the hour before."""
    con = store.con
    if not has_view(con, "trace"):
        print("\nNo traces in this system: every component is read from its metrics and logs.")
        return
    def names(view: str, start: int, end: int) -> set[str]:
        if not has_view(con, view):
            return set()
        return {r[0] for r in con.execute(f"SELECT DISTINCT cmdb_id FROM {view} WHERE ts >= ? AND ts < ? AND cmdb_id IS NOT NULL",
                                          [start, end]).fetchall()}
    traced = names("trace", window.start, window.end)
    seen = names("metric_container", window.start, window.end) | names("log", window.start, window.end)
    stopped = names("trace", window.start - 3600, window.start) - traced
    print("\nTrace coverage (tools built on traces - calls, exclusive, traces, onset's callers - cannot see the rest):")
    print(f"  metrics or logs but no spans in this range: {', '.join(sorted(seen - traced)) or 'none'}")
    print(f"  spans in the hour before but none in this range: {', '.join(sorted(stopped)) or 'none'}")


def _num(x: float | None) -> str:
    return "-" if x is None else f"{x:.0f}" if abs(x) >= 100 or float(x).is_integer() else f"{x:.3g}"


def _run(store: Store, d: onset.Deviation) -> str:
    hm = _clock(store)
    return f"{'↑' if d.direction > 0 else '↓'} {hm(d.onset)}-{hm(d.last)} {_num(d.baseline)} -> {_num(d.peak)}"


def _red_summary(store: Store, window: Window) -> None:
    found = [c for c in red.changes(store.con, window) if not c.series.component.startswith("service ")]
    if not found:
        return
    print("\nRED per component (rate, errors, duration per minute, from its logs and spans): rises and drops against")
    print("the 15 minutes before; normal = median of the hour before. `red` shows every minute.")
    print(f"  {'component':10} {'signal':34} {'normal':>8} {'range':>8}  changes")
    for c in (c for c in found if c.runs):
        print(f"  {c.series.component:10} {c.series.signal:34} {_num(c.normal):>8} {_num(c.mean):>8}  "
              + "; ".join(_run(store, d) for d in c.runs))
    quiet = [c.series.name for c in found if not c.runs]
    if quiet:
        print("  no change: " + ", ".join(quiet))


def red_table(store: Store, window: Window, component: str | None) -> None:
    hm = _clock(store)
    found = red.changes(store.con, window, component)
    if not found:
        print(f"No logs or spans{f' of {component}' if component else ''} in this range.")
        return
    print("RED minute by minute: log lines, 5xx lines (logs carrying an HTTP status), spans, error spans, mean span ms;")
    print("`service` rows are the business entry points. ↑/↓ marks the minutes of a rise or drop against the 15 minutes")
    print("before; normal = median of the hour before.")
    for c in sorted(found, key=lambda c: (c.series.component, c.series.signal)):
        marks = {}
        for d in c.runs:
            for t, _ in c.series.points:
                if d.onset <= t <= d.last:
                    marks[t] = "↑" if d.direction > 0 else "↓"
        cells = " ".join(f"{hm(t)}={_num(v)}{marks.get(t, '')}" for t, v in c.series.points if t >= window.start)
        print(f"\n{c.series.component} {c.series.signal} (normal {_num(c.normal)})\n  {cells}")


def calls(store: Store, window: Window) -> None:
    con, hm = store.con, _clock(store)
    ref_start, ref_end, ref_name = _reference(con, window)
    scale = (window.end - window.start) / (ref_end - ref_start)
    print(f"Normal level: {ref_name}. A call is a span whose child span is on another component, or a span")
    print("naming the component it calls when that one leaves no span (a database, a service without traces); its")
    print("duration is the caller's span. Counts are scaled to the window length.\n")
    print(f"{'caller':9} -> {'callee':9} {'calls':>8} {'normal':>8}  {'mean ms':>9} {'normal':>9}")
    for caller, callee, now, normal, d_now, d_normal in con.execute(
        """WITH s AS (SELECT trace_id, span_id, parent_id, cmdb_id, call_target, duration, ts >= ? AS win FROM trace
                      WHERE (ts >= ? AND ts < ?) OR (ts >= ? AND ts < ?)),
                pairs AS (SELECT p.cmdb_id AS caller, c.cmdb_id AS callee, p.duration, p.win
                          FROM s p JOIN s c ON c.trace_id = p.trace_id AND c.parent_id = p.span_id AND c.span_id <> c.parent_id
                          WHERE c.cmdb_id <> p.cmdb_id
                          UNION ALL
                          SELECT x.cmdb_id, x.call_target, x.duration, x.win FROM s x
                          WHERE x.call_target IS NOT NULL AND NOT EXISTS (
                              SELECT 1 FROM s c WHERE c.trace_id = x.trace_id AND c.parent_id = x.span_id
                              AND c.span_id <> c.parent_id AND c.cmdb_id <> x.cmdb_id))
           SELECT caller, callee, count(*) FILTER (WHERE win), count(*) FILTER (WHERE NOT win) * ?,
                  avg(duration) FILTER (WHERE win), avg(duration) FILTER (WHERE NOT win)
           FROM pairs GROUP BY ALL ORDER BY 1, 2""",
        [window.start, window.start, window.end, ref_start, ref_end, scale],
    ).fetchall():
        print(f"{caller:9} -> {callee:9} {now:8d} {normal:8.0f}  {d_now or 0:9.1f} {d_normal or 0:9.1f}")


def baro_ranking(store: Store, window: Window, component: str | None, top: int) -> None:
    con, hm = store.con, _clock(store)
    from rca.core import baro  # optional dependency group "baro"

    split, detected, ranked = baro.rank_series_detail(con, window)
    if component:
        ranked = [r for r in ranked if r.column.startswith(component + "|")]
    print("BARO: BOCPD over all metric series finds the change point; each series is then scored")
    print("max((x - median) / IQR) after it, against the minutes before. onset = first minute scoring 3 or more.")
    if detected:
        print(f"Change point: {hm(split)}\n")
    else:  # the split below is the range start, not something BOCPD found
        print(f"Change point: none found inside the range; series are scored from the range start ({hm(split)}) "
              "against the hour before it.\n")
    print(f"{'score':>8}  onset  {'median':>12} {'peak':>12}  series")
    for r in ranked[:top]:
        print(f"{r.score:8.1f}  {hm(r.onset)}  {r.centre:12.2f} {r.peak:12.2f}  {r.column}")


def exclusive(store: Store, window: Window) -> None:
    con, hm = store.con, _clock(store)
    print("Exclusive time = a span's duration minus the durations of the spans it calls, per minute and component:")
    print("  processing  the component's own spans")
    print("  network in  calls reaching the component: the caller's call span minus the component's span")
    print("Scored (x - median) / IQR against the hour before; listed when 3 or more, strongest first.\n")
    found = exclusive_time.changes(con, window)
    for c in found:
        print(f"{c.component:9} {c.kind:10} {c.normal_ms:8.1f} -> {c.peak_ms:8.1f} ms  score {c.score:7.1f}  "
              f"{hm(c.start)}-{hm(c.end)}")
    if not found:
        print("no rise")


def series(store: Store, window: Window, component: str, kpi: str) -> None:
    con, hm = store.con, _clock(store)
    ref_start, ref_end, ref_name = _reference(con, window)
    names = [r[0] for r in con.execute(
        "SELECT DISTINCT kpi_name FROM metric_container WHERE cmdb_id = ? AND kpi_name ILIKE ? AND ts >= ? AND ts < ? ORDER BY 1",
        [component, f"%{kpi}%", window.start, window.end],
    ).fetchall()]
    if not names:
        print(f"No KPI of {component} matches {kpi!r}.")
        return
    if len(names) > 6:
        print(f"{len(names)} KPIs match; showing 6. Narrow the pattern. All matches:\n  " + "\n  ".join(names) + "\n")
    print(f"Normal level: {ref_name}")
    for name in names[:6]:
        mean, std = con.execute(
            "SELECT avg(value), stddev_pop(value) FROM metric_container WHERE cmdb_id = ? AND kpi_name = ? AND ts >= ? AND ts < ?",
            [component, name, ref_start, ref_end],
        ).fetchone()
        points = con.execute(
            "SELECT ts, value FROM metric_container WHERE cmdb_id = ? AND kpi_name = ? AND ts >= ? AND ts < ? ORDER BY ts",
            [component, name, window.start, window.end],
        ).fetchall()
        normal = f"normal mean {mean:.2f} std {std:.2f}" if mean is not None else "no normal data"
        print(f"\n{name} ({normal})")
        print("  " + "  ".join(f"{hm(ts)}={value:.2f}" for ts, value in points))


def traces(store: Store, window: Window) -> None:
    con, hm = store.con, _clock(store)
    print("MicroRank: a trace is abnormal when slower than the 99th percentile of same-shaped traces in the hour")
    print("before, or when a call that normally reaches its callee left no span there. Personalised PageRank over")
    print("the operation-trace graph, then Ochiai spectrum score. Higher = more suspicious.")
    ranks = microrank.rank_components(con, window)
    print("  " + (", ".join(f"{c} {s:.3g}" for c, s in ranks[:8]) if ranks else "no result (no normal hour, or every trace abnormal or every trace normal)"))


def onsets(store: Store, window: Window, component: str, pattern: str | None, top: int) -> None:
    con, hm = store.con, _clock(store)
    print(f"Deviations of {component}{f' (series containing {pattern!r})' if pattern else ''}: 2+ consecutive samples above")
    print("warning against the 15 samples before (percentile levels if the baseline sits on one value,")
    print("z levels otherwise), onset moved back over the moderate samples just before. Counters are")
    print("tested on their differences. Metrics are tested for rises; its RED traffic (log lines, spans) for rises")
    print("and drops (↓, peak = the lowest value). Sorted by onset.\n")
    found = onset.deviations(con, window, component, pattern)
    traffic = [d for d in found if d.series.endswith("(RED)")]
    metrics = [d for d in found if d not in traffic]

    def show(d: onset.Deviation) -> None:
        print(f"{hm(d.onset)}  {d.samples:7d}  {onset.LEVELS[d.level] + ('↓' if d.direction < 0 else ''):8}  "
              f"{d.baseline:12.4g} -> {d.peak:12.4g}  {d.series}{' (differences)' if d.differenced else ''}")

    print(f"{'onset':5}  {'samples':>7}  {'level':8}  {'baseline':>12} -> {'peak':>12}  series")
    for d in metrics[:top]:
        show(d)
    if not metrics:
        print("no deviation of its metrics or trace times")
    elif len(metrics) > top:
        print(f"... {len(metrics) - top} more; narrow with --pattern")
    print("\nIts traffic (RED: log lines, 5xx lines, spans, error spans per minute), rises and drops:")
    for d in traffic:
        show(d)
    if not traffic:
        print("no deviation")
    first = found[0].onset if found else None
    print(f"\nComponents calling {component} (from the traces), by hops, and when their span duration deviated:")
    rows = onset.caller_onsets(con, window, component)
    for caller, hops, d in rows:
        if d is None:
            print(f"  {caller:9} {hops} hop(s): no deviation")
            continue
        order = "" if first is None else ("  (before " + component + "'s first deviation)" if d.onset < first - 60 else "")
        print(f"  {caller:9} {hops} hop(s): from {hm(d.onset)}, {d.samples} samples, {d.baseline:.1f} -> {d.peak:.1f} ms{order}")
    if not rows:
        print("  none in the traces")


def logs(store: Store, window: Window, component: str, grep: str | None, samples: int, value: str | None = None) -> None:
    con, hm = store.con, _clock(store)
    if not has_view(con, "log"):
        print(f"{store.name} has no logs.")
        return
    if value:
        log_values(store, window, component, grep, value)
        return
    pattern = f"%{grep}%" if grep else "%"
    print(f"Log lines of {component}{f' containing {grep!r}' if grep else ''} per minute:")
    rows = con.execute(
        """SELECT log_name, CAST(floor(ts / 60) * 60 AS BIGINT) AS m, count(*) FROM log
           WHERE cmdb_id = ? AND value ILIKE ? AND ts >= ? AND ts < ? GROUP BY ALL ORDER BY 1, 2""",
        [component, pattern, window.start, window.end],
    ).fetchall()
    current = None
    for name, minute, n in rows:
        if name != current:
            print(f"\n  {name}:", end="")
            current = name
        print(f" {hm(minute)}={n}", end="")
    print("\n\nSample lines:")
    for ts, name, value in con.execute(
        "SELECT * FROM (SELECT ts, log_name, value FROM log WHERE cmdb_id = ? AND value ILIKE ? AND ts >= ? AND ts < ?)"
        f" USING SAMPLE reservoir({int(samples)} ROWS) REPEATABLE (0) ORDER BY ts",
        [component, pattern, window.start, window.end],
    ).fetchall():
        print(f"  {hm(ts)} [{name}] {value[:220]}")


def log_values(store: Store, window: Window, component: str, grep: str | None, regex: str) -> None:
    """A number the log lines carry (the regex's first group, or its whole match), per minute: median and p95."""
    import re

    con, hm = store.con, _clock(store)
    try:
        groups = re.compile(regex).groups
    except re.error as e:
        raise SystemExit(f"--value {regex!r} is not a regular expression: {e}")
    regex = regex if groups else f"({regex})"
    pattern = f"%{grep}%" if grep else "%"
    query = f"""SELECT CAST(floor(ts / 60) * 60 AS BIGINT) AS m, count(*), median(x), quantile_cont(x, 0.95)
               FROM (SELECT ts, TRY_CAST(regexp_extract(value, ?, 1) AS DOUBLE) AS x FROM log
                     WHERE cmdb_id = ? AND value ILIKE ? AND ts >= ? AND ts < ?) WHERE x IS NOT NULL"""
    overall = query.replace("CAST(floor(ts / 60) * 60 AS BIGINT) AS m, ", "", 1)
    try:
        normal = con.execute(overall, [regex, component, pattern, window.start - 3600, window.start]).fetchone()
        rows = con.execute(query + " GROUP BY m ORDER BY m", [regex, component, pattern, window.start, window.end]).fetchall()
    except duckdb.Error as e:
        raise SystemExit(f"--value {regex!r}: {e}")
    print(f"Number captured by {regex!r} in log lines of {component}{f' containing {grep!r}' if grep else ''}, per minute:")
    if normal and normal[0]:
        print(f"normal (the hour before): {normal[0]} lines, median {float(normal[1]):.4g}, p95 {float(normal[2]):.4g}")
    if not rows:
        print("no line in the range carries a number there")
    for m, n, med, p95 in rows:
        print(f"  {hm(m)}  lines {n:6d}  median {float(med):12.4g}  p95 {float(p95):12.4g}")
