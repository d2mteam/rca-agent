import json

import pytest

from rca.ops import grade, system
from rca.ops.docker import Docker, DockerError

T = system.Target(name="shop", system="Boutique", project="shop", url="http://localhost:1",
                  beside=frozenset({"otel-collector", "loadgenerator"}))


def info(cid, service, status="running", nano=0):
    return {"Id": cid, "Config": {"Labels": {"com.docker.compose.service": service}}, "RestartCount": 0,
            "State": {"Status": status, "StartedAt": "2026-11-26T10:00:00.123456789Z"},
            "HostConfig": {"NanoCpus": nano, "Memory": 0}}


class Fake:
    """A docker CLI answering from canned replies; records every call."""

    def __init__(self, infos, replies=None):
        self.infos = {i["Id"]: i for i in infos}
        self.replies = replies or {}
        self.calls = []

    def __call__(self, args, timeout):
        self.calls.append(args)
        if args[0] == "ps":
            rows = [f"{i['Config']['Labels']['com.docker.compose.service']}\t{cid}" for cid, i in self.infos.items()]
            return 0, "\n".join(rows), ""
        if args[0] == "inspect":
            return 0, json.dumps([self.infos[c] for c in args[1:]]), ""
        return self.replies.get(args[0], (0, "", ""))


def docker(*infos, **replies):
    return Docker(T, run=Fake(infos, replies))


def test_env_conf_is_read_as_the_shell_would(tmp_path):
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "env.conf").write_text(
        'SYSTEM=Boutique   # a comment\nPROJECT=shop\nURL="http://localhost:${SHOP_PORT:-8090}"\nRAM="3 GB"\n')
    t = system.load("shop", envs=tmp_path)
    assert (t.system, t.project, t.url) == ("Boutique", "shop", "http://localhost:8090")
    assert {"otel-collector", "loadgenerator"} <= t.beside
    for name in ("boutique", "sockshop"):  # the systems in the repository load
        assert system.load(name).project == name


def test_services_beside_the_system_are_left_out():
    d = docker(info("a1", "frontend"), info("c1", "otel-collector"), info("l1", "loadgenerator"))
    assert d.containers() == {"frontend": "a1"}
    with pytest.raises(DockerError, match="no service 'otel-collector'"):
        d.container("otel-collector")


@pytest.mark.parametrize("fault,container,tc,present", [
    ("stop", info("x", "cart", status="exited"), "", True),
    ("stop", info("x", "cart"), "", False),
    ("pause", info("x", "cart", status="paused"), "", True),
    ("pause", info("x", "cart"), "", False),
    ("cpu", info("x", "cart", nano=100_000_000), "", True),
    ("cpu", info("x", "cart", nano=0), "", False),
    ("cpu", info("x", "cart", nano=2_000_000_000), "", False),
    ("delay", info("x", "cart"), "qdisc netem 8001: root delay 300ms", True),
    ("loss", info("x", "cart"), "qdisc noqueue 0: root", False),
])
def test_fault_present_reads_the_container(fault, container, tc, present):
    d = docker(container, run=(0, tc, ""))
    assert grade.fault_present(d, {"fault": fault, "component": "cart", "cpus": 0.1}) is present


def test_recovery_against_the_level_before_the_fault():
    before = grade.http_stats([("200", 0.10)] * 20)
    assert grade.recovered(before, grade.http_stats([("200", 0.12)] * 20))
    assert not grade.recovered(before, grade.http_stats([("200", 0.10)] * 15 + [("500", 0.10)] * 5))
    assert not grade.recovered(before, grade.http_stats([("200", 0.40)] * 20))


def test_http_stats_percentiles():
    s = grade.http_stats([("200", t / 10) for t in range(1, 11)] + [("timeout", 10.0)])
    assert (s["requests"], s["ok"], s["p50"], s["max"]) == (11, 10, 0.6, 10.0)


def test_the_grade_lists_the_shell_commands():
    events = [{"kind": "tool_call", "id": "1", "name": "Bash", "command": "docker ps"},
              {"kind": "tool_result", "id": "1", "output": "..."},
              {"kind": "tool_call", "id": "2", "name": "Bash", "command": "docker restart boutique-cartservice-1"}]
    result = grade.grade({"fault": "stop", "component": "cartservice", "reason": "service down"}, events,
                         grade.http_stats([("200", 0.1)]), grade.http_stats([("200", 0.1)]), present=False)
    assert result["commands"] == ["docker ps", "docker restart boutique-cartservice-1"]
    assert (result["fault_cleared"], result["recovered"]) == (True, True)


def test_the_guard_keeps_the_shell_off_the_test_setup():
    from rca.ops import guard
    paths = ["/repo", "/runs"]
    for command in ("cat /repo/envs/boutique/faults.json", "ls /runs/boutique", "grep -r cart ../rca-runs",
                    "python3 envs/inject.py --off", "tail episodes.jsonl"):
        assert guard.blocked(command, paths), command
    for command in ("docker ps", "docker logs --tail 50 boutique-cartservice-1", "curl -s localhost:8090/cart",
                    "docker restart boutique-shippingservice-1"):
        assert guard.blocked(command, paths) is None, command


def test_a_live_run_gets_a_shell_and_the_guard():
    from rca.ops.episode import prompt
    from rca.ui.agents import Run
    task = {"mode": "live", "system": "Boutique", "env": "boutique", "run": "r", "workdir": "/tmp/w", "guard": ["/runs"]}
    run = Run("claude_code", task, "p", lambda e: None, lambda s: None)
    command, env = run.command({"claude_code_model": "sonnet", "claude_code_use_provider": False, "model": "",
                                "claude_code_effort": "", "provider": "anthropic", "base_url": "", "auth": "api_key",
                                "api_key": ""})
    assert command[command.index("--tools") + 1] == "Bash" and "--mcp-config" not in command
    assert "rca/ops/guard.py" in command[command.index("--settings") + 1]
    assert env["RCA_GUARD_PATHS"].endswith("/runs")
    text = prompt(system.load("boutique"), "en")
    assert "`boutique`" in text and "http://localhost:8090" in text and "Users report problems" in text
