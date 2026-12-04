"""`carspecs fill`: bookkeeping for the nightly AI research job.

The AI does the research; this module decides *what* to research and *when to stop*, so
those choices are deterministic and don't cost tokens:

- `fill next`  picks the next generation file to work on, or says to stop.
- `fill done`  records an attempt in data/ai-fill.yaml (one pass per generation, never retried
               automatically) with how many target specs it filled.
- `fill status` prints progress.

Stop rules: every generation has had one attempt, or the last RECENT attempts filled fewer than
MIN_AVG target specs on average (diminishing returns: the remaining cars are poorly documented).
"""
from __future__ import annotations

import datetime as dt
import json

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .model import _plain
from .registry import ROOT, load_registry
from .store import dump, load, load_models, slug

LEDGER = ROOT / "data" / "ai-fill.yaml"

# Specs worth a search: usually on one manufacturer spec sheet or road test.
CORE = [
    "body_style", "doors", "seats", "msrp", "platform_code", "engine_code",
    "power", "power_rpm", "torque", "torque_rpm",
    "length", "width", "height", "wheelbase", "ground_clearance", "curb_weight",
    "fuel_tank", "cargo_volume", "cargo_volume_max", "towing", "payload",
    "tire_size_front", "wheel_diameter", "suspension_front", "suspension_rear",
]
RECENT, MIN_AVG = 10, 2.0
MODERN = 2000          # generations that ended before this go last


def _rows_by_file():
    from .build import load_rows
    out: dict[str, list] = {}
    for r in load_rows():
        out.setdefault(r.file, []).append(r)
    return out


def coverage(rows) -> dict[str, float]:
    """Share of rows with at least one claim for each core spec."""
    n = len(rows) or 1
    return {k: sum(bool(r.claims.get(k)) for r in rows) / n for k in CORE}


def ledger() -> list[dict]:
    doc = load(LEDGER) if LEDGER.exists() else None
    return _plain((doc or {}).get("attempts") or [])


def _order(models: dict):
    pos = {}
    for i, (mk, mods) in enumerate((m, x) for m, xs in models.items() for x in (xs or {})):
        pos[(slug(mk), slug(mods))] = i
    return pos


def candidates():
    """Generation files not yet attempted that are missing at least one core spec, best first."""
    done = {a["file"] for a in ledger()}
    pos = _order(_plain(load_models()))
    rows = _rows_by_file()
    out = []
    for rel, rs in rows.items():
        if rel in done or rel.endswith("unassigned.yaml"):
            continue
        cov = coverage(rs)
        missing = [k for k, c in cov.items() if c < 1]
        if not missing:
            continue
        g = rs[0].generation or {}
        y0, y1 = (g.get("years") or [None, None]) + [None] * (2 - len(g.get("years") or []))
        parts = rel.split("/")
        key = (y1 is not None and y1 < MODERN, pos.get((parts[2], parts[3]), 9999), -(y0 or 0))
        out.append((key, rel, rs, cov, missing))
    out.sort(key=lambda t: t[0])
    return out


def stop_reason(cands=None) -> str | None:
    att = ledger()
    recent = att[-RECENT:]
    if len(recent) == RECENT and sum(a.get("filled", 0) for a in recent) / RECENT < MIN_AVG:
        return (f"diminishing returns: the last {RECENT} generations averaged under {MIN_AVG:g} "
                "specs filled each")
    if not (cands if cands is not None else candidates()):
        return "every generation has had its one research pass"
    return None


def next_item() -> dict:
    cands = candidates()
    why = stop_reason(cands)
    if why:
        return {"stop": True, "reason": why}
    _, rel, rs, cov, missing = cands[0]
    g = rs[0].generation or {}
    variants = sorted({(r.year, r.label) for r in rs})
    yrs = sorted({y for y, _ in variants})
    return {
        "stop": False, "remaining": len(cands), "file": rel,
        "make": rs[0].make, "model": rs[0].model,
        "generation": {k: g.get(k) for k in ("number", "code", "years")},
        "model_years": [yrs[0], yrs[-1]], "rows": len(rs),
        "powertrains": sorted({lbl for _, lbl in variants}),
        "missing": {k: f"{round(c * 100)}% filled" for k, c in cov.items() if c < 1},
    }


def _base_rows(rel: str, ref: str):
    from .build import canonicalize
    from .model import flatten
    from .quotes import _load_at
    doc = _load_at(ref, rel)
    if not doc:
        return []
    reg = load_registry()
    rows = list(flatten(doc, rel))
    for r in rows:
        canonicalize(r, reg)
    return rows


def record(rel: str, not_found: list[str], note: str | None, base_ref: str = "origin/main") -> dict:
    """Log one attempt. `filled` = core specs that went from incomplete to complete coverage."""
    rows = _rows_by_file().get(rel)
    if rows is None:
        raise SystemExit(f"no rows for {rel}")
    after = coverage(rows)
    base = _base_rows(rel, base_ref)
    before = coverage(base) if base else {}
    filled = sum(1 for k, c in after.items() if c > before.get(k, 0))
    entry = CommentedMap()
    entry["file"] = rel
    entry["date"] = dt.date.today().isoformat()
    entry["filled"] = filled
    nf = CommentedSeq(sorted(set(not_found)))
    nf.fa.set_flow_style()
    entry["not_found"] = nf
    if note:
        entry["note"] = note[:300]
    doc = load(LEDGER) if LEDGER.exists() else None
    doc = doc if doc is not None else CommentedMap()
    if doc.get("attempts") is None:
        doc["attempts"] = CommentedSeq()
    doc["attempts"].append(entry)
    dump(doc, LEDGER)
    return {"file": rel, "filled": filled, "stop_reason_now": stop_reason()}


def status() -> dict:
    att = ledger()
    cands = candidates()
    recent = att[-RECENT:]
    return {"attempted": len(att), "remaining": len(cands),
            "recent_avg_filled": round(sum(a.get("filled", 0) for a in recent) / len(recent), 1) if recent else None,
            "stop": stop_reason(cands)}


def run(action: str, file: str | None = None, not_found: str = "", note: str | None = None,
        base: str = "origin/main") -> int:
    if action == "next":
        print(json.dumps(next_item(), indent=2))
    elif action == "done":
        if not file:
            raise SystemExit("fill done needs FILE")
        nf = [s.strip() for s in not_found.split(",") if s.strip()]
        print(json.dumps(record(file, nf, note, base), indent=2))
    else:
        print(json.dumps(status(), indent=2))
    return 0
