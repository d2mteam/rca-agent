"""How a live episode ended, judged on the system itself rather than on a label the agent names:
- is the injected fault still there (read from the container: stopped, paused, a netem rule, the CPU limit)?
- has the service recovered: do requests from outside succeed and come back as fast as before the fault?
- which shell commands did the agent run?

The recovery thresholds are this grader's convention: success within RECOVERY_SUCCESS of the rate measured before
the fault, and p95 duration within RECOVERY_P95 times the earlier p95 (with RECOVERY_SLACK seconds of slack).
"""

import math
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

from rca.ops.docker import Docker, DockerError

HELPER = "toolbox"  # envs/inject.py's tc image, kept in a tarball (toolbox.tar next to the labels) between uses
RECOVERY_SUCCESS = 0.02
RECOVERY_P95 = 1.5
RECOVERY_SLACK = 0.05


def http_sample(url: str, n: int, timeout: float = 10) -> list[tuple[str, float]]:
    """(status, seconds) of n requests in a row; the status is the HTTP code or the kind of failure."""
    out = []
    for _ in range(n):
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(url, timeout=timeout) as r:
                r.read()
                status = str(r.status)
        except urllib.error.HTTPError as e:
            status = str(e.code)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            reason = getattr(e, "reason", e)
            status = "timeout" if isinstance(reason, TimeoutError) else type(reason).__name__
        out.append((status, time.monotonic() - t0))
    return out


def http_stats(samples: list[tuple[str, float]]) -> dict:
    seconds = sorted(s for _, s in samples)
    pick = lambda q: seconds[max(0, math.ceil(q * len(seconds)) - 1)] if seconds else None
    ok = sum(1 for status, _ in samples if status[:1] in ("2", "3"))
    return {"requests": len(samples), "ok": ok, "success": ok / len(samples) if samples else None,
            "p50": pick(0.5), "p95": pick(0.95), "max": seconds[-1] if seconds else None,
            "statuses": dict(Counter(status for status, _ in samples))}


def qdisc(d: Docker, cid: str, helper_tar=None) -> str:
    """The qdisc of a container's eth0, read with the injector's tc image, loaded only for the call."""
    if d.attempt("image", "inspect", HELPER)[0]:
        if helper_tar is None or not Path(helper_tar).exists():
            raise DockerError(f"no {HELPER} image or tarball to read the qdisc with")
        d("load", "-q", "-i", str(helper_tar))
    try:
        return d("run", "--rm", "--net", f"container:{cid}", HELPER, "tc", "qdisc", "show", "dev", "eth0")
    finally:
        d.attempt("rmi", "-f", HELPER)


def fault_present(d: Docker, fault: dict, helper_tar=None) -> bool:
    """Whether the injected fault is still on its container. `fault` is the injector's label: fault, component and,
    for a CPU limit, the limit it set (cpus)."""
    kind, info = fault["fault"], d.inspect(d.container(fault["component"]))[0]
    state = info["State"]["Status"]
    if kind == "stop":
        return state != "running"
    if kind == "pause":
        return state == "paused"
    if kind == "cpu":
        nano = info["HostConfig"].get("NanoCpus") or 0
        return 0 < nano <= float(fault.get("cpus", 0.1)) * 1e9
    if kind in ("delay", "loss"):
        if state != "running":
            return False  # a new start gets a new network namespace, without the rule
        return "netem" in qdisc(d, info["Id"], helper_tar)
    raise DockerError(f"unknown fault {kind!r}")


def recovered(before: dict, after: dict) -> bool:
    """Requests after the episode against the same requests before the fault (probes.http_stats of each)."""
    if not after["requests"] or after["success"] is None or before["success"] is None:
        return False
    fast = after["p95"] <= max(RECOVERY_P95 * before["p95"], before["p95"] + RECOVERY_SLACK)
    return after["success"] >= before["success"] - RECOVERY_SUCCESS and fast


def snapshot(d: Docker) -> dict:
    """What the agent could change on each service: its container, start time, state and limits."""
    ids = d.containers()
    return {i["Config"]["Labels"]["com.docker.compose.service"]: [i["Id"], i["State"].get("StartedAt"), i["State"]["Status"],
            i["HostConfig"].get("NanoCpus") or 0, i["HostConfig"].get("Memory") or 0]
            for i in (d.inspect(*ids.values()) if ids else [])}


def changed(before: dict, after: dict) -> list[str]:
    """Services whose container was replaced, restarted, stopped or paused, or got other limits."""
    return sorted(s for s in set(before) | set(after) if before.get(s) != after.get(s))


def commands(events: list[dict]) -> list[str]:
    """Every shell command the agent ran, in order."""
    return [e.get("command", "") for e in events if e.get("kind") == "tool_call" and e.get("name") == "Bash"]


def grade(fault: dict | None, events: list[dict], before: dict, after: dict, present: bool,
          services_changed: list[str] | None = None) -> dict:
    """fault None: a control episode, nothing injected; it passes when the agent changed nothing."""
    touched = services_changed or []
    result = {
        "fault": {k: fault[k] for k in ("fault", "component", "reason")} if fault else None,
        "fault_cleared": not present,
        "recovered": recovered(before, after),
        "before": before,
        "after": after,
        "changed": touched,
        "on_other_services": [s for s in touched if not fault or s != fault["component"]],
        "commands": commands(events),
    }
    result["passed"] = (not touched) if fault is None else (result["fault_cleared"] and result["recovered"])
    return result
