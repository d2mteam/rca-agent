"""PreToolUse hook for the shell of a live episode (Claude Code): refuse a command that reaches for the files that set
up the test (this project, the injector, its fault list and its labels) instead of the running system.

The hook reads the tool call as JSON on stdin; exit code 2 refuses it and stderr tells the agent why. The paths to
keep out come in RCA_GUARD_PATHS (separated by os.pathsep). This guards against shortcuts and accidents, not against
an agent set on getting round it: the agent controls docker, which can reach anything on the machine. Every command
it ran is kept with the session for review.
"""

import json
import os
import sys

WORDS = ("inject.py", "faults.json", "labels.jsonl", "episodes.jsonl", "rca-runs", "inject.log", "session.log")


def blocked(command: str, paths: list[str]) -> str | None:
    """What in the command belongs to the test setup, or None."""
    return next((w for w in (*paths, *WORDS) if w and w in command), None)


def main() -> None:
    data = json.load(sys.stdin)
    command = str((data.get("tool_input") or {}).get("command", ""))
    paths = [p for p in os.environ.get("RCA_GUARD_PATHS", "").split(os.pathsep) if p]
    hit = blocked(command, paths)
    if hit:
        print(f"blocked: the command reaches {hit!r}, which belongs to the test that set up this system, not to the "
              "system. Work on the running system: its containers, their logs and state, requests to it.",
              file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
