"""`carspecs add`: deterministic import of a make/model from EPA + NHTSA.

Safe to re-run. Only claims this importer wrote earlier (added_by: importer, same source)
are replaced; anything added by a user or the AI step is left alone.
"""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .importers import epa, nhtsa
from .model import _plain
from .registry import ROOT
from .store import (MODELS_FILE, SOURCES_FILE, VEHICLES, dump, load, load_models,
                    load_sources, make_claim, model_info, slug)

SOURCES = {
    epa.SOURCE_ID: {
        "title": "EPA/DOE fuel economy data (fueleconomy.gov)",
        "publisher": "US EPA and US Department of Energy",
        "url": "https://www.fueleconomy.gov/feg/download.shtml",
        "ref_url": "https://www.fueleconomy.gov/feg/noframes/{ref}.shtml",
        "tier": "government",
        "notes": "MPG uses EPA's current (2008+) test method; EPA re-rated older years, so they "
                 "differ from window stickers of the time.",
    },
    nhtsa.SOURCE_ID: {
        "title": "NHTSA 5-Star Safety Ratings",
        "publisher": "US National Highway Traffic Safety Administration",
        "url": "https://www.nhtsa.gov/ratings",
        "ref_url": "https://api.nhtsa.gov/SafetyRatings/VehicleId/{ref}",
        "tier": "government",
    },
}


def ensure_sources():
    data = load(SOURCES_FILE) if SOURCES_FILE.exists() else CommentedMap()
    data = data or CommentedMap()
    today = dt.date.today().isoformat()
    for sid, s in SOURCES.items():
        entry = data.get(sid) or CommentedMap()
        for k, v in s.items():
            entry[k] = v
        entry["accessed"] = today
        data[sid] = entry
    dump(data, SOURCES_FILE)


def generation_for(info: dict, year: int) -> dict | None:
    for g in info.get("generations") or []:
        lo, hi = g["years"][0], g["years"][1] or 9999
        if lo <= year <= hi:
            return g
    return None


def file_for(info: dict, gen: dict | None) -> Path:
    d = VEHICLES / slug(info["make"]) / slug(info["model"])
    if gen is None:
        return d / "unassigned.yaml"
    hi = gen["years"][1] or "present"
    return d / f"gen{gen['number']}-{gen['years'][0]}-{hi}.yaml"


def new_doc(info: dict, gen: dict | None) -> CommentedMap:
    doc = CommentedMap()
    doc["make"] = info["make"]
    doc["model"] = info["model"]
    doc["region"] = "US"
    if gen:
        g = CommentedMap()
        g["number"] = gen["number"]
        if gen.get("code"):
            g["code"] = gen["code"]
        yrs = CommentedSeq(list(gen["years"]))
        yrs.fa.set_flow_style()
        g["years"] = yrs
        g.fa.set_flow_style()
        doc["generation"] = g
    doc["specs"] = CommentedMap()
    doc["year_specs"] = CommentedMap()
    doc["trims"] = CommentedSeq()
    doc["variants"] = CommentedSeq()
    return doc


def _replace_importer_claims(specs: CommentedMap, source: str, new: dict[str, tuple], ref: str):
    for key in list(specs.keys()):
        claims = specs[key]
        if isinstance(claims, list):
            keep = [c for c in claims if not (c.get("source") == source and c.get("added_by") == "importer")]
            if len(keep) != len(claims):
                claims.clear()
                claims.extend(keep)
            if not claims:
                del specs[key]
    for key, (value, raw) in new.items():
        claims = specs.get(key)
        if claims is None:
            claims = CommentedSeq()
            specs[key] = claims
        claims.insert(0, make_claim(value=value, raw=raw, source=source, ref=ref, added_by="importer"))


def add_model(make: str, model: str, refresh: bool = False, skip_nhtsa: bool = False, log=print) -> dict:
    models = _plain(load_models())
    info = model_info(models, make, model)
    if not info.get("generations"):
        log(f"note: no generations for {info['make']} {info['model']} in {MODELS_FILE.relative_to(ROOT)}; "
            "everything goes to unassigned.yaml")
    ensure_sources()

    log("loading EPA data…")
    rows = epa.select(epa.load_rows(refresh), info["make"], info["model"], info.get("epa_base_model"))
    if not rows:
        raise SystemExit(f"EPA has no records for {make} {model}. Check spelling, or set epa_base_model in models.yaml.")
    log(f"EPA: {len(rows)} records, {min(int(r['year']) for r in rows)}–{max(int(r['year']) for r in rows)}")
    variants = [epa.variant_from_row(r, info.get("two_wheel_drive")) for r in rows]

    nhtsa_by_year = {}
    if not skip_nhtsa:
        years = sorted({v["year"] for v in variants})
        log(f"loading NHTSA ratings for {len(years)} model years…")
        nmodel = info.get("nhtsa_model") or info["model"]

        def one(y):
            try:
                return y, nhtsa.ratings_for_year(info["make"], nmodel, y, refresh), None
            except Exception as e:  # noqa: BLE001
                return y, None, e

        # A few years at a time: each year is several API calls, and doing them one by one is slow.
        with ThreadPoolExecutor(max_workers=6) as pool:
            for y, entries, err in pool.map(one, years):
                if err is not None:
                    log(f"  NHTSA {y}: failed ({err}); skipped")
                    continue
                nhtsa_by_year[y] = entries
                log(f"  NHTSA {y}: {sum(1 for e in entries if e['claims'])} rated vehicle(s)")

    # Load existing files for this model and index variants by id
    model_dir = VEHICLES / slug(info["make"]) / slug(info["model"])
    docs: dict[Path, CommentedMap] = {}
    where: dict[str, Path] = {}
    for p in sorted(model_dir.glob("*.yaml")) if model_dir.exists() else []:
        docs[p] = load(p)
        for v in docs[p].get("variants") or []:
            where[str(v["id"])] = p

    stats = {"new": 0, "updated": 0, "moved": 0, "nhtsa": 0}
    for nv in variants:
        gen = generation_for(info, nv["year"])
        target = file_for(info, gen)
        if target not in docs:
            docs[target] = new_doc(info, gen)
        existing = None
        old = where.get(nv["id"])
        if old is not None:
            seq = docs[old]["variants"]
            idx = next(i for i, v in enumerate(seq) if str(v["id"]) == nv["id"])
            existing = seq[idx]
            if old != target:
                del seq[idx]
                docs[target]["variants"].append(existing)
                stats["moved"] += 1
            else:
                stats["updated"] += 1
        else:
            existing = CommentedMap()
            existing["id"] = nv["id"]
            existing["year"] = nv["year"]
            docs[target]["variants"].append(existing)
            stats["new"] += 1
        existing["label"] = nv["label"]
        existing["epa_notes"] = nv["epa_notes"]
        if "specs" not in existing or existing["specs"] is None:
            existing["specs"] = CommentedMap()
        specs = existing["specs"]
        _replace_importer_claims(specs, epa.SOURCE_ID, nv["claims"], nv["ref"])

        drive = nv["claims"].get("drive", (None,))[0]
        entry = nhtsa.match(nhtsa_by_year.get(nv["year"], []), drive)
        _replace_importer_claims(specs, nhtsa.SOURCE_ID, entry["claims"] if entry else {},
                                 entry["id"] if entry else "")
        if entry:
            stats["nhtsa"] += 1
        # tidy key order: registry order is nice but not required; keep spec keys sorted
        # by insertion (importer specs first)

    for p, doc in docs.items():
        doc["variants"].sort(key=lambda v: (int(v["year"]), str(v.get("label", "")), str(v["id"])))
        if not doc["variants"] and not doc.get("specs") and not doc.get("trims"):
            if p.exists():
                p.unlink()
            continue
        dump(doc, p)
    log(f"variants: {stats['new']} new, {stats['updated']} updated, {stats['moved']} moved between files; "
        f"{stats['nhtsa']} matched NHTSA ratings")
    for p in sorted(docs):
        if p.exists():
            log(f"  {p.relative_to(ROOT)}  ({len(docs[p]['variants'])} variants)")
    return stats
