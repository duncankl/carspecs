"""NHTSA 5-Star Safety Ratings (NCAP) importer.

NHTSA lists one or more rated vehicles per model year, sometimes split by drive
("2020 Toyota 4RUNNER SUV 2WD" / "... AWD"). Ratings are matched to variants by drive.
If NHTSA lists several vehicles that can't be told apart by drive, nothing is imported
for that year (better missing than wrong).
"""
from __future__ import annotations

import re
from urllib.parse import quote

from .http import get_json

API = "https://api.nhtsa.gov/SafetyRatings"
SOURCE_ID = "nhtsa-ncap"

STAR_FIELDS = {
    "nhtsa_overall": "OverallRating",
    "nhtsa_frontal": "OverallFrontCrashRating",
    "nhtsa_side": "OverallSideCrashRating",
    "nhtsa_rollover": "RolloverRating",
}
EQUIP_FIELDS = {
    "esc": "NHTSAElectronicStabilityControl",
    "forward_collision_warning": "NHTSAForwardCollisionWarning",
    "lane_departure_warning": "NHTSALaneDepartureWarning",
}
EQUIP_MAP = {"Standard": "Standard", "Optional": "Optional", "No": "Not available"}


def drive_class(text: str | None) -> str | None:
    """'2wd' / '4wd' / None from an NHTSA description or one of our drive values."""
    if not text:
        return None
    t = text.upper()
    if re.search(r"\b(2WD|RWD|FWD)\b", t):
        return "2wd"
    if re.search(r"\b(4WD|AWD|4X4)\b", t):
        return "4wd"
    return None


def ratings_for_year(make: str, model: str, year: int, refresh: bool = False) -> list[dict]:
    url = f"{API}/modelyear/{year}/make/{quote(make)}/model/{quote(model)}?format=json"
    listing = get_json(url, refresh=refresh) or {}
    out = []
    for item in listing.get("Results") or []:
        vid = item["VehicleId"]
        detail = get_json(f"{API}/VehicleId/{vid}?format=json", refresh=refresh) or {}
        res = (detail.get("Results") or [{}])[0]
        claims = {}
        for key, f in STAR_FIELDS.items():
            v = str(res.get(f) or "")
            if v.isdigit():
                claims[key] = (int(v), f"{f}={v}")
        for key, f in EQUIP_FIELDS.items():
            v = res.get(f)
            if v in EQUIP_MAP:
                claims[key] = (EQUIP_MAP[v], f"{f}={v}")
        if claims:
            claims["ncap_method"] = ("2011+" if year >= 2011 else "1979–2010", f"model year {year}")
        out.append({"id": str(vid), "desc": item.get("VehicleDescription", ""),
                    "drive": drive_class(item.get("VehicleDescription")), "claims": claims})
    return out


def match(entries: list[dict], variant_drive: str | None) -> dict | None:
    """Pick the NHTSA entry that applies to a variant with the given drive value."""
    rated = [e for e in entries if e["claims"]]
    if not rated:
        return None
    vclass = drive_class(variant_drive.replace("4WD/AWD", "4WD") if variant_drive else None)
    if len(rated) == 1 and (rated[0]["drive"] is None or rated[0]["drive"] == vclass):
        return rated[0]
    same = [e for e in rated if e["drive"] == vclass and vclass is not None]
    if len(same) == 1:
        return same[0]
    return None
