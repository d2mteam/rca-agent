from datetime import timedelta, timezone

import duckdb

from rca.core import tools
from rca.core.store import Store, Window

START = 1_615_266_000
WINDOW = Window(START, START + 1800)


def test_calls_count_a_named_callee_once_and_show_one_without_spans(capsys):
    con = duckdb.connect()
    con.execute("CREATE TABLE trace (ts DOUBLE, cmdb_id VARCHAR, parent_id VARCHAR, span_id VARCHAR, trace_id VARCHAR, "
                "duration DOUBLE, call_target VARCHAR)")
    con.execute("CREATE TABLE metric_app (ts DOUBLE, tc VARCHAR, sr DOUBLE, mrt DOUBLE, cnt BIGINT)")
    t = START + 60
    con.executemany("INSERT INTO trace VALUES (?, ?, ?, ?, ?, ?, ?)", [
        (t, "frontend", "", "f1", "t1", 50.0, "checkout"),       # a call whose callee has a span of its own
        (t, "checkout", "f1", "c1", "t1", 40.0, None),
        (t, "checkout", "c1", "c2", "t1", 30.0, "payment"),      # a call to a service that leaves no span
    ])
    tools.calls(Store("Test", timezone(timedelta(hours=8)), con), WINDOW)
    pairs = {tuple(line.split()[:3]): int(line.split()[3]) for line in capsys.readouterr().out.splitlines() if " -> " in line and not line.startswith("caller")}
    assert pairs == {("frontend", "->", "checkout"): 1, ("checkout", "->", "payment"): 1}
