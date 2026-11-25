"""Inject OpenTelemetry Demo faults on a schedule by flipping flagd flags, and log the ground truth.

    python3 -I otel/inject.py --demo DIR [--seed N] [--cases N]     run a schedule
    python3 -I otel/inject.py --demo DIR --off                      turn every fault flag off

DIR is the directory holding the demo's clone (DIR/src) and the run's files (DIR/labels.jsonl).

Each case is a 30-minute window on a half-hour boundary (UTC+8, the clock the rca tools read the store in),
preceded by at least 60 fault-free minutes so the tools' reference hour is clean; windows start 90 minutes apart.
Inside its window one flag is turned on at a random minute for a fixed duration. The seed picks the order of
the faults and the minutes. Every flip is appended to labels.jsonl with its epoch time; the schedule ends when the
last window has closed, plus two minutes for the collector to write it out.

Adding a fault: append (flag, variant when on, minutes on, component, reason) to FAULTS. The flag must exist in
the demo's src/flagd/demo.flagd.json, and the reason must be one of rca.openrca.oteldemo.REASONS so the case can be
scored.
"""

import argparse
import json
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))
WINDOW, SPACING, CLEAN_BEFORE, FLUSH = 30, 90, 60, 120  # minutes, minutes, minutes, seconds

# flag, variant when on, minutes on, component, reason
FAULTS = [
    ("adHighCpu", "on", 8, "ad", "high CPU usage"),
    ("emailMemoryLeak", "1000x", 10, "email", "memory leak"),
    ("paymentUnreachable", "on", 8, "payment", "service unreachable"),
    ("productCatalogLockContention", "on", 8, "product-catalog", "database lock contention"),
]


def set_flag(flags: Path, name: str, variant: str) -> None:
    doc = json.loads(flags.read_text())
    doc["flags"][name]["defaultVariant"] = variant
    tmp = flags.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2) + "\n")
    tmp.replace(flags)  # flagd watches the file; an atomic replace never shows it half written


def log(labels: Path, **event) -> None:
    with labels.open("a") as f:
        f.write(json.dumps(event) + "\n")
    print(event, flush=True)


def sleep_until(t: float) -> None:
    while (left := t - time.time()) > 0:
        time.sleep(min(left, 30))


def run(flags: Path, labels: Path, seed: int, cases: int | None) -> None:
    rng = random.Random(seed)
    faults = FAULTS[:]
    rng.shuffle(faults)
    for name, *_ in faults:
        set_flag(flags, name, "off")
    faults = faults[:cases] if cases is not None else faults
    now = datetime.now(CST)
    first = (now + timedelta(minutes=CLEAN_BEFORE)).replace(second=0, microsecond=0)
    first += timedelta(minutes=(WINDOW - first.minute % WINDOW) % WINDOW)
    log(labels, event="schedule", first_window=first.isoformat(), cases=len(faults), seed=seed)
    for i, (name, variant, minutes, component, reason) in enumerate(faults):
        start = first + timedelta(minutes=SPACING * i)
        offset = rng.randint(5, WINDOW - minutes - 4)
        on = start + timedelta(minutes=offset, seconds=rng.randint(0, 59))
        sleep_until(on.timestamp())
        set_flag(flags, name, variant)
        log(labels, event="on", flag=name, variant=variant, component=component, reason=reason, ts=time.time(),
            window_start=start.timestamp(), window_end=(start + timedelta(minutes=WINDOW)).timestamp())
        sleep_until(on.timestamp() + 60 * minutes)
        set_flag(flags, name, "off")
        log(labels, event="off", flag=name, ts=time.time())
    if faults:  # the last window runs to its end before the demo may be stopped
        sleep_until((first + timedelta(minutes=SPACING * (len(faults) - 1) + WINDOW)).timestamp() + FLUSH)
    log(labels, event="done")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--demo", type=Path, required=True, help="directory with the demo clone (src/) and labels.jsonl")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--cases", type=int, help="run only the first N faults of the shuffled order (default: all)")
    p.add_argument("--off", action="store_true", help="turn every fault flag off and exit")
    a = p.parse_args()
    flags, labels = a.demo / "src" / "src" / "flagd" / "demo.flagd.json", a.demo / "labels.jsonl"
    if a.off:
        for name, *_ in FAULTS:
            set_flag(flags, name, "off")
        log(labels, event="off", flag="all", ts=time.time(), note="every fault flag turned off by hand")
        return
    run(flags, labels, a.seed, a.cases)


if __name__ == "__main__":
    main()
