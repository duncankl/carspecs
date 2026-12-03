import pytest

from carspecs.importers import epa, nhtsa
from carspecs.model import flatten, resolve, values_disagree
from carspecs.registry import load_registry
from carspecs.validate import check_claim

REG = load_registry()
SOURCES = {
    "toyota": {"title": "Toyota", "tier": "official", "url": "x", "accessed": "2026-01-01"},
    "toyota-new": {"title": "Toyota", "tier": "official", "url": "x", "accessed": "2026-06-01"},
    "epa": {"title": "EPA", "tier": "government", "url": "x"},
    "mag": {"title": "Mag", "tier": "secondary", "url": "x"},
}


# ---- units ------------------------------------------------------------------

@pytest.mark.parametrize("spec,text,expected", [
    ("torque", "278 lb-ft @ 4,600 rpm", 376.917),
    ("torque", "377 N·m", 377),
    ("power", "270 hp", 201.339),
    ("curb_weight", "4,400 lbs", 1995.806),
    ("wheelbase", "109.8 in.", 2788.92),
    ("cargo_volume", "47.2 cu. ft.", 1336.555),
    ("fuel_tank", "23 gal", 87.064),
    ("displacement", "4.0 L", 4.0),
    ("displacement", "241 ci", 3.949),
    ("final_drive", "3.73:1", 3.73),
    ("braking_60_0", "128 ft", 39014.4),
    ("msrp", "$34,410", 34410),
])
def test_parse_quantity(spec, text, expected):
    v, _ = REG.parse_quantity(spec, text)
    assert v == pytest.approx(expected, rel=1e-4)


def test_parse_range():
    v, vmax = REG.parse_quantity("torque_rpm", "1,700-3,600 rpm")
    assert (v, vmax) == (1700, 3600)


def test_parse_list():
    v, _ = REG.parse_quantity("gear_ratios", "3.52, 2.04, 1.40, 1.00, 0.72")
    assert v == [3.52, 2.04, 1.40, 1.00, 0.72]


def test_mpg_inverse():
    assert REG.convert(20, "mpg", "L/100km") == pytest.approx(11.76, abs=0.01)
    assert REG.convert(11.76, "L/100km", "mpg") == pytest.approx(20, abs=0.01)


def test_unknown_unit():
    with pytest.raises(Exception):
        REG.parse_quantity("torque", "278 furlongs")


# ---- inheritance and primary values ----------------------------------------

def c(value, source, **kw):
    return {"value": value, "source": source, "added_by": "user", **kw}


DOC = {
    "make": "Toyota", "model": "4Runner",
    "generation": {"number": 5, "years": [2010, 2024]},
    "specs": {"wheelbase": [c(2789, "toyota")], "drive": [c("RWD", "mag")]},
    "year_specs": {2014: {"wheelbase": [c(2790, "toyota-new")]}},
    "trims": [{"name": "Limited", "match": {"drive": ["AWD"]}, "specs": {"drive": [c("4WD (full-time)", "toyota")]}}],
    "variants": [
        {"id": "a", "year": 2013, "specs": {"drive": [c("RWD", "epa")], "curb_weight": [c(2000, "toyota")],
                                            "power": [c(200, "toyota")], "zero_to_60": [c(7.5, "mag"), c(7.9, "mag")]}},
        {"id": "b", "year": 2014, "specs": {"drive": [c("AWD", "epa")]}},
    ],
}


def test_flatten_rows_and_trims():
    rows = flatten(DOC, "f.yaml")
    assert [(r.variant_id, r.trim) for r in rows] == [("a", None), ("b", "Limited")]


def test_primary_best_tier_wins():
    a, b = flatten(DOC, "f.yaml")
    pa, pb = resolve(a, REG, SOURCES), resolve(b, REG, SOURCES)
    assert pa["drive"]["value"] == "RWD" and pa["drive"]["source"] == "epa"  # government beats secondary
    assert pb["drive"]["value"] == "4WD (full-time)"  # official trim claim beats EPA variant claim
    assert pa["wheelbase"]["value"] == 2789
    assert pb["wheelbase"]["value"] == 2790  # same tier: more specific level (year) wins


def test_derived_and_trusted():
    a, _ = flatten(DOC, "f.yaml")
    p = resolve(a, REG, SOURCES)
    assert p["power_to_weight"]["value"] == 10
    assert p["power_to_weight"]["trusted_inputs"] is True
    t = resolve(a, REG, SOURCES, trusted_only=True)
    assert "zero_to_60" not in t  # magazine only


def test_disagreement():
    spec = REG.specs["zero_to_60"]
    assert values_disagree(spec, [{"value": 7.5}, {"value": 7.9}])
    assert not values_disagree(spec, [{"value": 7.5}, {"value": 7.51}])


# ---- validation -------------------------------------------------------------

def errs(key, claim):
    return check_claim(REG, SOURCES, key, claim, "x")


def test_validation():
    assert errs("torque", c(377, "toyota")) == []
    assert errs("torque", c(377, "nope"))  # unknown source
    assert errs("torque", c(37700, "toyota"))  # outside sane range (wrong unit)
    assert errs("drive", c("4x4", "toyota"))  # not in enum
    assert errs("bogus", c(1, "toyota"))
    assert errs("torque", {"value": 377, "added_by": "user"})  # no source, not tier user
    assert errs("torque", {"value": 377, "added_by": "user", "tier": "user"}) == []
    assert errs("torque", c(278, "toyota", unit="lb-ft")) == []
    assert errs("power_to_weight", c(10, "toyota"))  # derived specs can't be entered


# ---- importers --------------------------------------------------------------

@pytest.mark.parametrize("t,expected", [
    ("Manual 5-spd", ("Manual", 5)),
    ("Automatic 4-spd", ("Automatic", 4)),
    ("Automatic (S8)", ("Automatic", 8)),
    ("Automatic (AM-S7)", ("Automated manual / DCT", 7)),
    ("Automatic (AM6)", ("Automated manual / DCT", 6)),
    ("Automatic (AV-S6)", ("CVT", None)),
    ("Automatic (variable gear ratios)", ("CVT", None)),
    ("Automatic (A1)", ("Single-speed", 1)),
])
def test_epa_transmission(t, expected):
    assert epa.parse_transmission(t) == expected


def test_epa_drive():
    assert epa.parse_drive("4-Wheel or All-Wheel Drive", "Part time 4WD", None) == "4WD (part-time)"
    assert epa.parse_drive("4-Wheel Drive", "Full-time 4WD", None) == "4WD (full-time)"
    assert epa.parse_drive("4-Wheel or All-Wheel Drive", "", None) == "4WD/AWD (type unspecified)"
    assert epa.parse_drive("2-Wheel Drive", "", "RWD") == "RWD"


def test_nhtsa_match():
    e2 = {"id": "1", "drive": "2wd", "claims": {"x": 1}}
    e4 = {"id": "2", "drive": "4wd", "claims": {"x": 1}}
    eany = {"id": "3", "drive": None, "claims": {"x": 1}}
    assert nhtsa.match([e2, e4], "RWD")["id"] == "1"
    assert nhtsa.match([e2, e4], "4WD (part-time)")["id"] == "2"
    assert nhtsa.match([e2, e4], "4WD/AWD (type unspecified)")["id"] == "2"
    assert nhtsa.match([eany], "AWD")["id"] == "3"
    assert nhtsa.match([e2], "AWD") is None
    assert nhtsa.match([eany, eany], "AWD") is None  # ambiguous
