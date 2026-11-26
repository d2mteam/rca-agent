"""The systems OpenRCA scores: answer space, case-id prefix and normal day of each.

This is benchmark knowledge, not data: the core tools never see the answer space. Where a system's dataset and
store live is the ingest adapter's to say (rca.ingest.DIRECTORIES).
"""

from dataclasses import dataclass
from datetime import date

from rca import ingest
from rca.openrca import bank, market, oteldemo, selfrun, telecom


@dataclass(frozen=True)
class System:
    name: str
    components: tuple[str, ...]
    reasons: tuple[str, ...]
    normal_day: date | None  # a day without queries, the fallback reference; None if there is none
    prefix: str = ""  # of its case ids, e.g. bank-001; default: the name in lower case

    @property
    def path(self) -> str:
        """The system's directory under data/openrca/ (queries, records, CSV) and data/parquet/ (store)."""
        return ingest.DIRECTORIES[self.name]

    @property
    def case_prefix(self) -> str:
        return self.prefix or self.name.lower()

    def check(self, component: str, reason: str) -> None:
        if component not in self.components:
            raise SystemExit(f"unknown component {component!r}; choose from {', '.join(self.components)}")
        if reason not in self.reasons:
            raise SystemExit(f"unknown reason {reason!r}; choose from {'; '.join(self.reasons)}")


SYSTEMS = {
    "Bank": System("Bank", bank.COMPONENTS, bank.REASONS, date(2021, 3, 5)),
    "Telecom": System("Telecom", telecom.COMPONENTS, telecom.REASONS, None),
    # Market's two service groups were collected separately, each with its own queries.
    "Market1": System("Market1", market.COMPONENTS, market.REASONS, None, "market1"),
    "Market2": System("Market2", market.COMPONENTS, market.REASONS, None, "market2"),
    # Self-run OpenTelemetry Demo, faults injected through flagd (rca.ingest.oteldemo, rca.openrca.oteldemo).
    "OtelDemo": System("OtelDemo", oteldemo.COMPONENTS, oteldemo.REASONS, None),
    # Systems envs/ runs on this machine, faults injected through docker (rca.ingest.selfrun, rca.openrca.selfrun).
    **{name: System(name, components, selfrun.REASONS, None) for name, components in selfrun.COMPONENTS.items()},
}


def get(name: str) -> System:
    if name not in SYSTEMS:
        raise SystemExit(f"unknown system {name!r}; choose from {', '.join(SYSTEMS)}")
    return SYSTEMS[name]
