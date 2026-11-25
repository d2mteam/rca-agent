"""Investigation tools: what an agent can look at in a system's telemetry, over a time range it picks.

None of them knows the answer, the answer space or how the answer is scored. They hold no knowledge of what a
signal means either: raw ones show the data, statistical ones rank what departed from normal. Reading meaning into
metric names and log lines is left to the agent. A tool takes the hour before the range as the normal level and
reads every day in the store and every component found in its data. Times are shown on the store's clock.

  overview   business KPIs per minute, log and span volume vs normal      (raw)
  calls      caller -> callee pairs seen in the traces, vs normal          (raw)
  series     KPIs of one component minute by minute                        (raw)
  logs       log lines of one component, optionally grepped, per minute   (raw)
  baro       metric series ranked by BARO (BOCPD + RobustScorer)   (statistical)
  exclusive  exclusive-time rises per component, from the traces   (statistical)
  traces     MicroRank ranking of traced components               (statistical)
  onset      when one component started to deviate, and when its callers did   (verification)
"""

from datetime import datetime

import duckdb

from rca.core import exclusive_time, microrank, onset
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

    if has_view(con, "log"):
        print("\nLog lines per component and log (window vs normal, scaled to the window length)")
        for cmdb, name, now, normal in con.execute(
            """SELECT cmdb_id, log_name, count(*) FILTER (WHERE ts >= ?) AS now, count(*) FILTER (WHERE ts < ?) * ? AS normal
               FROM log WHERE (ts >= ? AND ts < ?) OR (ts >= ? AND ts < ?) GROUP BY ALL ORDER BY cmdb_id, log_name""",
            [window.start, window.start, scale, window.start, window.end, ref_start, ref_end],
        ).fetchall():
            print(f"  {cmdb:9} {name:22} {now:7d}  normal {normal:9.0f}")

    print("\nSpans per component (window vs normal; mean duration ms)")
    for cmdb, now, normal, d_now, d_normal in con.execute(
        """SELECT cmdb_id, count(*) FILTER (WHERE ts >= ?), count(*) FILTER (WHERE ts < ?) * ?,
                  avg(duration) FILTER (WHERE ts >= ?), avg(duration) FILTER (WHERE ts < ?)
           FROM trace WHERE ((ts >= ? AND ts < ?) OR (ts >= ? AND ts < ?)) AND cmdb_id IS NOT NULL
           GROUP BY ALL ORDER BY cmdb_id""",
        [window.start, window.start, scale, window.start, window.start, window.start, window.end, ref_start, ref_end],
    ).fetchall():
        print(f"  {cmdb:9} {now:7d}  normal {normal:9.0f}   duration {d_now or 0:8.1f}  normal {d_normal or 0:8.1f}")


def calls(store: Store, window: Window) -> None:
    con, hm = store.con, _clock(store)
    ref_start, ref_end, ref_name = _reference(con, window)
    scale = (window.end - window.start) / (ref_end - ref_start)
    print(f"Normal level: {ref_name}. A call is a span whose child span is on another component, or a span")
    print("naming the component it calls when that one leaves no span (a database); its duration is the caller's")
    print("span. Counts are scaled to the window length.\n")
    print(f"{'caller':9} -> {'callee':9} {'calls':>8} {'normal':>8}  {'mean ms':>9} {'normal':>9}")
    for caller, callee, now, normal, d_now, d_normal in con.execute(
        """WITH s AS (SELECT trace_id, span_id, parent_id, cmdb_id, call_target, duration, ts >= ? AS win FROM trace
                      WHERE (ts >= ? AND ts < ?) OR (ts >= ? AND ts < ?)),
                pairs AS (SELECT p.cmdb_id AS caller, c.cmdb_id AS callee, p.duration, p.win
                          FROM s p JOIN s c ON c.trace_id = p.trace_id AND c.parent_id = p.span_id AND c.span_id <> c.parent_id
                          WHERE c.cmdb_id <> p.cmdb_id
                          UNION ALL
                          SELECT cmdb_id, call_target, duration, win FROM s WHERE call_target IS NOT NULL)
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
    print("tested on their differences. Sorted by onset.\n")
    found = onset.deviations(con, window, component, pattern)
    print(f"{'onset':5}  {'samples':>7}  {'level':8}  {'baseline':>12} -> {'peak':>12}  series")
    for d in found[:top]:
        print(f"{hm(d.onset)}  {d.samples:7d}  {onset.LEVELS[d.level]:8}  {d.baseline:12.4g} -> {d.peak:12.4g}  "
              f"{d.series}{' (differences)' if d.differenced else ''}")
    if not found:
        print("no deviation")
    elif len(found) > top:
        print(f"... {len(found) - top} more; narrow with --pattern")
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


def logs(store: Store, window: Window, component: str, grep: str | None, samples: int) -> None:
    con, hm = store.con, _clock(store)
    if not has_view(con, "log"):
        print(f"{store.name} has no logs.")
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
