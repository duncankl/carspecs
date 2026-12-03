"""`carspecs request`: handle a "Request a vehicle" issue (or the same fields given by hand).

1. Parse the issue form.
2. Match make and model against EPA's list; if there's no match, reply with close matches.
3. Add the model (and any generation years given) to data/models.yaml.
4. Run the deterministic import (`carspecs add`), then validate and build.

Writes result.json and comment.md into --out for the workflow to act on. Everything here
treats the issue text as untrusted: only names that exist in EPA's data get through, and
generation lines are reduced to numbers plus a short code.
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .importers import epa
from .model import _plain
from .registry import ROOT
from .store import MODELS_FILE, VEHICLES, dump, load, load_models, slug

NO_RESPONSE = "_No response_"
FIELDS = {"make": "Make", "model": "Model", "generations": "Generations (optional)",
          "two_wheel_drive": "Two-wheel-drive versions are"}


class NeedsInfo(Exception):
    """The request can't be processed as written; the message goes back to the requester."""


# ---- parsing ----------------------------------------------------------------

def parse_issue_form(body: str) -> dict[str, str | None]:
    """GitHub issue forms render as '### Label' followed by the answer."""
    sections: dict[str, str] = {}
    for part in re.split(r"^###\s+", body or "", flags=re.M)[1:]:
        label, _, value = part.partition("\n")
        sections[label.strip()] = value.strip()
    out = {}
    for key, label in FIELDS.items():
        v = sections.get(label)
        out[key] = None if not v or v == NO_RESPONSE else v
    return out


_GEN_LINE = re.compile(
    r"^\s*(?:(?:gen(?:eration)?\.?\s*)?(\d{1,2})\s*[:.)\-–]?\s+)?"   # optional "Gen 3:" / "3."
    r"(\d{4})\s*(?:-|–|—|to)\s*(\d{4}|present|current|now)?"         # 1996-2002 / 2025-present
    r"\s*[,;:\-–]?\s*(.*)$", re.I)


def parse_generations(text: str | None) -> list[dict]:
    if not text:
        return []
    gens = []
    for line in text.splitlines():
        line = line.strip().lstrip("-*• ").strip()
        if not line:
            continue
        m = _GEN_LINE.match(line)
        if not m:
            raise NeedsInfo(f"Couldn't read the generation line `{line[:80]}`. "
                            "Use one line per generation, like `1996-2002 N180` or `2025-present`.")
        num, y0, y1, rest = m.groups()
        y0 = int(y0)
        y1 = None if not y1 or not y1.isdigit() else int(y1)
        code = re.sub(r"[^A-Za-z0-9/ .\-]", "", rest.strip().strip("()")).strip()[:24] or None
        gens.append({"number": int(num) if num else None, "code": code, "years": [y0, y1]})
    gens.sort(key=lambda g: g["years"][0])
    for i, g in enumerate(gens):
        y0, y1 = g["years"]
        if not 1900 <= y0 <= 2100 or (y1 is not None and not y0 <= y1 <= 2100):
            raise NeedsInfo(f"Generation years {y0}–{y1 or 'present'} don't look right.")
        if i and (gens[i - 1]["years"][1] is None or gens[i - 1]["years"][1] >= y0):
            raise NeedsInfo("Generation year ranges overlap. Each model year should be in one generation.")
    # Fill in missing numbers by counting from the first numbered line (or from 1).
    first = next((i for i, g in enumerate(gens) if g["number"] is not None), None)
    start = 1 if first is None else gens[first]["number"] - first
    for i, g in enumerate(gens):
        if g["number"] is None:
            g["number"] = gens[i - 1]["number"] + 1 if i else max(start, 1)
        if i and g["number"] <= gens[i - 1]["number"]:
            raise NeedsInfo("Generation numbers should go up with the years.")
    return gens


# ---- matching against EPA ---------------------------------------------------

def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def resolve(make: str, model: str, rows: list[dict]) -> tuple[str, str]:
    """Return EPA's spelling of (make, model), or raise NeedsInfo with suggestions."""
    makes = sorted({r["make"] for r in rows})
    by_norm = {_norm(m): m for m in makes}
    mk = by_norm.get(_norm(make))
    if not mk:
        close = difflib.get_close_matches(make, makes, n=5, cutoff=0.6)
        hint = f" Did you mean: {', '.join(close)}?" if close else ""
        raise NeedsInfo(f"EPA's fuel economy data has no make called **{make}**.{hint}")
    models = sorted({r["baseModel"] for r in rows if r["make"] == mk})
    by_norm = {_norm(m): m for m in models}
    md = by_norm.get(_norm(model))
    if not md:
        n = _norm(model)
        close = difflib.get_close_matches(model, models, n=6, cutoff=0.5)
        close += [m for m in models if n and n in _norm(m) and m not in close][:6]
        hint = (f" Close matches: {', '.join(close)}." if close else
                f" Models EPA lists for {mk}: {', '.join(models[:40])}{'…' if len(models) > 40 else ''}.")
        raise NeedsInfo(f"EPA's data has no **{mk} {model}**.{hint}")
    return mk, md


# ---- models.yaml ------------------------------------------------------------

def update_models(make: str, model: str, gens: list[dict], two_wd: str | None) -> list[str]:
    """Add the model and anything the requester told us. Never overwrites existing values."""
    notes = []
    data = load(MODELS_FILE) if MODELS_FILE.exists() else CommentedMap()
    data = data if data is not None else CommentedMap()
    mk = next((k for k in data if str(k).lower() == make.lower()), None)
    if mk is None:
        data[make] = CommentedMap()
        mk = make
    mods = data[mk] if data[mk] is not None else CommentedMap()
    data[mk] = mods
    md = next((k for k in mods if str(k).lower() == model.lower()), None)
    if md is None:
        mods[model] = CommentedMap()
        md = model
    info = mods[md] if mods[md] is not None else CommentedMap()
    mods[md] = info
    if two_wd in ("FWD", "RWD") and not info.get("two_wheel_drive"):
        info["two_wheel_drive"] = two_wd
    if gens:
        if info.get("generations"):
            notes.append("This model already has generation years in `data/models.yaml`, so the ones in "
                         "the request were not applied. Edit that file if they need changing.")
        else:
            seq = CommentedSeq()
            for g in gens:
                m = CommentedMap()
                m["number"] = g["number"]
                if g["code"]:
                    m["code"] = g["code"]
                yrs = CommentedSeq(g["years"])
                yrs.fa.set_flow_style()
                m["years"] = yrs
                m.fa.set_flow_style()
                seq.append(m)
            info["generations"] = seq
    dump(data, MODELS_FILE)
    return notes


# ---- the whole request ------------------------------------------------------

def site_link(repo: str | None, make: str, model: str) -> str | None:
    if not repo or "/" not in repo:
        return None
    owner, name = repo.split("/", 1)
    from urllib.parse import quote
    f = json.dumps({"make": {"set": [make]}, "model": {"set": [model]}}, separators=(",", ":"))
    return f"https://{owner.lower()}.github.io/{name}/#f={quote(f)}"


def summarize(make: str, model: str) -> dict:
    from .build import load_rows
    rows = [r for r in load_rows() if r.make == make and r.model == model]
    d = VEHICLES / slug(make) / slug(model)
    files = sorted(p.name for p in d.glob("*.yaml")) if d.exists() else []
    years = sorted({r.year for r in rows})
    return {"rows": len(rows), "years": [years[0], years[-1]] if years else None,
            "variants": len({(r.file, r.variant_id) for r in rows}), "files": files,
            "unassigned": "unassigned.yaml" in files}


def handle(fields: dict, repo: str | None = None, log=print) -> dict:
    """Process one request. Returns a result dict; never raises NeedsInfo."""
    from .add import add_model
    from .build import build
    from .validate import validate

    make, model = (fields.get("make") or "").strip(), (fields.get("model") or "").strip()
    try:
        if not make or not model:
            raise NeedsInfo("Please fill in both **Make** and **Model**.")
        gens = parse_generations(fields.get("generations"))
        two_wd = {"front-wheel drive (fwd)": "FWD", "rear-wheel drive (rwd)": "RWD"}.get(
            (fields.get("two_wheel_drive") or "").strip().lower())
        log("loading EPA data…")
        mk, md = resolve(make, model, epa.load_rows())
    except NeedsInfo as e:
        return {"status": "needs_info", "message": str(e)}

    notes = update_models(mk, md, gens, two_wd)
    stats = add_model(mk, md, log=log)
    errs = validate()
    if errs:
        return {"status": "error", "make": mk, "model": md,
                "message": "The import produced data that failed validation:\n\n"
                           + "\n".join(f"- `{e}`" for e in errs[:30])}
    build(quiet=True)
    info = model_info_plain(mk, md)
    s = summarize(mk, md)
    if s["unassigned"]:
        notes.append("No generation years are set for this model, so everything is in `unassigned.yaml`. "
                     "Add them in `data/models.yaml` (or a follow-up request) and re-run to split by generation.")
    if not info.get("two_wheel_drive") and s["rows"]:
        notes.append("If this model was sold with two-wheel drive, EPA doesn't say whether it was front or "
                     "rear, so drive is left blank for those versions. Set `two_wheel_drive` in "
                     "`data/models.yaml` to fill it in.")
    return {"status": "ok", "make": mk, "model": md, "slug": f"{slug(mk)}-{slug(md)}",
            "stats": stats, "summary": s, "notes": notes, "site": site_link(repo, mk, md)}


def model_info_plain(make: str, model: str) -> dict:
    from .store import model_info
    return model_info(_plain(load_models()), make, model)


def comment(result: dict, pr_url: str | None = None) -> str:
    st = result["status"]
    if st == "needs_info":
        return (f"I couldn't process this request yet.\n\n{result['message']}\n\n"
                "Edit the issue to fix it and I'll try again automatically.")
    if st == "error":
        return f"Something went wrong importing **{result['make']} {result['model']}**.\n\n{result['message']}"
    s, stats = result["summary"], result["stats"]
    lines = [f"Imported **{result['make']} {result['model']}** from EPA and NHTSA.", ""]
    if s["years"]:
        lines.append(f"- {s['rows']} rows, {s['variants']} powertrain variants, model years "
                     f"{s['years'][0]}–{s['years'][1]}")
    lines.append(f"- {stats['new']} new, {stats['updated']} updated, {stats['moved']} moved between files; "
                 f"{stats['nhtsa']} matched NHTSA safety ratings")
    lines.append(f"- Files: {', '.join(f'`{f}`' for f in s['files'])}")
    if pr_url:
        lines.append(f"- Pull request: {pr_url}")
    if result.get("site"):
        lines.append(f"- On the site (after the next deploy finishes): {result['site']}")
    if result["notes"]:
        lines += ["", "**Notes**", ""] + [f"- {n}" for n in result["notes"]]
    lines += ["", "This covers what EPA and NHTSA publish: engine, transmission, drive, fuel economy and "
              "safety ratings. Dimensions, weights, trims and the rest come from the optional AI research step."]
    return "\n".join(lines) + "\n"


def run(event: str | None, fields: dict, out: Path, repo: str | None) -> dict:
    if event:
        ev = json.loads(Path(event).read_text(encoding="utf-8"))
        fields = parse_issue_form((ev.get("issue") or {}).get("body") or "")
    result = handle(fields, repo)
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    (out / "comment.md").write_text(comment(result), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "message"}, indent=2))
    if result.get("message"):
        print(result["message"])
    return result


__all__ = ["parse_issue_form", "parse_generations", "resolve", "handle", "comment", "run", "NeedsInfo", "ROOT"]
