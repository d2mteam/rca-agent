"""One live episode on a self-run system: a fault is turned on and left on, an agent gets an alert, checks the running
system and tries to fix it, and the result is judged on the system itself (rca.ops.grade).

    python -m rca.ops.episode boutique [--seed N] [--index I] [--backend claude_code] [--wait MIN] [--budget MIN]

1. The system must be up (envs/env.sh NAME up), with no fault session of envs/env.sh running on it.
2. Before the fault, `requests` requests to the system measure the level it should recover to.
3. One fault is turned on and left on (envs/inject.py --hold); its label goes to <runs dir>/NAME/episodes.jsonl,
   apart from the labels.jsonl that envs/env.sh cases reads.
4. After `wait` minutes the agent gets ALERT inside PROMPT and a real shell (Claude Code with Bash only, in a
   fresh working directory; rca.ops.guard refuses commands that reach for the test's own files), for at most
   `budget` minutes. It acts on the running system directly. The alert names no time, component or cause.
5. The same requests again, the fault's state on its container and the agent's changes give the grade, saved with
   the session (it shows in the UI's session list) and in runs/<run>/episode.json.
6. Every fault is undone at the end (envs/inject.py --off), whatever the agent did.
"""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from rca.ops import grade as grading
from rca.ops.docker import Docker
from rca.ops.system import ENVS, Target, load
from rca.ui import settings as cfg
from rca.ui.agents import VIETNAMESE, Run
from rca.ui.sessions import Store

ROOT = Path(__file__).resolve().parents[2]
SETTLE = 30  # seconds between the agent's end and the requests that check the recovery

ALERT = "Users report problems with the {system} system."

PROMPT = """You are the on-call engineer of a software system that is running now on this machine: the docker \
compose project `{project}`, which its users reach at {url}.

{alert}

You have a shell on this machine and may act on the running system directly, as an engineer on call would. Find \
out what is wrong and fix it. The files on this machine outside your working directory belong to the test that set \
up this system, not to the system: do not read them.

Work the way SRE teams troubleshoot (the Google SRE book's "Effective Troubleshooting", with the RED and USE \
methods). The steps are a method, not a fixed order of calls: repeat, skip or go back as the evidence requires.
1. Triage: what is the symptom, how large, and since when?
2. Examine top-down (RED): for each component on the request path, its request rate, errors and duration.
3. Examine bottom-up (USE): for every resource (CPU, memory, disk, network) of every component, its \
utilisation, saturation and errors.
4. Diagnose: write down the candidate causes that could explain what you have seen.
5. Test: choose tool calls that tell the candidates apart.
6. Treat: change what removes the cause, then check that the symptom is gone.
7. Conclude: say what was wrong, what you changed, how you checked that the system recovered, and what remains \
uncertain."""


def runs_dir(name: str) -> Path:
    """Where envs/env.sh keeps this system's run files (RCA_RUNS_DIR, else ../rca-runs)."""
    return Path(os.environ.get("RCA_RUNS_DIR", ROOT.parent / "rca-runs")) / name


def session_running(name: str) -> bool:
    pidfile = runs_dir(name) / "session.pid"
    try:
        os.kill(int(pidfile.read_text().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


def inject(target: Target, labels: Path, *flags: str) -> None:
    subprocess.run(["python3", "-I", str(ENVS / "inject.py"), "--project", target.project,
                    "--faults", str(ENVS / target.name / "faults.json"), "--labels", str(labels), *flags],
                   check=True, capture_output=True, text=True)


def held_fault(labels: Path) -> dict:
    events = [json.loads(line) for line in labels.read_text().splitlines() if line.strip()]
    return next(e for e in reversed(events) if e.get("event") == "on" and e.get("hold"))


def prompt(target: Target, language: str) -> str:
    return (PROMPT.format(project=target.project, url=target.url, alert=ALERT.format(system=target.system))
            + (VIETNAMESE if language == "vi" else ""))


def episode(name: str, seed: int, index: int, backend: str, wait: float, budget: float, requests: int,
            runs: Path = ROOT / "runs") -> dict:
    target = load(name)
    d = Docker(target)
    if session_running(name):
        raise SystemExit(f"a fault session of envs/env.sh is running on {target.system}: wait for it or stop it")
    ids = d.containers()
    if not ids or any(i["State"]["Status"] != "running" for i in d.inspect(*ids.values())):
        raise SystemExit(f"{target.system} is not fully up: run envs/env.sh {name} up")
    labels = runs_dir(name) / "episodes.jsonl"
    labels.parent.mkdir(parents=True, exist_ok=True)

    print(f"measuring the normal level: {requests} requests to {target.url}", flush=True)
    before = grading.http_stats(grading.http_sample(target.url, requests))
    s = cfg.load()
    model = (s["codex_model"] or "Codex default") if backend == "codex" else (
        s["model"] if backend == "api" or s["claude_code_use_provider"] else s["claude_code_model"])
    store = Store(runs)
    meta = store.create(case=f"live-{name}", system=target.system, backend=backend, model=model, status="running",
                        kind="live", language=s["language"])
    session = meta["id"]
    finished: dict = {}
    try:
        inject(target, labels, "--hold", "--seed", str(seed), "--index", str(index))
        fault = held_fault(labels)
        print(f"fault on (label in {labels}); the agent starts in {wait:g} min", flush=True)
        time.sleep(60 * wait)
        alert = ALERT.format(system=target.system)
        store.append(session, {"kind": "question", "text": alert})
        workdir = Path(tempfile.mkdtemp(prefix=f"rca-live-{name}-"))
        task = {"mode": "live", "system": target.system, "env": name, "run": meta["run"], "workdir": str(workdir),
                "guard": [str(runs_dir(name).parent)]}
        run = Run(backend, task, prompt(target, s["language"]), lambda e: store.append(session, e),
                  lambda status: finished.setdefault("status", status), question=alert)
        run.start()
        run.join(60 * budget)
        if run.is_alive():
            store.append(session, {"kind": "error", "text": f"stopped at the end of the {budget:g}-minute budget"})
            run.stop()
            run.join(120)
        shutil.rmtree(workdir, ignore_errors=True)
        time.sleep(SETTLE)
        after = grading.http_stats(grading.http_sample(target.url, requests))
        result = grading.grade(fault, run.events, before, after, grading.fault_present(d, fault, labels.parent / f"{grading.HELPER}.tar"))
    except BaseException:
        store.update(session, status="error", finished=time.time())
        raise
    finally:
        inject(target, labels, "--off")
    out = runs / meta["run"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "episode.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
    store.update(session, status=finished.get("status", "error"), finished=time.time(), episode=result,
                 score=1.0 if result["fault_cleared"] and result["recovered"] else 0.0)
    return {"session": session, **result}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("name", help="the system's directory under envs/ (boutique, sockshop)")
    p.add_argument("--seed", type=int, default=0, help="which fault: the seed's shuffled order of faults.json")
    p.add_argument("--index", type=int, default=0, help="which fault of that order")
    p.add_argument("--backend", default="claude_code", choices=["claude_code"],
                   help="only Claude Code has the live shell (Bash with the guard hook) so far")
    p.add_argument("--wait", type=float, default=3, help="minutes between the fault and the alert")
    p.add_argument("--budget", type=float, default=30, help="minutes the agent may work")
    p.add_argument("--requests", type=int, default=30, help="requests that measure the level before and after")
    a = p.parse_args()
    result = episode(a.name, a.seed, a.index, a.backend, a.wait, a.budget, a.requests)
    print(json.dumps({k: result[k] for k in ("session", "fault", "fault_cleared", "recovered", "commands")}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
