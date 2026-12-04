"""Reading and writing the YAML data files, keeping comments and order intact."""
from __future__ import annotations

import os
import re
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .registry import ROOT

# CARSPECS_DATA lets tools (e.g. the mock data generator) build from another folder
DATA = Path(os.environ.get("CARSPECS_DATA") or ROOT / "data")
VEHICLES = DATA / "vehicles"
SOURCES_FILE = DATA / "sources.yaml"
MODELS_FILE = DATA / "models.yaml"

_yaml = YAML()
_yaml.width = 200
_yaml.indent(mapping=2, sequence=4, offset=2)
_yaml.preserve_quotes = True

CLAIM_KEYS = ("value", "value_max", "raw", "source", "ref", "tier", "added_by", "note")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def load(path: Path):
    with open(path, encoding="utf-8") as f:
        return _yaml.load(f)


def load_fast(path: Path):
    """Read-only load with libyaml (about 10x faster). Use `load` when the result will be written back."""
    import yaml
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    with open(path, encoding="utf-8") as f:
        return yaml.load(f, Loader=loader)


def dump(data, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        _yaml.dump(data, f)


def make_claim(**kw) -> CommentedMap:
    """A claim as a one-line flow mapping, keys in a fixed order, empty keys dropped."""
    m = CommentedMap()
    for k in CLAIM_KEYS:
        v = kw.get(k)
        if v is None or v == "":
            continue
        if isinstance(v, float) and v.is_integer() and k in ("value", "value_max"):
            v = int(v)
        if isinstance(v, list):
            s = CommentedSeq(v)
            s.fa.set_flow_style()
            v = s
        m[k] = v
    m.fa.set_flow_style()
    return m


def vehicle_files() -> list[Path]:
    return sorted(VEHICLES.rglob("*.yaml"))


def load_sources() -> dict:
    if not SOURCES_FILE.exists():
        return {}
    data = load(SOURCES_FILE) or {}
    return data


def load_models() -> dict:
    if not MODELS_FILE.exists():
        return {}
    return load(MODELS_FILE) or {}


def model_info(models: dict, make: str, model: str) -> dict:
    for mk, mods in models.items():
        if mk.lower() != make.lower():
            continue
        for name, info in (mods or {}).items():
            if str(name).lower() == model.lower():
                return {"make": mk, "model": str(name), **(info or {})}
    return {"make": make, "model": model}
