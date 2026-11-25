"""The baro tool says when BOCPD found no change point, instead of showing the range start as one."""

from datetime import timedelta, timezone

import pytest

pytest.importorskip("baro")

from rca.core import baro, tools  # noqa: E402
from rca.core.store import Store, Window  # noqa: E402

START = 1_615_266_000


def _run(monkeypatch, capsys, detected: bool) -> str:
    monkeypatch.setattr(baro, "rank_series_detail", lambda con, window: (START, detected, []))
    tools.baro_ranking(Store("Bank", timezone(timedelta(hours=8)), None), Window(START, START + 1800), None, 5)
    return capsys.readouterr().out


def test_a_found_change_point_is_shown_as_one(monkeypatch, capsys):
    assert "Change point: 13:00\n" in _run(monkeypatch, capsys, detected=True)


def test_no_change_point_is_not_shown_as_one(monkeypatch, capsys):
    out = _run(monkeypatch, capsys, detected=False)
    assert "Change point: none found inside the range" in out and "Change point: 13:00\n" not in out
