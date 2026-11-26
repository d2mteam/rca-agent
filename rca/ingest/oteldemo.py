"""Ingest spec for a self-run OpenTelemetry Demo (Astronomy Shop); the conversion itself is rca.ingest.otlp.

    python -m rca.ingest.otlp OtelDemo <otlp dir> <out dir>
    python -m rca --system OtelDemo prepare

The demo injects its faults through its feature-flag service, so that plane is left out of the telemetry: its own
spans, metrics and logs, the spans and log lines addressed to it, and OpenFeature's feature_flag.* metrics, which
name each flag and the variant it is on. An agent then has the symptoms to go by, not the switch that caused them.
Which faults were injected is not telemetry: rca.openrca.oteldemo turns the injector's labels into cases.
"""

import re
from pathlib import Path

from rca.ingest import otlp
from rca.ingest.otlp import LAYOUT, Writers, attrs, otlp_lines, value  # noqa: F401  (the module's earlier API)

SPEC = otlp.Spec(
    entry="frontend-proxy",
    # The fault-injection plane: the flag service, its UI, the proxy route to it ("flagservice") and OpenFeature's names.
    plane=frozenset({"flagd", "flagd-ui"}),
    plane_names=re.compile(r"(?i)\b(flagd|flagd-ui|flagservice)\b|feature_flag|openfeature"),
    # Metrics of receivers that carry no service.name, by name prefix.
    prefix_owner={"redis.": "valkey-cart", "postgresql.": "astronomy-db", "nginx.": "image-provider",
                  "httpcheck.": "frontend-proxy", "system.": "host", "scrape_": "ad", "up": "ad"},
    db_target={"redis": "valkey-cart", "postgresql": "astronomy-db"},
    skip_containers=frozenset({"portainer"}),
)


def convert_traces(src: Path, w: Writers, run: otlp.Run | None = None):
    otlp.convert_traces(src, w, run or otlp.Run(SPEC))


def convert_metrics(src: Path, w: Writers, run: otlp.Run | None = None):
    otlp.convert_metrics(src, w, run or otlp.Run(SPEC))


def convert_logs(src: Path, w: Writers, run: otlp.Run | None = None):
    otlp.convert_logs(src, w, run or otlp.Run(SPEC))
