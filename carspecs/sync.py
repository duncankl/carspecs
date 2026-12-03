"""`carspecs sync`: import every model listed in data/models.yaml that has no data yet.

This is the bulk path: add models to models.yaml (generations optional), push, and the
Sync workflow runs this. It's the same deterministic import as `carspecs add`, in a loop.
A model whose name EPA doesn't know is skipped and reported with close matches.
"""
from __future__ import annotations

import shutil
import subprocess
from typing import Callable

from .importers import epa
from .model import _plain
from .registry import ROOT
from .request import NeedsInfo, resolve
from .store import VEHICLES, load_models, slug


def has_data(make: str, model: str) -> bool:
    d = VEHICLES / slug(make) / slug(model)
    return d.exists() and any(d.glob("*.yaml"))


def pending(models: dict, include_existing: bool = False) -> list[tuple[str, str]]:
    out = []
    for make, mods in (models or {}).items():
        for model in (mods or {}):
            if include_existing or not has_data(str(make), str(model)):
                out.append((str(make), str(model)))
    return out


def check_name(make: str, model: str, info: dict, rows: list[dict]) -> str | None:
    """None if EPA has records for this entry, else a message with suggestions."""
    names = info.get("epa_base_model") or [model]
    names = names if isinstance(names, list) else [names]
    if epa.select_for(rows, {**info, "make": make, "model": model}):
        return None
    if epa.select(rows, make, model, names):
        return "EPA has this model, but `epa_match` / `epa_exclude` in data/models.yaml leave no records."
    try:
        mk, md = resolve(make, names[0], rows)
    except NeedsInfo as e:
        return str(e)
    return (f"EPA spells it **{mk} {md}**. Rename the entry, or add `epa_base_model: [{md}]` "
            "to it in data/models.yaml.")


def commit(message: str) -> bool:
    """Commit data/ if it changed. Returns True if a commit was made."""
    subprocess.run(["git", "add", "-A", "data"], cwd=ROOT, check=True)
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode == 0:
        return False
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=ROOT, check=True)
    return True


def sync(include_existing: bool = False, after_each: Callable[[str, str], None] | None = None,
         log=print) -> dict:
    from .add import add_model
    from .store import model_info
    from .validate import validate

    models = _plain(load_models())
    todo = pending(models, include_existing)
    log(f"{len(todo)} model(s) to import: " + (", ".join(f"{a} {b}" for a, b in todo) or "none"))
    if not todo:
        return {"imported": [], "skipped": {}, "failed": {}}
    rows = epa.load_rows()
    result = {"imported": [], "skipped": {}, "failed": {}}
    for i, (make, model) in enumerate(todo, 1):
        log(f"\n[{i}/{len(todo)}] {make} {model}")
        info = model_info(models, make, model)
        problem = check_name(make, model, info, rows)
        if problem:
            log(f"  skipped: {problem}")
            result["skipped"][f"{make} {model}"] = problem
            continue
        new = not has_data(make, model)
        try:
            add_model(make, model, log=lambda m: log("  " + m))
            errs = [e for e in validate() if f"/{slug(make)}/{slug(model)}/" in e]
            if errs:
                raise ValueError("failed validation: " + "; ".join(errs[:5]))
        except (Exception, SystemExit) as e:  # noqa: BLE001  (one bad model shouldn't stop the batch)
            log(f"  failed: {e}")
            result["failed"][f"{make} {model}"] = str(e)
            if new:  # don't leave half an import behind
                shutil.rmtree(VEHICLES / slug(make) / slug(model), ignore_errors=True)
            continue
        result["imported"].append(f"{make} {model}")
        if after_each:
            after_each(make, model)
    return result


def report(result: dict) -> str:
    lines = ["## Sync", ""]
    lines.append(f"Imported {len(result['imported'])}: " + (", ".join(result["imported"]) or "none"))
    for title, key in (("Skipped (name not found in EPA data)", "skipped"), ("Failed", "failed")):
        if result[key]:
            lines += ["", f"**{title}**", ""] + [f"- {k}: {v}" for k, v in result[key].items()]
    return "\n".join(lines) + "\n"
