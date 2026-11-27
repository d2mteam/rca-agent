"""Inject faults into a docker compose system on a schedule, from outside the system, and log the ground truth.

    python3 -I envs/inject.py --project P --faults F --labels L [--seed N] [--cases N] [timing options]
    python3 -I envs/inject.py --project P --faults F --labels L --hold [--seed N] [--index I]
                                                               turn one fault on now and leave it on (a live episode)
    python3 -I envs/inject.py --project P --faults F --labels L --off      undo every fault on every container

P is the compose project, F a JSON list of {"component": <compose service>, "fault": <kind>}, L the labels file.
A fault is done to the service's container through docker, so nothing inside the system knows of it:

  stop    docker stop, then start          service down
  pause   docker pause, then unpause       service unresponsive
  delay   tc netem delay 300ms 50ms        network latency
  loss    tc netem loss 30%                network packet loss
  cpu     docker update --cpus 0.1         CPU limit   (lifted to every CPU of the host after)

tc runs in a throwaway container sharing the target's network namespace, so the target needs no capability of its
own. Its image (HELPER, a plain name) is on docker only while tc runs: it is loaded from a tarball kept next to the
labels file (built the first time) and removed right after, so the machine does not show a fault-injection tool. Each case is a window (30 min by default, on a boundary of its length, UTC+8) preceded by
fault-free minutes (60 by default, so the tools' reference hour is clean), one fault at a random minute inside it.
Every change is appended to L with its epoch time; the schedule ends when the last window has closed, plus two
minutes for the collector to write it out.
"""

import argparse
import json
import random
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))
FLUSH = 120  # seconds after the last window closes
HELPER = "toolbox"
HELPER_BUILD = "FROM alpine:3.20\nRUN apk add --no-cache iproute2-tc\n"
HELPER_STORE: Path | None = None  # the tarball the image is kept in between uses; set from --labels
REASONS = {"stop": "service down", "pause": "service unresponsive", "delay": "network latency",
           "loss": "network packet loss", "cpu": "CPU limit"}
NETEM = {"delay": ["delay", "300ms", "50ms"], "loss": ["loss", "30%"]}
CPU_LIMIT = 0.1  # cores left to a service under the cpu fault


def docker(*args: str, check: bool = True) -> str:
    r = subprocess.run(["docker", *args], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"docker {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout.strip()


def container(project: str, service: str) -> str:
    ids = docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}",
                 "--filter", f"label=com.docker.compose.service={service}").split()
    if not ids:
        raise RuntimeError(f"no container for service {service!r} in project {project!r}")
    return ids[0]


def tc(cid: str, *args: str, check: bool = True) -> None:
    """Run tc in the target's network namespace; the helper image exists only for the length of the call."""
    if subprocess.run(["docker", "image", "inspect", HELPER], capture_output=True).returncode:
        if HELPER_STORE and HELPER_STORE.exists():
            docker("load", "-q", "-i", str(HELPER_STORE))
        else:
            subprocess.run(["docker", "build", "-q", "-t", HELPER, "-"], input=HELPER_BUILD, text=True,
                           capture_output=True, check=True)
            if HELPER_STORE:
                docker("save", "-o", str(HELPER_STORE), HELPER)
    try:
        docker("run", "--rm", "--net", f"container:{cid}", "--cap-add", "NET_ADMIN", HELPER, "tc", *args, check=check)
    finally:
        docker("rmi", "-f", HELPER, check=False)


def turn_on(cid: str, fault: str) -> None:
    if fault == "stop":
        docker("stop", "-t", "2", cid)
    elif fault == "pause":
        docker("pause", cid)
    elif fault in NETEM:
        tc(cid, "qdisc", "add", "dev", "eth0", "root", "netem", *NETEM[fault])
    elif fault == "cpu":
        docker("update", "--cpus", str(CPU_LIMIT), cid)
    else:
        raise ValueError(f"unknown fault {fault!r}; choose from {', '.join(REASONS)}")


def turn_off(cid: str, fault: str) -> None:
    if fault == "stop":
        docker("start", cid)
    elif fault == "pause":
        docker("unpause", cid)
    elif fault in NETEM:
        tc(cid, "qdisc", "del", "dev", "eth0", "root")
    elif fault == "cpu":
        uncap(cid)


def uncap(cid: str, check: bool = True) -> None:
    """Lift a --cpus limit. docker cannot unset one (--cpus 0 leaves it), so it becomes every CPU of the host."""
    docker("update", "--cpus", docker("info", "--format", "{{.NCPU}}"), cid, check=check)


def undo_all(project: str) -> None:
    """Every fault off on every container of the project, whatever was on; errors for what was not on are ignored."""
    for cid in docker("ps", "-aq", "--filter", f"label=com.docker.compose.project={project}").split():
        state = docker("inspect", "-f", "{{.State.Status}}", cid, check=False)
        if state == "paused":
            docker("unpause", cid, check=False)
        elif state in ("exited", "created"):
            docker("start", cid, check=False)
        uncap(cid, check=False)
        if docker("inspect", "-f", "{{.State.Running}}", cid, check=False) == "true":
            tc(cid, "qdisc", "del", "dev", "eth0", "root", check=False)


def log(labels: Path, **event) -> None:
    with labels.open("a") as f:
        f.write(json.dumps(event) + "\n")
    print(event, flush=True)


def sleep_until(t: float) -> None:
    while (left := t - time.time()) > 0:
        time.sleep(min(left, 30))


def run(project: str, faults: list[dict], labels: Path, seed: int, cases: int | None, warmup: int, window: int,
        spacing: int, minutes: int) -> None:
    rng = random.Random(seed)
    faults = faults[:]
    rng.shuffle(faults)
    faults = faults[:cases] if cases is not None else faults
    now = datetime.now(CST)
    first = (now + timedelta(minutes=warmup)).replace(second=0, microsecond=0)
    first += timedelta(minutes=(window - first.minute % window) % window)
    log(labels, event="schedule", first_window=first.isoformat(), cases=len(faults), seed=seed, window=window,
        spacing=spacing, minutes=minutes, project=project)
    for i, f in enumerate(faults):
        start = first + timedelta(minutes=spacing * i)
        offset = rng.randint(min(5, window - minutes - 1), max(5, window - minutes - 4))
        on = start + timedelta(minutes=offset, seconds=rng.randint(0, 59))
        sleep_until(on.timestamp())
        cid = container(project, f["component"])
        turn_on(cid, f["fault"])
        log(labels, event="on", fault=f["fault"], component=f["component"], reason=REASONS[f["fault"]], ts=time.time(),
            window_start=start.timestamp(), window_end=(start + timedelta(minutes=window)).timestamp())
        sleep_until(on.timestamp() + 60 * minutes)
        turn_off(cid, f["fault"])
        log(labels, event="off", fault=f["fault"], component=f["component"], ts=time.time())
    if faults:  # the last window runs to its end before the system may be stopped
        sleep_until((first + timedelta(minutes=spacing * (len(faults) - 1) + window)).timestamp() + FLUSH)
    log(labels, event="done")


def hold(project: str, faults: list[dict], labels: Path, seed: int, index: int) -> None:
    """Turn one fault on now and leave it on: the fault at `index` of the seed's shuffled order. The label carries
    hold: true, and for a CPU limit the limit set, so a grader can tell whether it is still there."""
    rng = random.Random(seed)
    faults = faults[:]
    rng.shuffle(faults)
    f = faults[index % len(faults)]
    cid = container(project, f["component"])
    turn_on(cid, f["fault"])
    log(labels, event="on", fault=f["fault"], component=f["component"], reason=REASONS[f["fault"]], ts=time.time(),
        hold=True, seed=seed, index=index, project=project, **({"cpus": CPU_LIMIT} if f["fault"] == "cpu" else {}))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--project", required=True, help="the compose project")
    p.add_argument("--faults", type=Path, required=True, help='JSON list of {"component": ..., "fault": ...}')
    p.add_argument("--labels", type=Path, required=True)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--cases", type=int, help="run only the first N faults of the shuffled order (default: all)")
    p.add_argument("--warmup", type=int, default=60, help="fault-free minutes before the first window")
    p.add_argument("--window", type=int, default=30, help="minutes per case window")
    p.add_argument("--spacing", type=int, default=90, help="minutes between window starts")
    p.add_argument("--minutes", type=int, default=8, help="minutes each fault stays on")
    p.add_argument("--off", action="store_true", help="undo every fault and exit")
    p.add_argument("--hold", action="store_true", help="turn one fault on now, leave it on, and exit")
    p.add_argument("--index", type=int, default=0, help="with --hold: which fault of the seed's shuffled order")
    a = p.parse_args()
    global HELPER_STORE
    HELPER_STORE = a.labels.parent / f"{HELPER}.tar"
    a.labels.parent.mkdir(parents=True, exist_ok=True)
    if a.off:
        undo_all(a.project)
        log(a.labels, event="off", fault="all", component="all", ts=time.time(), note="every fault undone by hand")
        return
    faults = json.loads(a.faults.read_text())
    unknown = [f for f in faults if f.get("fault") not in REASONS]
    if unknown:
        raise SystemExit(f"unknown faults in {a.faults}: {unknown}")
    if a.hold:
        hold(a.project, faults, a.labels, a.seed, a.index)
        return
    run(a.project, faults, a.labels, a.seed, a.cases, a.warmup, a.window, a.spacing, a.minutes)


if __name__ == "__main__":
    main()
