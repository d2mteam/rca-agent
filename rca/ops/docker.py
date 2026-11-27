"""The docker CLI, limited to the containers of one compose project. The live checks and fixes reach the system
only through `Docker`, so a test can stand in a fake runner."""

import json
import subprocess
from datetime import datetime, timedelta, timezone

from rca.ops.system import Target

CST = timezone(timedelta(hours=8))  # the clock of the store and of every other tool


class DockerError(RuntimeError):
    pass


def cli(args: list[str], timeout: int) -> tuple[int, str, str]:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def clock(iso: str) -> str:
    """A docker timestamp (UTC, RFC 3339 with nanoseconds) on the UTC+8 clock, to the second."""
    try:
        t = datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return iso
    return t.astimezone(CST).strftime("%Y-%m-%d %H:%M:%S")


def now() -> str:
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S")


class Docker:
    def __init__(self, target: Target, run=cli):
        self.target, self._run = target, run

    def attempt(self, *args: str, timeout: int = 120) -> tuple[int, str, str]:
        """Exit code, stdout and stderr of a docker command that may fail (a ping that loses every packet)."""
        return self._run(list(args), timeout)

    def output(self, *args: str, timeout: int = 120) -> tuple[str, str]:
        """stdout and stderr of a docker command that must succeed."""
        code, out, err = self._run(list(args), timeout)
        if code:
            raise DockerError(err.strip() or f"docker {args[0]} exited with {code}")
        return out, err

    def __call__(self, *args: str, timeout: int = 120) -> str:
        return self.output(*args, timeout=timeout)[0].strip()

    def containers(self) -> dict[str, str]:
        """service -> container id, for every service of the system (running or not), the ones beside it left out."""
        out = self("ps", "-a", "--no-trunc", "--filter", f"label=com.docker.compose.project={self.target.project}",
                   "--format", '{{.Label "com.docker.compose.service"}}\t{{.ID}}')
        found = dict(line.split("\t", 1) for line in out.splitlines() if "\t" in line)
        return {s: c for s, c in sorted(found.items()) if s not in self.target.beside}

    def container(self, service: str) -> str:
        found = self.containers()
        if service not in found:
            raise DockerError(f"no service {service!r} in {self.target.system}; its services: "
                              + (", ".join(found) or "none (the system is not up)"))
        return found[service]

    def inspect(self, *ids: str) -> list[dict]:
        return json.loads(self("inspect", *ids))
