"""BARO (Pham et al., FSE'24) over a time range of a store, with the authors' fse-baro package.

1. Build a one-minute table over the hour before the window plus the window:
   every metric_container series of a candidate component, and for every
   business service its mean response time as `<service>_latency` and its
   failure rate (100 - sr) as `<service>_error`.
2. Multivariate BOCPD over the latency/error columns finds change points; the
   first one inside the range is the root cause time. Without one, the
   window start splits normal from abnormal.
3. RobustScorer ranks every column by max((x - median) / IQR) after the split.
   This follows the authors' fse-baro package: increases only, and a series
   constant before the split is dropped. The paper (Eq. 3, Algorithm 1) scores
   |x - median| / IQR instead, counting drops too; two_sided=True does that.
Turning the ranking into an OpenRCA answer is rca.openrca.baselines.baro.

Needs the optional group: `uv run --group baro python -m rca ...`.
"""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd
from baro.anomaly_detection import bocpd
from baro.root_cause_analysis import preprocess

from rca.core.store import Window


def minute_table(con: duckdb.DuckDBPyConnection, start: int, end: int,
                 components: tuple[str, ...] | None = None) -> pd.DataFrame:
    """Every metric series (of these components only, when given) and the business columns, one row per minute."""
    components = list(components or [])
    only = f"AND cmdb_id IN ({', '.join('?' * len(components))})" if components else "AND cmdb_id IS NOT NULL"
    long = con.execute(
        f"""
        SELECT CAST(floor(ts / 60) * 60 AS BIGINT) AS time, cmdb_id || '|' || kpi_name AS col, avg(value) AS value
        FROM metric_container WHERE ts >= ? AND ts < ? {only} GROUP BY ALL
        UNION ALL
        SELECT CAST(floor(ts / 60) * 60 AS BIGINT), tc || '_latency', avg(mrt) FROM metric_app WHERE ts >= ? AND ts < ? GROUP BY ALL
        UNION ALL
        SELECT CAST(floor(ts / 60) * 60 AS BIGINT), tc || '_error', avg(100 - sr) FROM metric_app WHERE ts >= ? AND ts < ? GROUP BY ALL
        """,
        [start, end, *components, start, end, start, end],
    ).df()
    wide = long.pivot_table(index="time", columns="col", values="value").sort_index()
    # Container metrics arrive every 60-120 s; carry the last value over empty minutes.
    return wide.ffill().bfill().reset_index()


@dataclass(frozen=True)
class Ranked:
    column: str
    score: float
    onset: int
    peak: float
    centre: float


def rank_series(con: duckdb.DuckDBPyConnection, window: Window, two_sided: bool = False) -> tuple[int, list[Ranked]]:
    """Split time from BOCPD and every column scored as RobustScorer does, highest first.

    The score is BARO's max((x - median) / IQR) after the split, with an IQR of 0
    counting as 1; onset is the first row after the split scoring 3 or more.
    """
    split_time, _, ranked = rank_series_detail(con, window, two_sided)
    return split_time, ranked


def rank_series_detail(con: duckdb.DuckDBPyConnection, window: Window,
                       two_sided: bool = False) -> tuple[int, bool, list[Ranked]]:
    """As rank_series, plus whether BOCPD found the split inside the window (False: the window start is used)."""
    data = minute_table(con, window.start - 3600, window.end)  # every component in the data, not only the answerable ones
    window_rows = [i for i, t in enumerate(data["time"]) if t >= window.start]
    # bocpd reports a change first seen in row i as i + 1, and always reports len(data).
    changed_rows = [i - 1 for i in bocpd(data) if i < len(data)]
    change_points = [i for i in changed_rows if data["time"].iloc[i] >= window.start]
    detected = bool(change_points)
    split = change_points[0] if detected else window_rows[0]
    split_time = int(data["time"].iloc[split])

    times = data["time"].to_numpy()[split:]
    normal, abnormal = preprocess(data.head(split)), preprocess(data.tail(len(data) - split))
    ranked = []
    for column in (c for c in normal.columns if c in abnormal.columns):
        a, b = normal[column].to_numpy(), abnormal[column].to_numpy()
        centre = float(np.median(a))
        iqr = float(np.percentile(a, 75) - np.percentile(a, 25)) or 1.0
        scores = np.abs(b - centre) / iqr if two_sided else (b - centre) / iqr
        peak = int(np.argmax(scores))
        onset = next((i for i, s in enumerate(scores) if s >= 3), peak)
        ranked.append(Ranked(column, float(scores[peak]), int(times[onset]), float(b[peak]), centre))
    return split_time, detected, sorted(ranked, key=lambda r: r.score, reverse=True)
