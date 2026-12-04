"""EPA fueleconomy.gov importer.

Downloads the full EPA vehicles dataset (every US-market car since 1984) and turns each
EPA record for a make/model into a *variant*: one year + engine + transmission + drive.
EPA does not list trims, so trims are added later by hand or by the AI step.
"""
from __future__ import annotations

import csv
import functools
import io
import re
import zipfile

from ..registry import load_registry
from .http import cached_path, fetch_file

URL = "https://www.fueleconomy.gov/feg/epadata/vehicles.csv.zip"
SOURCE_ID = "epa-fueleconomy"

FUEL = {
    "Regular": ("Gasoline", "Regular"),
    "Midgrade": ("Gasoline", "Midgrade"),
    "Premium": ("Gasoline", "Premium"),
    "Diesel": ("Diesel", None),
    "Electricity": ("Electricity", None),
    "Gasoline or E85": ("Flex-fuel (E85)", "Regular"),
    "Premium or E85": ("Flex-fuel (E85)", "Premium"),
    "Regular Gas and Electricity": ("Gasoline + electricity", "Regular"),
    "Regular Gas or Electricity": ("Gasoline + electricity", "Regular"),
    "Premium and Electricity": ("Gasoline + electricity", "Premium"),
    "Premium Gas or Electricity": ("Gasoline + electricity", "Premium"),
    "CNG": ("CNG", None),
    "Hydrogen": ("Hydrogen", None),
}

POWERTRAIN = {"EV": "Electric", "Hybrid": "Hybrid", "Plug-in Hybrid": "Plug-in hybrid",
              "FCV": "Fuel cell", "eFCV": "Fuel cell"}


@functools.lru_cache(maxsize=2)
def load_rows(refresh: bool = False) -> list[dict]:
    z = fetch_file(URL, cached_path("epa/vehicles.csv.zip"), refresh=refresh)
    with zipfile.ZipFile(z) as zf:
        name = next(n for n in zf.namelist() if n.endswith(".csv"))
        text = zf.read(name).decode("utf-8", errors="replace")
    return list(csv.DictReader(io.StringIO(text)))


def select(rows: list[dict], make: str, model: str, base_models: list[str] | str | None = None,
           match: str | None = None, exclude: str | None = None) -> list[dict]:
    """EPA records for a model. `base_models` are EPA baseModel names (default: the model name).
    `match` / `exclude` are regexes on EPA's per-record model name (case-insensitive), for
    baseModels that lump vehicles together (e.g. the M3 inside "M", the 2500 HD inside "Silverado")."""
    if isinstance(base_models, str):
        base_models = [base_models]
    names = {m.lower() for m in (base_models or [model])}
    inc = re.compile(match, re.I) if match else None
    exc = re.compile(exclude, re.I) if exclude else None
    return [r for r in rows
            if r["make"].lower() == make.lower() and r["baseModel"].lower() in names
            and (not inc or inc.search(r["model"])) and (not exc or not exc.search(r["model"]))]


def select_for(rows: list[dict], info: dict) -> list[dict]:
    """select() using a models.yaml entry (from store.model_info)."""
    return select(rows, info["make"], info["model"], info.get("epa_base_model"),
                  info.get("epa_match"), info.get("epa_exclude"))


def parse_drive(drive: str, eng_dscr: str, two_wd: str | None):
    d, e = drive, eng_dscr.lower()
    part = re.search(r"part[- ]time", e)
    full = re.search(r"full[- ]time", e)
    if d == "Front-Wheel Drive":
        return "FWD"
    if d == "Rear-Wheel Drive":
        return "RWD"
    if d == "2-Wheel Drive":
        return two_wd  # model-level hint from models.yaml (e.g. RWD); None if unknown
    if d == "Part-time 4-Wheel Drive":
        return "4WD (part-time)"
    if d == "All-Wheel Drive":
        return "AWD"
    if d in ("4-Wheel Drive", "4-Wheel or All-Wheel Drive"):
        if part:
            return "4WD (part-time)"
        if full:
            return "4WD (full-time)"
        return "4WD (type unspecified)" if d == "4-Wheel Drive" else "4WD/AWD (type unspecified)"
    return None


def parse_transmission(t: str):
    """'Automatic (S8)' -> ('Automatic', 8). Returns (type, gears)."""
    t = t.strip()
    if not t:
        return None, None
    m = re.match(r"Manual (\d+)-spd", t)
    if m:
        return "Manual", int(m.group(1))
    m = re.match(r"Automatic (\d+)-spd", t)
    if m:
        return "Automatic", int(m.group(1))
    m = re.match(r"Automatic \((AM-S|AM)(\d+)\)", t)
    if m:
        return "Automated manual / DCT", int(m.group(2))
    if re.match(r"Automatic \(AV", t) or "variable gear" in t:
        return "CVT", None
    m = re.match(r"Automatic \((?:S|A|L)(\d+)\)", t)
    if m:
        n = int(m.group(1))
        return ("Single-speed", 1) if n == 1 else ("Automatic", n)
    return None, None


def num(s) -> float | None:
    """EPA numeric column -> float, or None for blanks and 'NA' (e.g. rotary engines have no cylinders)."""
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def variant_from_row(r: dict, two_wd: str | None = None) -> dict:
    """One EPA record -> {id, year, label, epa_notes, claims: {spec: (value, raw)}}"""
    reg = load_registry()
    c: dict[str, tuple] = {}

    def put(key, value, raw):
        if value is not None and value != "":
            c[key] = (value, raw)

    pt = POWERTRAIN.get(r["atvType"], "Gasoline/diesel")
    if r["fuelType"] == "Electricity":
        pt = "Electric"
    put("powertrain_type", pt, f"atvType={r['atvType'] or '(none)'}, fuelType={r['fuelType']}")
    # Mazda's RX cars are all rotary, but EPA only tags some records "(ROTARY)".
    rotary = ("ROTARY" in r["eng_dscr"].upper() or r["cylinders"] == "NA"
              or (r["make"] == "Mazda" and r["baseModel"].startswith("RX-")))
    if pt != "Electric":
        if num(r["cylinders"]) and not rotary:  # EPA gives rotors as "cylinders"
            put("cylinders", int(num(r["cylinders"])), f"cylinders={r['cylinders']}")
        if num(r["displ"]):
            put("displacement", num(r["displ"]), f"{r['displ']} L")
        turbo = r["tCharger"] == "T" or "TRBO" in r["eng_dscr"].upper()
        sc = r["sCharger"] == "S"
        asp = ("Twincharged" if turbo and sc else "Turbocharged" if turbo
               else "Supercharged" if sc else "Naturally aspirated")
        put("aspiration", asp, f"tCharger={r['tCharger'] or '-'}, sCharger={r['sCharger'] or '-'}")
    fuel = FUEL.get(r["fuelType"])
    if fuel:
        put("fuel_type", fuel[0], r["fuelType"])
        put("fuel_grade", fuel[1], r["fuelType"])
    drive = parse_drive(r["drive"], r["eng_dscr"], two_wd)
    put("drive", drive, r["drive"] + (f" ({r['eng_dscr']})" if r["eng_dscr"] else ""))
    tt, gears = parse_transmission(r["trany"])
    put("transmission_type", tt, r["trany"])
    put("gears", gears, r["trany"])
    for key, col in (("mpg_city", "city08"), ("mpg_highway", "highway08"), ("mpg_combined", "comb08")):
        if (num(r[col]) or 0) > 0:
            put(key, int(num(r[col])), f"{r[col]} {'MPGe' if pt == 'Electric' else 'mpg'}")
    if pt == "Electric" and (num(r["range"]) or 0) > 0:
        put("range", reg.convert(num(r["range"]), "mi", "km"), f"{r['range']} mi")
    put("epa_size_class", r["VClass"] or None, r["VClass"])
    if r["startStop"] in ("Y", "N"):
        put("start_stop", r["startStop"] == "Y", f"startStop={r['startStop']}")
    ed = r["eng_dscr"].upper()
    if "CA MODEL" in ed or "(CAL" in ed:
        put("emissions_cert", "California", r["eng_dscr"])

    # human-readable variant label
    parts = []
    if pt == "Electric":
        parts.append("Electric")
    else:
        eng = f"{num(r['displ']):.1f}L" if num(r["displ"]) else ""
        if rotary:
            eng += " rotary"
        elif num(r["cylinders"]):
            eng += f" {int(num(r['cylinders']))}-cyl"
        if c.get("aspiration", ("",))[0] in ("Turbocharged", "Supercharged", "Twincharged"):
            eng += " " + c["aspiration"][0].lower()
        if pt in ("Hybrid", "Plug-in hybrid"):
            eng += f" {pt.lower()}"
        parts.append(eng.strip())
    parts.append(r["trany"])
    if drive:
        parts.append(drive)
    elif r["drive"]:
        parts.append(r["drive"])
    if "emissions_cert" in c:
        parts.append("California")
    return {
        "id": f"epa-{r['id']}",
        "year": int(r["year"]),
        "label": " · ".join(p for p in parts if p),
        "epa_notes": "; ".join(x for x in (r["model"], r["eng_dscr"], r["trans_dscr"]) if x),
        "ref": r["id"],
        "claims": c,
    }
