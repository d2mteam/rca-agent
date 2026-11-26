"""Ingest specs for the systems run on this machine by envs/ (Online Boutique, Sock Shop); conversion is rca.ingest.otlp.

Their faults are injected from outside, through docker (envs/inject.py), so there is no injection plane in the
telemetry to leave out. Container stats and container log files name containers; envs/<system>/env.sh writes
containers.tsv, which maps them to compose services.
"""

import re

from rca.ingest import otlp

# Run beside each system, not part of it: the collector (envs/collector.compose.yaml) and the load generator,
# which stands for the users (an operator has no telemetry from the users' side).
BESIDE = frozenset({"otel-collector"})

SPECS = {
    # Google's Online Boutique: frontend receives every user request.
    "Boutique": otlp.Spec(entry="frontend", outside=BESIDE | {"loadgenerator"}),
    # Weaveworks' Sock Shop: front-end receives every user request (through edge-router). It leaves no spans; its
    # request log (Express/morgan "dev" format: `GET /login 200 22.695 ms - 13`) gives the entry's requests.
    "SockShop": otlp.Spec(entry="front-end", outside=BESIDE | {"user-sim"},
                          entry_log=re.compile(r"^[A-Z]+ \S+ (?P<status>\d{3}) (?P<ms>[\d.]+) ms")),
}
