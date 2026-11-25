"""The OpenRCA protocol an agent follows from the shell: read the query, keep hypotheses, submit answers.

`question` shows what the core tools never do, the answer space; `submit` checks an answer against it and records
it for the scorer. The investigation itself uses the core tools (rca.core.tools).
"""

import json
from datetime import datetime
from pathlib import Path

import duckdb

from rca.core.store import has_view
from rca.openrca import hypotheses, systems
from rca.openrca.cases import CST, Case
from rca.openrca.scoring import TIME_FORMAT, Answer, write_predictions


def question(con: duckdb.DuckDBPyConnection, case: Case, protocol: str = "hypotheses") -> None:
    """The query, its window, the answer space, the tools and how to submit."""
    space = systems.get(case.system)
    print(case.instruction or "A normal window: no fault was injected and there is nothing to submit.")
    print(f"\nWindow: {datetime.fromtimestamp(case.start, CST):%Y-%m-%d %H:%M} to {datetime.fromtimestamp(case.end, CST):%Y-%m-%d %H:%M} (UTC+8)")
    print("Components (answer with one of these):", ", ".join(space.components))
    print("Reasons (answer with one of these):", "; ".join(space.reasons))
    if not has_view(con, "log"):
        print("This system has no logs: the logs tool and the log part of overview are empty.")
    print(f"""
Tools, all run as python -m rca tool <name> {case.case_id} ...:
  overview                         business KPIs per minute; trace coverage; RED changes per component
  red [--component C]              rate, errors, duration of every component minute by minute (logs and spans)
  calls                            caller -> callee pairs in the traces: volume and call duration vs normal
  series <component> <pattern>     KPIs of a component whose name contains <pattern>, minute by minute
                                   (an empty pattern "" lists every KPI name of the component)
  logs <component> [--grep TEXT] [--samples N] [--value REGEX]
                                   log lines per minute and sample lines, optionally only those containing TEXT;
                                   with --value, the number REGEX captures in the lines, median and p95 per minute
  baro [--component C] [--top N]   metric series ranked by BARO: change point, then robust score per series
  exclusive                        rises in exclusive time per component, from the traces
  traces                           MicroRank ranking of traced components
  onset <component> [--pattern P]  when that component's series started to deviate, and when the components
                                   calling it (from the traces) did: to check a hypothesis's onset and order
""")
    if protocol == "free":
        print(f"""Submit one answer per failure (add --append for the second and later):
  python -m rca tool --protocol free submit {case.case_id} --time "YYYY-MM-DD HH:MM:SS" --component X --reason "..."
""")
        return
    print(f"""Work by hypotheses. Each one is a candidate cause with what you expect to observe if it is true and if it is false:
  hypothesis {case.case_id} add --component X --reason "..." --if-true "..." --if-false "..."
  hypothesis {case.case_id} test <id> --status supported|refuted|open --evidence "tool, numbers"
  hypothesis {case.case_id} list
Submit one answer per failure (add --append for the second and later). An answer is accepted only when it
matches a supported hypothesis and at least one other hypothesis was refuted:
  python -m rca tool submit {case.case_id} --time "YYYY-MM-DD HH:MM:SS" --component X --reason "..."
""")




def submit(case: Case, answers_dir: Path, time: str, component: str, reason: str, append: bool,
           protocol: str = "hypotheses") -> None:
    """Record an answer to the case, checked against the answer space (and, by default, the hypothesis log)."""
    datetime.strptime(time, TIME_FORMAT)
    systems.get(case.system).check(component, reason)
    refused = protocol == "hypotheses" and hypotheses.check_answer(
        hypotheses.load(answers_dir.parent, case.case_id), component, reason)
    if refused:
        raise SystemExit(f"not recorded: {refused}")
    path = answers_dir / f"{case.case_id}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    answers = json.loads(path.read_text()) if append and path.exists() else []
    answers.append({"time": time, "component": component, "reason": reason})
    path.write_text(json.dumps(answers))
    write_predictions(answers_dir.parent / "predictions.jsonl", {
        p.stem: [Answer(**a) for a in json.loads(p.read_text())] for p in sorted(answers_dir.glob("*.json"))
    })
    print(f"{case.case_id}: {len(answers)} answer(s) recorded")
