"""Systems run on this machine (envs/): their telemetry through rca.ingest.otlp, and their injector's labels."""

import json
import runpy
from pathlib import Path

from rca.ingest import SPECS, otlp
from rca.openrca import selfrun

ROOT = Path(__file__).resolve().parents[1]
ID = "a" * 64


def _write(src: Path, signal: str, doc: dict):
    with open(src / f"{signal}.jsonl", "a") as f:
        f.write(json.dumps(doc) + "\n")


def _s(v):
    return {"stringValue": v}


def test_docker_telemetry_is_named_by_compose_service_and_the_rest_left_out(tmp_path):
    src, out = tmp_path / "otlp", tmp_path / "out"
    src.mkdir()
    t = 1_795_643_700 * 10**9
    stats = lambda name: {"resource": {"attributes": [{"key": "container.name", "value": _s(name)}]},
                          "scopeMetrics": [{"metrics": [{"name": "container.cpu.utilization",
                                                         "gauge": {"dataPoints": [{"timeUnixNano": str(t), "asDouble": 3.5}]}}]}]}
    _write(src, "metrics", {"resourceMetrics": [stats("boutique-frontend-1"), stats("portainer"), stats("boutique-otel-collector-1")]})
    line = lambda cid, text: {"resource": {}, "scopeLogs": [{"logRecords": [{"timeUnixNano": str(t), "body": _s(text + "\n"),
        "attributes": [{"key": "log.file.path", "value": _s(f"/var/lib/docker/containers/{cid}/{cid}-json.log")}]}]}]}
    _write(src, "logs", {"resourceLogs": [line(ID, "GET / 200"), line("b" * 64, "someone else")]})
    containers = {ID[:12]: "frontend", "boutique-frontend-1": "frontend",
                  "boutique-otel-collector-1": "otel-collector"}
    dropped = otlp.convert(SPECS["Boutique"], src, out, containers)
    day = next((out / "telemetry").iterdir())
    metrics = (day / "metric/metric_container.csv").read_text().splitlines()[1:]
    assert [m.split(",")[1] for m in metrics] == ["frontend"]  # not portainer, not the collector
    logs = (day / "log/log_service.csv").read_text().splitlines()[1:]
    assert len(logs) == 1 and logs[0].endswith(",frontend,log,GET / 200")
    assert dropped == {"metric points of containers outside the system": 1, "log lines of containers outside the system": 1}


def test_the_injector_and_the_scorer_name_the_same_reasons_and_components():
    inject = runpy.run_path(str(ROOT / "envs/inject.py"))
    assert tuple(inject["REASONS"].values()) == selfrun.REASONS
    for name, system in (("boutique", "Boutique"), ("sockshop", "SockShop")):
        faults = json.loads((ROOT / f"envs/{name}/faults.json").read_text())
        assert {f["fault"] for f in faults} <= set(inject["REASONS"])
        assert {f["component"] for f in faults} <= set(selfrun.COMPONENTS[system])


def test_containers_tsv_maps_ids_and_names(tmp_path):
    p = tmp_path / "containers.tsv"
    p.write_text(f"{ID}\tboutique-frontend-1\tfrontend\n")
    m = otlp.read_containers(p)
    run = otlp.Run(SPECS["Boutique"], m)
    assert run.service_of_container("boutique-frontend-1") == "frontend"
    assert run.service_of_container(f"/var/lib/docker/containers/{ID}/{ID}-json.log") == "frontend"
    assert run.service_of_container("other") is None


def test_a_client_span_names_the_service_it_calls_even_one_without_spans(tmp_path):
    src, out = tmp_path / "otlp", tmp_path / "out"
    src.mkdir()
    t = 1_795_643_700 * 10**9
    span = lambda sid, kind, peer: {"traceId": "t1", "spanId": sid, "name": "x", "kind": kind,
                                    "startTimeUnixNano": str(t), "endTimeUnixNano": str(t + 5_000_000),
                                    "attributes": [{"key": "net.peer.name", "value": _s(peer)}] if peer else []}
    _write(src, "traces", {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": _s("checkoutservice")}]},
        "scopeSpans": [{"spans": [span("a", 3, "paymentservice"), span("b", 3, "otel-collector:4317"), span("c", 2, None)]}]}]})
    otlp.convert(SPECS["Boutique"], src, out)
    day = next((out / "telemetry").iterdir())
    rows = {r.split(",")[2]: r.split(",")[-1] for r in (day / "trace/trace_span.csv").read_text().splitlines()[1:]}
    assert rows == {"a": "paymentservice", "b": "", "c": ""}  # the collector runs beside the system
