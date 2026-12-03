"""Spec registry and unit handling. Everything reads schema/specs.yaml."""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
SPECS_FILE = ROOT / "schema" / "specs.yaml"

NUMERIC_TYPES = {"number", "integer", "ratio"}
DEFAULT_UNIT = {"integer": "each", "ratio": "ratio", "list": "ratio"}


def _norm_unit(text: str) -> str:
    t = re.sub(r"\s+", " ", text.strip().lower())
    t = t.replace(". ", " ")
    return t if t in (".",) else t.rstrip(".") if len(t) > 1 else t


class UnitError(ValueError):
    pass


class Registry:
    def __init__(self, raw: dict):
        self.raw = raw
        self.tiers = [t["key"] for t in raw["tiers"]]
        self.tier_info = {t["key"]: t for t in raw["tiers"]}
        self.added_by = list(raw["added_by"])
        self.units: dict[str, dict] = {}
        self.unit_dim: dict[str, str] = {}
        self.aliases: dict[str, str] = {}
        for dim, units in raw["units"].items():
            for key, u in units.items():
                self.units[key] = u
                self.unit_dim[key] = dim
                for a in [key, *u.get("aliases", [])]:
                    self.aliases[_norm_unit(a)] = key
        self.groups = raw["groups"]
        self.specs: dict[str, dict] = {}
        for g in self.groups:
            for s in g["specs"]:
                s = dict(s)
                s["group"] = g["key"]
                s.setdefault("unit", DEFAULT_UNIT.get(s["type"]))
                if s["key"] in self.specs:
                    raise ValueError(f"duplicate spec key {s['key']}")
                self.specs[s["key"]] = s

    # ---- tiers -------------------------------------------------------------
    def tier_rank(self, tier: str) -> int:
        return self.tiers.index(tier)

    def tier_trusted(self, tier: str):
        return self.tier_info[tier]["trusted"]

    # ---- units -------------------------------------------------------------
    def resolve_unit(self, text: str) -> str:
        key = self.aliases.get(_norm_unit(text))
        if key is None:
            raise UnitError(f"unknown unit {text!r}")
        return key

    def convert(self, value: float, from_unit: str, to_unit: str) -> float:
        if from_unit == to_unit:
            return value
        if self.unit_dim[from_unit] != self.unit_dim[to_unit]:
            raise UnitError(f"cannot convert {from_unit} to {to_unit}")
        fu, tu = self.units[from_unit], self.units[to_unit]
        # to the dimension's base unit (factor 1, never inverse)
        base = fu["factor"] / value if fu.get("inverse") else value * fu["factor"]
        return tu["factor"] / base if tu.get("inverse") else base / tu["factor"]

    def to_canonical(self, spec_key: str, value: float, unit: str | None) -> float:
        canon = self.specs[spec_key]["unit"]
        if unit is None or canon is None:
            return value
        return self.convert(value, self.resolve_unit(unit), canon)

    _NUM = r"[-+]?\d[\d,]*(?:\.\d+)?|[-+]?\.\d+"

    def parse_quantity(self, spec_key: str, text: str):
        """Parse '278 lb-ft @ 4,600 rpm' style text for a spec.

        Returns (value, value_max) in canonical units. Only the first quantity is used,
        so '278 lb-ft @ 4,600 rpm' gives torque 278 lb-ft. A range like '1,700-3,600 rpm'
        gives (1700, 3600).
        """
        spec = self.specs[spec_key]
        t = text.strip()
        if spec["type"] == "list":
            nums = [float(n.replace(",", "")) for n in re.findall(self._NUM, t)]
            if not nums:
                raise UnitError(f"no numbers in {text!r}")
            return nums, None
        m = re.match(
            rf"^\s*(?:\$\s*)?({self._NUM})(?:\s*(?:-|–|to)\s*({self._NUM}))?\s*([^@(;]*)", t
        )
        if not m:
            raise UnitError(f"cannot parse {text!r}")
        v = float(m.group(1).replace(",", ""))
        vmax = float(m.group(2).replace(",", "")) if m.group(2) else None
        unit_text = m.group(3).strip().rstrip(".,") or None
        if spec["type"] == "ratio" and unit_text in (":1", None):
            unit_text = None
        if unit_text and unit_text.lower() in ("$", "usd"):
            unit_text = "USD"
        if "$" in t and spec["unit"] == "USD":
            unit_text = None
        canon = spec["unit"]
        if unit_text is None:
            return v, vmax
        u = self.resolve_unit(unit_text)
        v = self.convert(v, u, canon)
        if vmax is not None:
            vmax = self.convert(vmax, u, canon)
        return v, vmax


@lru_cache(maxsize=1)
def load_registry() -> Registry:
    with open(SPECS_FILE, encoding="utf-8") as f:
        return Registry(yaml.safe_load(f))
