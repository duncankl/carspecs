"""Build dist/carspecs.sqlite and the website's JSON files from the YAML data."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path
from collections import defaultdict

from .model import (Row, _plain, claim_tier, flatten, is_trusted, resolve,
                    sort_claims, superseded, values_disagree)
from .registry import ROOT, Registry, load_registry
from .store import load, load_fast, load_models, load_sources, slug, vehicle_files

DIST = Path(os.environ.get("CARSPECS_DIST") or ROOT / "dist")
SITE_DATA = Path(os.environ.get("CARSPECS_SITE_DATA") or ROOT / "site" / "data")
MOCK = os.environ.get("CARSPECS_MOCK") == "1"


def canonicalize(row: Row, reg: Registry) -> None:
    """Convert any claim entered with an explicit `unit` to the spec's canonical unit."""
    for key, claims in row.claims.items():
        for c in claims:
            if c.get("unit") and key in reg.specs:
                for f in ("value", "value_max"):
                    if c.get(f) is not None:
                        c[f] = reg.to_canonical(key, c[f], c["unit"])
                del c["unit"]


def load_rows() -> list[Row]:
    reg = load_registry()
    rows = []
    for path in vehicle_files():
        doc = load_fast(path)
        if doc:
            for row in flatten(doc, str(path.relative_to(ROOT))):
                canonicalize(row, reg)
                rows.append(row)
    rows.sort(key=lambda r: (r.make, r.model, r.year, r.trim or "", r.label))
    return rows


def repo_name() -> str | None:
    """owner/name of the GitHub repo, for the site's request/report links."""
    if os.environ.get("GITHUB_REPOSITORY"):
        return os.environ["GITHUB_REPOSITORY"]
    import re
    import subprocess
    r = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True)
    m = re.search(r"github\.com[:/]([^/]+/[^/.]+?)(?:\.git)?/?$", r.stdout.strip())
    return m.group(1) if m else None


def build(quiet: bool = False) -> dict:
    reg = load_registry()
    sources = _plain(load_sources())
    sources["derived"] = {"title": "Calculated from other values", "tier": "derived"}
    models = _plain(load_models())
    rows = load_rows()

    DIST.mkdir(exist_ok=True)
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    db_path = DIST / "carspecs.sqlite"
    if db_path.exists():
        db_path.unlink()
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA_SQL)
    db.executemany("INSERT INTO specs VALUES (?,?,?,?,?,?)", [
        (k, s["label"], s["group"], s["type"], s.get("unit"), json.dumps(s.get("values")))
        for k, s in reg.specs.items()])
    db.executemany("INSERT INTO sources VALUES (?,?,?,?,?,?,?)", [
        (sid, s.get("title"), s.get("publisher"), s.get("url"), s.get("ref_url"), s.get("tier"),
         str(s.get("accessed") or s.get("date") or "")) for sid, s in sources.items()])

    site_rows = []
    claims_by_model: dict[str, dict] = defaultdict(dict)
    for row in rows:
        prim = resolve(row, reg, sources)
        trusted = resolve(row, reg, sources, trusted_only=True)
        model_slug = f"{slug(row.make)}-{slug(row.model)}"
        gen = row.generation
        sr = {
            "id": row.id, "make": row.make, "model": row.model, "year": row.year,
            "gen": gen.get("number"), "gen_code": gen.get("code"),
            "gen_years": gen.get("years"), "trim": row.trim, "variant": row.label,
            "m": model_slug, "v": {}, "t": {}, "x": [], "u": {}, "a": [],
        }
        db.execute("INSERT INTO vehicles VALUES (?,?,?,?,?,?,?,?,?,?)", (
            row.id, row.make, row.model, row.year, gen.get("number"), gen.get("code"),
            row.trim, row.variant_id, row.label, row.file))
        detail = {}
        all_claims = {k: sort_claims(cs, reg, sources) for k, cs in row.claims.items() if k in reg.specs}
        for k, c in prim.items():
            if reg.specs[k].get("derived"):
                all_claims[k] = [c]
        for key, cs in all_claims.items():
            spec = reg.specs[key]
            p = prim.get(key)
            if p is None:
                continue
            sup = superseded(cs, reg, sources)
            live = [c for i, c in enumerate(cs) if i not in sup]
            sr["v"][key] = [p["value"], p["value_max"]] if p.get("value_max") is not None else p["value"]
            sr["t"][key] = reg.tier_rank(claim_tier(p, sources))
            if p.get("added_by") == "ai":
                sr["a"].append(key)
            if values_disagree(spec, live):
                sr["x"].append(key)
            tp = trusted.get(key)
            if tp is None or tp.get("value") != p.get("value"):
                sr["u"][key] = None if tp is None else tp["value"]
            detail[key] = []
            for i, c in enumerate(cs):
                tier = claim_tier(c, sources)
                d = {k: c.get(k) for k in ("value", "value_max", "raw", "source", "ref", "added_by", "note", "level")
                     if c.get(k) is not None}
                d["tier"] = tier
                if i in sup:
                    d["superseded"] = True
                if c is p:
                    d["primary"] = True
                detail[key].append(d)
                val = c.get("value")
                db.execute("INSERT INTO claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                    row.id, key,
                    val if isinstance(val, (int, float)) and not isinstance(val, bool) else None,
                    c.get("value_max"),
                    json.dumps(val) if isinstance(val, list) else (str(val) if not isinstance(val, (int, float)) or isinstance(val, bool) else None),
                    c.get("raw"), c.get("source"), str(c.get("ref") or "") or None, tier,
                    c.get("added_by"), c.get("level"), c.get("note"), 1 if c is p else 0))
        if not sr["u"]:
            del sr["u"]
        for k in ("x", "a"):
            if not sr[k]:
                del sr[k]
        site_rows.append(sr)
        claims_by_model[model_slug][row.id] = detail

    db.executescript(VIEW_SQL)
    db.commit()
    db.close()

    def write(name, obj):
        with open(SITE_DATA / name, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))

    (SITE_DATA / "claims").mkdir(exist_ok=True)
    for old in (SITE_DATA / "claims").glob("*.json"):
        old.unlink()
    for m, d in claims_by_model.items():
        write(f"claims/{m}.json", d)
    write("vehicles.json", site_rows)
    write("sources.json", sources)
    write("specs.json", {
        "tiers": reg.raw["tiers"], "groups": [
            {"key": g["key"], "label": g["label"], "specs": [reg.specs[s["key"]] for s in g["specs"]]}
            for g in reg.groups],
        "units": reg.raw["units"]})
    write("models.json", models)
    write("meta.json", {"mock": MOCK, "repo": repo_name()})
    shutil.copy(db_path, SITE_DATA / "carspecs.sqlite")   # downloadable from the site
    stats = {"rows": len(site_rows), "models": len(claims_by_model),
             "claims": sum(len(cs) for r in rows for cs in r.claims.values())}
    if not quiet:
        print(f"built {stats['rows']} rows, {stats['models']} models, {stats['claims']} claims")
        print(f"  {db_path}\n  {SITE_DATA}/")
    return stats


SCHEMA_SQL = """
CREATE TABLE specs (key TEXT PRIMARY KEY, label TEXT, grp TEXT, type TEXT, unit TEXT, enum_values TEXT);
CREATE TABLE sources (id TEXT PRIMARY KEY, title TEXT, publisher TEXT, url TEXT, ref_url TEXT, tier TEXT, accessed TEXT);
CREATE TABLE vehicles (id TEXT PRIMARY KEY, make TEXT, model TEXT, year INTEGER, generation INTEGER,
                       gen_code TEXT, trim TEXT, variant_id TEXT, variant TEXT, file TEXT);
CREATE TABLE claims (vehicle_id TEXT REFERENCES vehicles(id), spec TEXT REFERENCES specs(key),
                     num REAL, num_max REAL, text TEXT, raw TEXT, source TEXT REFERENCES sources(id), ref TEXT,
                     tier TEXT, added_by TEXT, level TEXT, note TEXT, is_primary INTEGER);
CREATE INDEX claims_vehicle ON claims(vehicle_id);
CREATE INDEX claims_spec ON claims(spec, is_primary);
"""

VIEW_SQL = """
CREATE VIEW primary_values AS
SELECT v.*, c.spec, COALESCE(c.num, c.text) AS value, c.num_max, c.tier, c.source
FROM vehicles v JOIN claims c ON c.vehicle_id = v.id AND c.is_primary = 1;
"""
