"""OpenRCA-style cases for a self-run OpenTelemetry Demo (Astronomy Shop) with faults injected through its flagd flags.

    python -m rca.openrca.oteldemo <labels.jsonl> <out dir>     # writes <out>/query.csv and <out>/record.csv

The answer space below names the demo's components; its reasons name what the failure flags do (adHighCpu,
emailMemoryLeak, paymentUnreachable, productCatalogLockContention, adManualGc, cartFailure/paymentFailure/adFailure,
imageSlowLoad, recommendationCacheFailure), whether or not a run injects them.
"""

import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from rca.openrca.cases import CST

COMPONENTS = (
    "frontend-proxy",
    "frontend",
    "ad",
    "cart",
    "checkout",
    "currency",
    "email",
    "image-provider",
    "payment",
    "product-catalog",
    "quote",
    "recommendation",
    "shipping",
    "valkey-cart",
    "astronomy-db",
)

REASONS = (
    "high CPU usage",
    "memory leak",
    "garbage collection pauses",
    "request failures",
    "service unreachable",
    "database lock contention",
    "slow responses",
    "cache failure",
)


def write_cases(labels: Path, out: Path):
    events = [json.loads(l) for l in open(labels) if l.strip()]
    on = [e for e in events if e["event"] == "on"]
    with open(out / "record.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["level", "component", "timestamp", "datetime", "reason"])
        for e in on:
            w.writerow(["service", e["component"], int(e["ts"]),
                        datetime.fromtimestamp(int(e["ts"]), CST).strftime("%Y-%m-%d %H:%M:%S"), e["reason"]])
    with open(out / "query.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["task_index", "instruction", "scoring_points"])
        for e in on:
            s, t = (datetime.fromtimestamp(e[k], CST) for k in ("window_start", "window_end"))
            when = datetime.fromtimestamp(int(e["ts"]), CST).strftime("%Y-%m-%d %H:%M:%S")
            w.writerow(["task_7",
                        f"On {s:%B} {s.day}, {s:%Y}, between {s:%H:%M} and {t:%H:%M}, there was a single failure in the "
                        "system. The root cause component, the exact time of the root cause occurrence, and the "
                        "underlying reason are unknown. Please identify the root cause occurrence datetime, the root "
                        "cause component, and the root cause reason.",
                        f"The only root cause occurrence time is within 1 minutes (i.e., <=1min) of {when}\n"
                        f"The only predicted root cause component is {e['component']}\n"
                        f"The only predicted root cause reason is {e['reason']}\n"])


if __name__ == "__main__":
    out = Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    write_cases(Path(sys.argv[1]), out)
