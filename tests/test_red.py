"""RED per component: traffic from logs and spans, rises and drops, and which components the traces miss."""

from datetime import timedelta, timezone

import duckdb

from rca.core import onset, red, tools
from rca.core.store import Store, Window

START = 1_615_266_000  # 2021-03-09 13:00 UTC+8
WINDOW = Window(START, START + 1800)
NOISE = [100, 104, 97, 101, 99, 103, 96, 102, 98, 100]


def minutes(values, first=-60):
    return [(START + 60 * (first + i), v) for i, v in enumerate(values)]


def test_a_drop_is_found_as_well_as_a_rise():
    values = [NOISE[i % 10] for i in range(70)] + [3, 0, 1, 0] + [NOISE[i % 10] for i in range(16)]
    (d,) = onset.runs_both_ways("lines", minutes(values), WINDOW.start, WINDOW.end)
    assert (d.direction, d.onset, d.last, d.peak) == (-1, START + 600, START + 780, 0)
    assert d.baseline > 90
    assert onset.deviation("lines", minutes(values), WINDOW.start, WINDOW.end) is None  # the upward test misses it


def test_every_change_of_a_series_is_kept_not_only_the_longest():
    values = [NOISE[i % 10] for i in range(62)] + [200] * 10 + [60] * 4 + [200] * 14
    found = onset.runs_both_ways("lines", minutes(values), WINDOW.start, WINDOW.end)
    assert [d.direction for d in found] == [1, -1]
    assert found[0].onset <= START + 120 and (found[1].onset, found[1].last) == (START + 720, START + 900)


class Rows:
    """A store's views over tables the test fills in (a real store's views read Parquet files)."""

    def __init__(self):
        self.con = duckdb.connect()
        for name, columns in (("log", "ts DOUBLE, log_id VARCHAR, cmdb_id VARCHAR, log_name VARCHAR, value VARCHAR"),
                              ("trace", "ts DOUBLE, cmdb_id VARCHAR, parent_id VARCHAR, span_id VARCHAR, trace_id VARCHAR, "
                                        "duration DOUBLE"),
                              ("metric_container", "ts DOUBLE, cmdb_id VARCHAR, kpi_name VARCHAR, value DOUBLE"),
                              ("metric_app", "ts DOUBLE, tc VARCHAR, sr DOUBLE, mrt DOUBLE, cnt BIGINT")):
            self.con.execute(f"CREATE TABLE {name}_rows ({columns})")
            self.con.execute(f"CREATE VIEW {name} AS SELECT * FROM {name}_rows")

    def add(self, view: str, rows: list[tuple]) -> None:
        self.con.executemany(f"INSERT INTO {view}_rows VALUES ({', '.join('?' * len(rows[0]))})", rows)


def test_series_come_from_logs_and_spans_with_zero_minutes_and_gaps_left_out():
    db = Rows()
    rows = []
    for m in range(-60, 30):
        if m == -30:
            continue  # the store holds no log line at all in this minute: a gap, not a zero
        t = START + 60 * m
        rows.append((t, "a", "web01", "access", '1.2.3.4 "GET / HTTP/1.1" 200 12 "-"'))
        if m >= 10:
            rows.append((t + 1, "b", "web01", "access", '1.2.3.4 "GET / HTTP/1.1" 503 0 "-"'))
        if m % 2 == 0:
            rows.append((t + 2, "c", "db01", "slow", "Query_time: 0.4"))  # a log with no HTTP status
    db.add("log", rows)
    db.add("trace", [(START + 60 * m, "app01", "", f"s{m}", f"t{m}", 20.0) for m in range(-60, 30)])
    found = {s.name: dict(s.points) for s in red.series(db.con, START - 3600, START + 1800)}
    assert set(found) == {"web01 lines/min access", "web01 5xx lines/min access", "db01 lines/min slow",
                          "app01 spans/min", "app01 span ms"}
    assert START - 1800 not in found["db01 lines/min slow"]  # the gap
    assert found["db01 lines/min slow"][START + 60] == 0  # a minute other logs have lines in
    assert found["web01 5xx lines/min access"][START] == 0 and found["web01 5xx lines/min access"][START + 600] == 1
    changes = {c.series.name: c for c in red.changes(db.con, WINDOW)}
    assert [d.direction for d in changes["web01 5xx lines/min access"].runs] == [1]


def test_overview_names_the_components_the_traces_do_not_cover(capsys):
    db = Rows()
    db.add("log", [(START + 60, "a", "web01", "access", "x")])
    db.add("metric_container", [(START + 60, "db01", "cpu", 1.0)])
    db.add("trace", [(START - 600, "app02", "", "s0", "t0", 5.0), (START + 60, "app01", "", "s1", "t1", 5.0)])
    tools._coverage(Store("Test", timezone(timedelta(hours=8)), db.con), WINDOW)
    out = capsys.readouterr().out
    assert "metrics or logs but no spans in this range: db01, web01" in out
    assert "spans in the hour before but none in this range: app02" in out


def test_logs_value_reads_a_number_out_of_the_lines(capsys):
    db = Rows()
    db.add("log", [(START + 5, "a", "web01", "access", f"GET / 200 took={ms}ms") for ms in (10, 20, 30)]
           + [(START + 65, "b", "web01", "access", "GET / 200 took=400ms")])
    tools.log_values(Store("Test", timezone(timedelta(hours=8)), db.con), WINDOW, "web01", None, r"took=(\d+)ms")
    out = capsys.readouterr().out
    assert "13:00  lines      3  median           20" in out and "13:01  lines      1  median          400" in out


def test_a_small_count_that_goes_silent_is_a_drop():
    db = Rows()
    rows = [(START + 60 * m + k, "a", "pay", "spans", "x") for m in range(-60, 7) for k in range([4, 6, 2, 10, 4][m % 5])]
    rows += [(START + 60 * m, "b", "other", "spans", "x") for m in range(-60, 30)]  # the store goes on
    db.add("log", rows)
    (change,) = [c for c in red.changes(db.con, WINDOW, "pay")]
    (d,) = change.runs
    assert (d.direction, d.onset, d.last, d.peak) == (-1, START + 420, START + 1740, 0.0)
