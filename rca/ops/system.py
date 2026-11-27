"""A self-run test system as the live tools see it: its compose project, where it serves users, and which services
run beside it (left out of every check and every change)."""

import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from rca.ingest.selfrun import SPECS

ENVS = Path(__file__).resolve().parents[2] / "envs"


@dataclass(frozen=True)
class Target:
    name: str             # the directory under envs/: boutique, sockshop
    system: str           # the system's name in the store: Boutique, SockShop
    project: str          # the docker compose project
    url: str              # where the system serves its users
    beside: frozenset     # services run beside the system: its collector, its load generator


def load(name: str, envs: Path = ENVS) -> Target:
    """The system described by envs/<name>/env.conf."""
    conf = envs / name / "env.conf"
    if not conf.is_file():
        found = sorted(p.parent.name for p in envs.glob("*/env.conf"))
        raise ValueError(f"no system {name!r}; systems: {', '.join(found)}")
    values = {}
    for line in conf.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = shlex.split(value)[0] if value.strip() else ""
    # ${VAR:-default}, as the shell would read it
    url = re.sub(r"\$\{(\w+):-([^}]*)\}", lambda m: os.environ.get(m[1], m[2]), values["URL"])
    system = values["SYSTEM"]
    if system not in SPECS:
        raise ValueError(f"{conf}: no ingest spec for {system!r}")
    return Target(name=name, system=system, project=values["PROJECT"], url=url, beside=frozenset(SPECS[system].outside))
