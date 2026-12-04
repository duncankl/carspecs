from types import SimpleNamespace

from carspecs import fill


def row(**claims):
    return SimpleNamespace(claims={k: [{"value": v}] for k, v in claims.items()})


def test_coverage_counts_rows_with_any_claim():
    cov = fill.coverage([row(power=100), row(power=110, torque=200), row()])
    assert round(cov["power"], 2) == 0.67
    assert round(cov["torque"], 2) == 0.33
    assert cov["length"] == 0


def test_stop_on_diminishing_returns(monkeypatch):
    monkeypatch.setattr(fill, "ledger", lambda: [{"file": f"f{i}", "filled": 1} for i in range(fill.RECENT)])
    assert "diminishing" in fill.stop_reason(cands=["something"])


def test_no_stop_when_recent_attempts_productive(monkeypatch):
    att = [{"file": f"f{i}", "filled": 0} for i in range(fill.RECENT - 1)] + [{"file": "x", "filled": 25}]
    monkeypatch.setattr(fill, "ledger", lambda: att)
    assert fill.stop_reason(cands=["something"]) is None


def test_stop_when_nothing_left(monkeypatch):
    monkeypatch.setattr(fill, "ledger", lambda: [])
    assert "every generation" in fill.stop_reason(cands=[])
