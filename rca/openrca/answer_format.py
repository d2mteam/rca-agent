"""Turn the agent's own answer into the answer format of the benchmark that scores it: OpenRCA's time, component and
reason.

The agent investigates without knowing this format. Once it has answered in its own words, it is asked in the same
session to restate that answer in the format; this module writes the request, reads the reply and checks its form:
the names are in the system's lists and the time is readable. It never judges the content.
"""

import json
import re
from datetime import datetime

from rca.openrca import systems
from rca.openrca.scoring import TIME_FORMAT, Answer


def request(system: str, open_count: bool = False) -> str:
    """open_count: the question did not say how many failures there were, so any number (none included) is fine."""
    space = systems.get(system)
    each = ("with one object per incident you found, and an empty list if you found none" if open_count
            else "with one object per failure the question asks about")
    return ("Your investigation is over; do not call any more tools. Restate your answer for scoring as JSON:\n"
            '{"answers": [{"time": "YYYY-MM-DD HH:MM:SS", "component": "...", "reason": "..."}]}\n'
            f"{each}. component must be one of: "
            + ", ".join(space.components) + ". reason must be one of: " + "; ".join(space.reasons) + ". "
            "Pick the ones closest to what you concluded, and fill every field even if the question asks only some.")


def correction(problems: list[str]) -> str:
    return "That reply cannot be scored: " + "; ".join(problems) + ". Reply with the corrected JSON."


def parse(text: str, system: str, open_count: bool = False) -> tuple[list[Answer], list[str]]:
    """The answers in a reply and what is wrong with their form (empty when every answer can be scored)."""
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    raw = fenced.group(1) if fenced else (m.group(0) if (m := re.search(r"\{.*\}", text, re.S)) else None)
    if raw is None:
        return [], ["no JSON object in the reply"]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return [], [f"the JSON does not parse ({e})"]
    items = data.get("answers") if isinstance(data, dict) else None
    if not isinstance(items, list) or (not items and not open_count):
        return [], ['expected {"answers": [...]} with at least one answer']
    space, answers, problems = systems.get(system), [], []
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            problems.append(f"answer {i} is not an object")
            continue
        time, component, reason = (str(item.get(k, "")).strip() for k in ("time", "component", "reason"))
        try:
            datetime.strptime(time, TIME_FORMAT)
        except ValueError:
            problems.append(f"answer {i}: time {time!r} is not YYYY-MM-DD HH:MM:SS")
        if component not in space.components:
            problems.append(f"answer {i}: component {component!r} is not in the list")
        if reason not in space.reasons:
            problems.append(f"answer {i}: reason {reason!r} is not in the list")
        answers.append(Answer(time, component, reason))
    return answers, problems


def scorable(answers: list[Answer]) -> list[Answer]:
    """The answers the scorer can read: those with a readable time (a name outside the lists just scores wrong)."""
    out = []
    for a in answers:
        try:
            datetime.strptime(a.time, TIME_FORMAT)
            out.append(a)
        except ValueError:
            pass
    return out
