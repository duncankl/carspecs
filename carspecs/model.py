"""Turn generation files into flat rows and pick a primary value for each spec.

Inheritance levels, least to most specific:
    generation `specs`  ->  `year_specs[year]`  ->  matching `trims[*].specs`  ->  variant `specs`

Claims from every level are kept together (nothing is thrown away). The primary value is
the claim with the best tier; ties go to the more specific level, then the newer source.
A claim is "superseded" when a more specific level has a claim of the same tier; superseded
claims are shown but do not count as disagreement.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .registry import NUMERIC_TYPES, Registry
from .store import slug

LEVELS = ("generation", "year", "trim", "variant")


@dataclass
class Row:
    id: str
    make: str
    model: str
    year: int
    generation: dict
    trim: str | None
    variant_id: str
    label: str
    file: str
    claims: dict[str, list[dict]] = field(default_factory=dict)


def _plain(v):
    """ruamel types -> plain python."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return v


def _add_claims(target: dict, specs: dict | None, level: str):
    for key, claims in (specs or {}).items():
        if claims is None:
            continue
        if isinstance(claims, dict):
            claims = [claims]
        for c in claims:
            c = _plain(c)
            c["level"] = level
            target.setdefault(key, []).append(c)


def _primary_values(claims: dict) -> dict:
    """Quick primary values from variant-level claims, used for trim matching."""
    out = {}
    for k, cs in claims.items():
        if cs:
            out[k] = cs[0].get("value")
    return out


def _trim_matches(trim: dict, variant: dict, year: int) -> bool:
    if variant.get("trims") is not None:
        return trim["name"] in variant["trims"]
    yrs = trim.get("years")
    if yrs and not (yrs[0] <= year <= yrs[1]):
        return False
    vals = _primary_values(_plain(variant.get("specs") or {}))
    for key, allowed in (trim.get("match") or {}).items():
        if vals.get(key) not in allowed:
            return False
    return True


def flatten(doc: dict, file: str) -> list[Row]:
    make, model = str(doc["make"]), str(doc["model"])
    gen = _plain(doc.get("generation") or {})
    year_specs = doc.get("year_specs") or {}
    trims = [_plain(t) for t in (doc.get("trims") or [])]
    rows = []
    for v in doc.get("variants") or []:
        year = int(v["year"])
        base: dict[str, list] = {}
        _add_claims(base, doc.get("specs"), "generation")
        _add_claims(base, year_specs.get(year) or year_specs.get(str(year)), "year")
        matching = [t for t in trims if _trim_matches(t, v, year)]
        for trim in matching or [None]:
            claims = {k: list(cs) for k, cs in base.items()}
            if trim:
                _add_claims(claims, trim.get("specs"), "trim")
            _add_claims(claims, v.get("specs"), "variant")
            rid = f"{slug(make)}-{slug(model)}-{year}-{v['id']}"
            if trim:
                rid += f"-{slug(trim['name'])}"
            rows.append(Row(
                id=rid, make=make, model=model, year=year, generation=gen,
                trim=trim["name"] if trim else None, variant_id=str(v["id"]),
                label=str(v.get("label") or ""), file=file, claims=claims,
            ))
    return rows


# ---- resolving claims -------------------------------------------------------

def claim_tier(claim: dict, sources: dict) -> str:
    if claim.get("tier"):
        return claim["tier"]
    src = sources.get(claim.get("source")) or {}
    return src.get("tier", "user")


def _sort_key(claim, reg: Registry, sources: dict):
    tier = claim_tier(claim, sources)
    src = sources.get(claim.get("source")) or {}
    date = str(src.get("date") or src.get("accessed") or "")
    # best tier first, then most specific level, then newest source
    return (reg.tier_rank(tier), -LEVELS.index(claim.get("level", "variant")), _neg(date))


def _neg(s: str):
    return tuple(-ord(ch) for ch in s)


def sort_claims(claims: list[dict], reg: Registry, sources: dict) -> list[dict]:
    return sorted(claims, key=lambda c: _sort_key(c, reg, sources))


def is_trusted(claim: dict, reg: Registry, sources: dict) -> bool:
    tier = claim_tier(claim, sources)
    if tier == "derived":
        return bool(claim.get("trusted_inputs"))
    return bool(reg.tier_trusted(tier))


def superseded(claims: list[dict], reg: Registry, sources: dict) -> set[int]:
    out = set()
    for i, c in enumerate(claims):
        t, lv = claim_tier(c, sources), LEVELS.index(c.get("level", "variant"))
        for d in claims:
            if claim_tier(d, sources) == t and LEVELS.index(d.get("level", "variant")) > lv:
                out.add(i)
                break
    return out


def values_disagree(spec: dict, claims: list[dict]) -> bool:
    vals = [c.get("value") for c in claims if c.get("value") is not None]
    if len(vals) < 2:
        return False
    if spec["type"] in NUMERIC_TYPES:
        lo, hi = min(vals), max(vals)
        return (hi - lo) > max(abs(hi), abs(lo)) * 0.01
    if spec["type"] == "list":
        return any(v != vals[0] for v in vals)
    return len({str(v).strip().lower() for v in vals}) > 1


# ---- derived specs ----------------------------------------------------------

_LAYOUT_PREFIX = {"Inline": "I", "V": "V", "Flat": "H", "W": "W"}


def derive(primary: dict[str, dict], reg: Registry, sources: dict) -> dict[str, dict]:
    """Compute derived specs from primary claims. Returns {spec: claim}."""
    out = {}

    def val(k):
        c = primary.get(k)
        return None if c is None else c.get("value")

    def trusted(*ks):
        return all(is_trusted(primary[k], reg, sources) for k in ks if k in primary)

    layout, cyl, pt = val("engine_layout"), val("cylinders"), val("powertrain_type")
    if pt == "Electric":
        out["engine_config"] = {"value": "Electric", "inputs": ["powertrain_type"]}
    elif layout == "Rotary":
        out["engine_config"] = {"value": "Rotary", "inputs": ["engine_layout"]}
    elif cyl:
        cyl = int(cyl)
        if layout in _LAYOUT_PREFIX:
            out["engine_config"] = {"value": f"{_LAYOUT_PREFIX[layout]}{cyl}", "inputs": ["engine_layout", "cylinders"]}
        else:
            out["engine_config"] = {"value": f"{cyl}-cyl", "inputs": ["cylinders"]}

    pw_key = "system_power" if val("system_power") else "power"
    if val("curb_weight") and val(pw_key):
        out["power_to_weight"] = {
            "value": round(val("curb_weight") / val(pw_key), 3),
            "inputs": ["curb_weight", pw_key],
        }

    for k, c in out.items():
        c.update(tier="derived", source="derived", added_by="importer",
                 level="variant", note="Calculated from " + ", ".join(c["inputs"]),
                 trusted_inputs=trusted(*c["inputs"]))
    return out


def resolve(row: Row, reg: Registry, sources: dict, trusted_only: bool = False) -> dict[str, dict]:
    """Primary claim per spec (including derived specs)."""
    primary = {}
    for key, claims in row.claims.items():
        if key not in reg.specs or reg.specs[key].get("derived"):
            continue
        cs = sort_claims(claims, reg, sources)
        if trusted_only:
            cs = [c for c in cs if is_trusted(c, reg, sources)]
        if cs:
            primary[key] = cs[0]
    for key, c in derive(primary, reg, sources).items():
        if not trusted_only or c["trusted_inputs"]:
            primary[key] = c
    return primary
