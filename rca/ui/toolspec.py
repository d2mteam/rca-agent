"""The project's investigation tools as typed tools, the only abilities an agent run from the UI gets.

Each tool runs the matching `python -m rca tool ...` command and returns what it prints, unchanged. On a case the
agent picks the time range of every call (start, end) and may read any time of that system's data; the case id only
names the system and is filled in from the task, so the agent never types it. When writing a profile, the tools take
one of the healthy windows instead.

A task is a dict:
  mode     "case" (investigate an incident), "profile" (survey healthy windows and write a profile) or "translate"
  system   the system
  case     the case id (mode "case")
  windows  the healthy windows it may use (mode "profile")
  run      the run name the answer goes to (mode "case")
  read     the file read_profile returns, or ""
  write    the file write_profile writes (modes "profile" and "translate")
"""

import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT_LIMIT = 40_000
BATCH_LIMIT = 20

S = {"type": "string"}
I = {"type": "integer"}

# name: (description, properties, required, how to build the arguments after `rca tool`, given the case or window).
# Each description also says what the tool cannot see, so the agent knows where its view ends.
INVESTIGATION = {
    "question": ("The window and the components of the system.", {}, [], lambda a, w: ["question", w]),
    "overview": ("Business KPIs per minute (success rate, mean response time, requests); which components have "
                 "metrics, logs and traces, and which ones the traces do not cover; and every component's RED changes "
                 "(rate, errors, duration per minute, from its logs and spans): rises and drops against the minutes "
                 "before. It shows what changed and when, not which change caused which.",
                 {}, [], lambda a, w: ["overview", w]),
    "red": ("Rate, errors and duration of every component minute by minute, from what it leaves: log lines per log, "
            "lines with an HTTP 5xx status (logs that carry a status), spans, error spans (when the traces record "
            "them) and mean span duration; plus each business entry point's requests, error % and mean response. "
            "Minutes inside a rise or a drop are marked. Components without traces are covered through their logs; "
            "one with neither logs nor spans is not in it (read its metrics with series). Durations written in log "
            "lines are not parsed: use logs with `value`.",
            {"component": S}, [], lambda a, w: ["red", w, *(["--component", a["component"]] if a.get("component") else [])]),
    "calls": ("Caller -> callee pairs seen in the traces: number of calls and mean call duration against the normal "
              "level. Only components that leave spans, or that a span names as its callee, are in it.",
              {}, [], lambda a, w: ["calls", w]),
    "series": ("KPIs of a component whose name contains `pattern`, minute by minute, with their normal mean and std "
               "(an empty pattern lists every KPI name of the component). Raw values: what a KPI measures has to be "
               "read from its name.", {"component": S, "pattern": S},
               ["component", "pattern"], lambda a, w: ["series", w, a["component"], a["pattern"]]),
    "logs": ("Log lines per minute and sample lines of a component, optionally only those containing `grep`. With "
             "`value`, a regular expression whose first group is a number written in the lines (a duration, a size, "
             "a status), it shows that number's median and p95 per minute instead. Samples are a few random lines.",
             {"component": S, "grep": S, "samples": I, "value": S}, ["component"],
             lambda a, w: ["logs", w, a["component"], *(["--grep", a["grep"]] if a.get("grep") else []),
                           *(["--samples", str(a["samples"])] if a.get("samples") else []),
                           *(["--value", a["value"]] if a.get("value") else [])]),
    "baro": ("Metric series of every component ranked by BARO: a change point found over the business KPIs, then each "
             "series scored (x - median) / IQR after it against the minutes before; `component` keeps only its series. "
             "It ranks how far each metric moved, not what caused what: a near-constant series that moves a little "
             "scores very high, a series already abnormal before the range can top it, and logs and traces are not in "
             "it.", {"component": S, "top": I}, [],
             lambda a, w: ["baro", w, *(["--component", a["component"]] if a.get("component") else []),
                           *(["--top", str(a["top"])] if a.get("top") else [])]),
    "exclusive": ("Rises in exclusive time per component (a span's duration minus the spans it calls), from the traces. "
                  "Components without spans are not in it.", {}, [], lambda a, w: ["exclusive", w]),
    "traces": ("MicroRank ranking of traced components: the operations that slow or failed traces have in common. A "
               "component without spans can never appear in it.", {}, [], lambda a, w: ["traces", w]),
    "onset": ("When a component's series started to deviate (its metrics for rises, its RED traffic for rises and "
              "drops), and when the components calling it (from the traces) did. A check of one candidate's timing, "
              "not a detector; callers are known only from the traces.",
              {"component": S, "pattern": S, "top": I}, ["component"],
              lambda a, w: ["onset", w, a["component"], *(["--pattern", a["pattern"]] if a.get("pattern") else []),
                            *(["--top", str(a["top"])] if a.get("top") else [])]),
}
CASE_TOOLS = [name for name in INVESTIGATION if name != "question"]  # a case's question comes in the prompt

RANGE = {
    "start": {"type": "string", "description": "start of the time range to look at, YYYY-MM-DD HH:MM in UTC+8 (the "
                                               "clock of the question and of the data); the hour before it is the "
                                               "normal level"},
    "end": {"type": "string", "description": "end of the time range, YYYY-MM-DD HH:MM in UTC+8"},
}

# On a case, every investigation call says why it is made (the Diagnose and Test steps of SRE troubleshooting: a
# test is chosen to tell candidate causes apart). The tools check only that the fields are filled in.
WHY = {
    "previous": {"type": "string", "description": "what the previous tool result showed about the hypothesis it "
                                                  "tested: supported, ruled out or unclear, and why ('first call' on "
                                                  "the first one)"},
    "hypothesis": {"type": "string", "description": "the candidate cause, or the question, this call tests"},
    "expect": {"type": "string", "description": "what result would support the hypothesis and what result would rule "
                                                "it out"},
}

# The conclusion a case's investigation ends with, before the answer is written.
CONCLUDE = {
    "cause": "what failed, on which component, and from when",
    "chain": "how the cause led to the symptom, step by step with times",
    "evidence": "the tool results and numbers each step rests on",
    "ruled_out": "the other candidate causes you considered, and why each was ruled out",
    "pre_existing": "anomalies already present before the incident, and why they are or are not its cause (if you "
                    "found none, say what you checked)",
    "uncertain": "what the data cannot settle",
}


def missing(fields, args: dict) -> list[str]:
    return [k for k in fields if not str(args.get(k) or "").strip()]


# Tools of the earlier hypothesis protocol, no longer offered; kept so sessions saved with them still display.
HYPOTHESES = {
    "hypothesis_add": lambda a: ["hypothesis", "", "add", "--component", a.get("component", ""), "--reason",
                                 a.get("reason", ""), "--if-true", a.get("if_true", ""), "--if-false", a.get("if_false", "")],
    "hypothesis_test": lambda a: ["hypothesis", "", "test", str(a.get("id", "")), "--status", a.get("status", ""),
                                  "--evidence", a.get("evidence", "")],
    "hypothesis_list": lambda a: ["hypothesis", "", "list"],
    "submit": lambda a: ["submit", "", "--time", a.get("time", ""), "--component", a.get("component", ""), "--reason",
                         a.get("reason", ""), *(["--append"] if a.get("append") else [])],
}

# Every investigation tool can return part of its output, as `| grep`, `| head` and `| tail` did in a shell.
TRIM = {
    "filter": {"type": "string", "description": "keep only the output lines containing this text (case-insensitive)"},
    "head": {"type": "integer", "description": "keep only the first N lines (after filter)"},
    "tail": {"type": "integer", "description": "keep only the last N lines (after filter)"},
}


def trim(text: str, args: dict) -> str:
    lines = text.splitlines()
    if args.get("filter"):
        needle = str(args["filter"]).lower()
        lines = [line for line in lines if needle in line.lower()]
    if args.get("head"):
        lines = lines[: int(args["head"])]
    if args.get("tail"):
        lines = lines[-int(args["tail"]):]
    return "\n".join(lines) if lines else "(no line left after filter/head/tail)"


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def definitions(task: dict) -> list[dict]:
    """Tool definitions ({name, description, input_schema}) for the task."""
    mode, tools = task["mode"], []
    if mode == "case":
        for name in CASE_TOOLS:
            desc, props, req, _ = INVESTIGATION[name]
            tools.append({"name": name, "description": desc,
                          "input_schema": _schema({**WHY, **RANGE, **props, **TRIM}, [*WHY, "start", "end", *req])})
    elif mode == "profile":
        for name, (desc, props, req, _) in INVESTIGATION.items():
            props = {"window": {"type": "string", "enum": task["windows"]}, **props, **TRIM}
            tools.append({"name": name, "description": desc, "input_schema": _schema(props, ["window", *req])})
    if mode in ("case", "profile"):
        # Several tools in one call, as `a; b; c` or a for-loop did in a shell.
        names = [t["name"] for t in tools]
        props = {"calls": {"type": "array", "minItems": 1, "maxItems": BATCH_LIMIT, "items": {
            "type": "object", "properties": {"tool": {"type": "string", "enum": names}}, "required": ["tool"],
            "additionalProperties": True}}}
        note, required = "", ["calls"]
        if mode == "case":
            props = {**WHY, **props} | {k: {**v, "description": v["description"] + "; used by every call that gives none"}
                                        for k, v in RANGE.items()}
            note = (" start and end given here apply to every call that gives none. previous, hypothesis and expect "
                    "are given once, for the whole batch.")
            required = [*WHY, "calls"]
        tools.append({"name": "batch", "description": "Run several of the other tools in one call, one after another, and "
                      "return all their outputs, each under a header. Each call is {\"tool\": name, ...that tool's "
                      "arguments}." + note, "input_schema": _schema(props, required)})
    if mode == "case":
        tools.append({"name": "conclude", "description": "Record the conclusion of the investigation, before writing "
                      "the answer. Every field is required.",
                      "input_schema": _schema({k: {"type": "string", "description": v} for k, v in CONCLUDE.items()},
                                              list(CONCLUDE))})
    if task.get("read"):
        tools.append({"name": "read_profile", "description": "Read the system profile: how this system looks in healthy "
                      "periods." if mode == "case" else "Read the English profile to translate.",
                      "input_schema": _schema({}, [])})
    if mode in ("profile", "translate"):
        tools.append({"name": "write_profile", "description": f"Write the profile (Markdown) to {task['write']}, replacing it.",
                      "input_schema": _schema({"content": S}, ["content"])})
    return tools


def argv(task: dict, name: str, args: dict) -> list[str] | None:
    """The arguments after `python -m rca` for an investigation tool; None for the others."""
    if name not in INVESTIGATION:
        return None
    if task["mode"] == "profile":
        return ["--system", task["system"], "tool", "--protocol", "free", *INVESTIGATION[name][3](args, args.get("window"))]
    return ["tool", "--start", args["start"], "--end", args["end"], *INVESTIGATION[name][3](args, task["case"])]


def _shown(name: str, args: dict) -> str:
    return f"{name}({', '.join(f'{k}={v!r}' for k, v in args.items())})"


def call(task: dict, name: str, args: dict, inside_batch: bool = False) -> tuple[str, bool]:
    """Run one tool; returns its output and whether it failed."""
    allowed = {t["name"] for t in definitions(task)}
    if name not in allowed:
        return f"unknown tool {name!r}", True
    if task["mode"] == "case" and name == "conclude":
        empty = missing(CONCLUDE, args)
        if empty:
            return f"not recorded: fill in {', '.join(empty)}", True
        return "Conclusion recorded. Now write your answer from it.", False
    if task["mode"] == "case" and not inside_batch and (name in INVESTIGATION or name == "batch"):
        empty = missing(WHY, args)
        if empty:
            return (f"not run: say {', '.join(empty)} first. previous: what the last result showed about its "
                    "hypothesis; hypothesis: what this call tests; expect: what result would support it and what "
                    "would rule it out."), True
    if name == "batch":
        calls = args.get("calls") or []
        if not calls or len(calls) > BATCH_LIMIT:
            return f"batch takes 1 to {BATCH_LIMIT} calls", True
        defaults = {k: args[k] for k in RANGE if args.get(k)}
        parts, failed = [], 0
        calls = [{k: v for k, v in c.items() if k not in WHY} for c in calls]
        for c in calls:
            sub = defaults | {k: v for k, v in c.items() if k != "tool"}
            tool = c.get("tool", "")
            output, is_error = ((f"{tool!r} cannot be used inside batch", True) if tool in ("batch", "conclude")
                                else call(task, tool, sub, inside_batch=True))
            failed += is_error
            parts.append(f"=== {_shown(tool, sub)}{' [error]' if is_error else ''} ===\n{output}")
        return "\n\n".join(parts)[:OUTPUT_LIMIT], failed == len(calls)
    if task["mode"] == "profile" and name in INVESTIGATION and args.get("window") not in task["windows"]:
        return f"window must be one of {', '.join(task['windows'])}", True
    if name == "read_profile":
        return Path(task["read"]).read_text(), False
    if name == "write_profile":
        out = Path(task["write"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(args["content"])
        return f"wrote {len(args['content'])} characters to {out}", False
    try:
        result = subprocess.run([sys.executable, "-m", "rca", *argv(task, name, args)], cwd=ROOT, capture_output=True,
                                text=True, timeout=600)
    except KeyError as e:
        return f"missing argument {e}", True
    except subprocess.TimeoutExpired:
        return "the tool took longer than 10 minutes", True
    output = (result.stdout + result.stderr).strip() or "(no output)"
    if name in INVESTIGATION and result.returncode == 0:
        output = trim(output, args)
    return output[:OUTPUT_LIMIT], result.returncode != 0


def ui_call(name: str, args: dict) -> list[dict]:
    """The call as the UI shows rca commands: [{tool, case, argv, args}], argv being what follows the case id;
    `case` holds the window or the time range the call looks at."""
    if name == "batch":
        defaults = {k: args[k] for k in RANGE if args.get(k)}
        return [u for c in args.get("calls") or []
                for u in ui_call(c.get("tool", ""), defaults | {k: v for k, v in c.items() if k != "tool"})]
    try:
        if name in INVESTIGATION:
            built = INVESTIGATION[name][3](args, "")
        elif name in HYPOTHESES:
            built = HYPOTHESES[name](args)
        else:
            return []
    except KeyError:  # a call missing an argument it needs; the tool result says so
        return []
    tool, rest = built[0], built[2:]
    where = args.get("window") or " → ".join(str(args[k]) for k in RANGE if args.get(k))
    return [{"tool": tool, "case": where, "argv": rest, "args": shlex.join(rest)}]
