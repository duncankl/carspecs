"""Check every data file against the spec registry and the sources list."""
from __future__ import annotations

from pathlib import Path

from .model import LEVELS, _plain, flatten
from .registry import NUMERIC_TYPES, ROOT, Registry, UnitError, load_registry
from .store import load_fast, load_sources, vehicle_files


def check_claim(reg: Registry, sources: dict, key: str, c, where: str) -> list[str]:
    errs = []
    if key not in reg.specs:
        return [f"{where}: unknown spec '{key}'"]
    spec = reg.specs[key]
    if not isinstance(c, dict):
        return [f"{where}: claim must be a mapping, got {c!r}"]
    for k in c:
        if k not in ("value", "value_max", "unit", "raw", "source", "ref", "tier", "added_by", "note"):
            errs.append(f"{where}: unknown claim field '{k}'")
    if spec.get("derived"):
        errs.append(f"{where}: '{key}' is calculated by the build; do not enter it")
    v = c.get("value")
    if v is None:
        errs.append(f"{where}: missing value")
        return errs
    t = spec["type"]
    if c.get("unit"):
        try:
            reg.convert(1.0, reg.resolve_unit(c["unit"]), spec["unit"])
        except (UnitError, KeyError, TypeError) as e:
            errs.append(f"{where}: bad unit: {e}")
    if t in NUMERIC_TYPES:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            errs.append(f"{where}: expected a number, got {v!r}")
        else:
            if t == "integer" and float(v) != int(v):
                errs.append(f"{where}: expected a whole number, got {v!r}")
            num = v
            if c.get("unit"):
                try:
                    num = reg.to_canonical(key, v, c["unit"])
                except Exception:
                    pass
            lo, hi = spec.get("min"), spec.get("max")
            if lo is not None and num < lo or hi is not None and num > hi:
                errs.append(f"{where}: {num} {spec.get('unit') or ''} is outside the sane range {lo}..{hi} (wrong unit?)")
    elif t == "list":
        if not isinstance(v, list) or not all(isinstance(x, (int, float)) for x in v):
            errs.append(f"{where}: expected a list of numbers, got {v!r}")
    elif t == "enum":
        if v not in spec["values"]:
            errs.append(f"{where}: {v!r} is not one of {spec['values']}")
    elif t == "boolean":
        if not isinstance(v, bool):
            errs.append(f"{where}: expected true/false, got {v!r}")
    elif not isinstance(v, (str, int, float)):
        errs.append(f"{where}: expected text, got {v!r}")
    src = c.get("source")
    if not src:
        if c.get("tier") != "user":
            errs.append(f"{where}: missing source (only tier 'user' may omit it)")
    elif src not in sources:
        errs.append(f"{where}: source '{src}' is not in data/sources.yaml")
    if c.get("tier") and c["tier"] not in reg.tiers:
        errs.append(f"{where}: unknown tier '{c['tier']}'")
    if c.get("tier") == "derived":
        errs.append(f"{where}: tier 'derived' is reserved for calculated values")
    if c.get("added_by") not in reg.added_by:
        errs.append(f"{where}: added_by must be one of {reg.added_by}")
    return errs


def check_specs_block(reg, sources, specs, where) -> list[str]:
    errs = []
    for key, claims in (specs or {}).items():
        if isinstance(claims, dict):
            claims = [claims]
        if not isinstance(claims, list):
            errs.append(f"{where}.{key}: expected a list of claims")
            continue
        for i, c in enumerate(claims):
            errs += check_claim(reg, sources, key, c, f"{where}.{key}[{i}]")
    return errs


def check_sources(reg: Registry, sources: dict) -> list[str]:
    errs = []
    for sid, s in sources.items():
        if not isinstance(s, dict):
            errs.append(f"sources.{sid}: must be a mapping")
            continue
        for req in ("title", "tier"):
            if not s.get(req):
                errs.append(f"sources.{sid}: missing '{req}'")
        if s.get("tier") and s["tier"] not in reg.tiers:
            errs.append(f"sources.{sid}: unknown tier '{s['tier']}'")
        if not (s.get("url") or s.get("ref_url")) and s.get("tier") not in ("user", "derived"):
            errs.append(f"sources.{sid}: missing url")
    return errs


def validate(files: list[Path] | None = None) -> list[str]:
    reg = load_registry()
    sources = _plain(load_sources())
    errs = check_sources(reg, sources)
    seen_rows: dict[str, str] = {}
    seen_variants: dict[str, str] = {}
    for path in files or vehicle_files():
        rel = str(path.relative_to(ROOT))
        doc = load_fast(path)
        if not doc:
            continue
        for req in ("make", "model"):
            if not doc.get(req):
                errs.append(f"{rel}: missing '{req}'")
        gen = doc.get("generation") or {}
        yrs = gen.get("years")
        errs += check_specs_block(reg, sources, doc.get("specs"), f"{rel}:specs")
        for y, block in (doc.get("year_specs") or {}).items():
            errs += check_specs_block(reg, sources, block, f"{rel}:year_specs.{y}")
        trim_names = set()
        for i, t in enumerate(doc.get("trims") or []):
            if not t.get("name"):
                errs.append(f"{rel}:trims[{i}]: missing name")
            trim_names.add(t.get("name"))
            for k in (t.get("match") or {}):
                if k not in reg.specs:
                    errs.append(f"{rel}:trims[{i}].match: unknown spec '{k}'")
            errs += check_specs_block(reg, sources, t.get("specs"), f"{rel}:trims[{i}]({t.get('name')})")
        for i, v in enumerate(doc.get("variants") or []):
            where = f"{rel}:variants[{i}]({v.get('id')})"
            vid = f"{doc.get('make')}/{doc.get('model')}/{v.get('id')}"
            if vid in seen_variants:
                errs.append(f"{where}: duplicate variant id (also in {seen_variants[vid]})")
            seen_variants[vid] = rel
            year = v.get("year")
            if not isinstance(year, int):
                errs.append(f"{where}: year must be a whole number")
            elif yrs and not (yrs[0] <= year <= (yrs[1] or 9999)):
                errs.append(f"{where}: year {year} is outside generation years {list(yrs)}")
            for tn in v.get("trims") or []:
                if tn not in trim_names:
                    errs.append(f"{where}: trim '{tn}' is not defined in trims")
            errs += check_specs_block(reg, sources, v.get("specs"), where)
        try:
            for row in flatten(doc, rel):
                if row.id in seen_rows:
                    errs.append(f"{rel}: duplicate row {row.id}")
                seen_rows[row.id] = rel
        except Exception as e:  # noqa: BLE001
            errs.append(f"{rel}: cannot flatten: {e}")
    return errs


__all__ = ["validate", "LEVELS"]
