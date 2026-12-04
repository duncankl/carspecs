"""carspecs command line.

  carspecs add Toyota 4Runner          import every EPA/NHTSA record (no AI)
  carspecs set ROW SPEC VALUE ...      add one claim by hand
  carspecs source ID --title ... ...   add or update a source
  carspecs fetch URL [--grep RE]      page text as the quote check sees it
  carspecs fill next|done|status      nightly AI research bookkeeping
  carspecs gaps [MAKE [MODEL]]         coverage per spec (what's missing)
  carspecs validate                    check all data files
  carspecs build                       write dist/carspecs.sqlite and site/data/
  carspecs serve                       build, then serve the site on localhost
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

from ruamel.yaml.comments import CommentedMap, CommentedSeq

from .model import _plain, resolve
from .registry import ROOT, UnitError, load_registry
from .store import SOURCES_FILE, dump, load, load_sources, make_claim, slug


def cmd_add(a):
    from .add import add_model
    add_model(a.make, a.model, refresh=a.refresh, skip_nhtsa=a.no_nhtsa)
    if not a.no_build:
        errs = _validate_report()
        if not errs:
            from .build import build
            build()


def parse_value(spec_key: str, text: str):
    reg = load_registry()
    spec = reg.specs[spec_key]
    t = spec["type"]
    if t in ("number", "integer", "ratio", "list"):
        v, vmax = reg.parse_quantity(spec_key, text)
        if t == "integer":
            v = int(round(v))
        return v, vmax
    if t == "enum":
        for allowed in spec["values"]:
            if allowed.lower() == text.strip().lower():
                return allowed, None
        raise UnitError(f"{text!r} is not one of: {', '.join(spec['values'])}")
    if t == "boolean":
        low = text.strip().lower()
        if low in ("yes", "y", "true", "1", "standard"):
            return True, None
        if low in ("no", "n", "false", "0", "none"):
            return False, None
        raise UnitError(f"expected yes/no, got {text!r}")
    return text.strip(), None


def ensure_source(source: str, tier: str | None) -> str:
    """Accept a source id, or a URL (creates a source entry on the fly)."""
    sources = load(SOURCES_FILE) if SOURCES_FILE.exists() else CommentedMap()
    if source in sources:
        return source
    if not source.startswith("http"):
        raise SystemExit(f"unknown source '{source}'. Add it with `carspecs source` or pass a URL.")
    for sid, s in sources.items():
        if s.get("url") == source:
            return sid
    if not tier:
        raise SystemExit("new source URL: pass --tier (official, government, secondary, web, user)")
    from urllib.parse import urlparse
    u = urlparse(source)
    sid = slug(u.netloc.replace("www.", "") + "-" + u.path)[:80]
    import datetime as dt
    entry = CommentedMap(title=source, url=source, tier=tier, accessed=dt.date.today().isoformat())
    sources[sid] = entry
    dump(sources, SOURCES_FILE)
    print(f"added source '{sid}' (edit its title in data/sources.yaml)")
    return sid


def cmd_set(a):
    from .build import load_rows
    reg = load_registry()
    if a.spec not in reg.specs:
        raise SystemExit(f"unknown spec '{a.spec}'. See schema/specs.yaml")
    rows = [r for r in load_rows() if r.id == a.row]
    if not rows:
        raise SystemExit(f"no row '{a.row}'. Row ids are shown in the site's detail panel.")
    row = rows[0]
    try:
        value, vmax = parse_value(a.spec, a.value)
    except UnitError as e:
        raise SystemExit(str(e))
    tier = a.tier
    source = None
    if a.source:
        source = ensure_source(a.source, tier)
        src_tier = (load_sources().get(source) or {}).get("tier")
        if tier == src_tier:
            tier = None  # inherited from the source
    elif tier not in (None, "user"):
        raise SystemExit("--source is required unless --tier user")
    else:
        tier = "user"
    path = ROOT / row.file
    doc = load(path)
    if a.level == "year":
        # year_specs maps year -> {spec: [claims]}
        if doc.get("year_specs") is None:
            doc["year_specs"] = CommentedMap()
        if doc["year_specs"].get(row.year) is None:
            doc["year_specs"][row.year] = CommentedMap()
        specs = doc["year_specs"][row.year]
    else:
        if a.level == "variant":
            node = next(v for v in doc["variants"] if str(v["id"]) == row.variant_id)
        elif a.level == "trim":
            if not row.trim:
                raise SystemExit("row has no trim")
            node = next(t for t in doc["trims"] if t["name"] == row.trim)
        else:
            node = doc
        if node.get("specs") is None:
            node["specs"] = CommentedMap()
        specs = node["specs"]
    claims = specs.get(a.spec)
    if claims is None:
        claims = specs[a.spec] = CommentedSeq()
    claims.append(make_claim(value=value, value_max=vmax, raw=a.raw or a.value, source=source,
                             ref=a.ref, tier=tier, added_by=a.by, note=a.note))
    dump(doc, path)
    print(f"{a.spec} = {a.value} added to {a.level} level of {row.file}")


def cmd_source(a):
    sources = load(SOURCES_FILE) if SOURCES_FILE.exists() else CommentedMap()
    entry = sources.get(a.id) or CommentedMap()
    for k in ("title", "url", "publisher", "tier", "date", "archive_url", "notes"):
        v = getattr(a, k)
        if v:
            entry[k] = v
    import datetime as dt
    entry["accessed"] = dt.date.today().isoformat()
    sources[a.id] = entry
    dump(sources, SOURCES_FILE)
    print(f"source '{a.id}' saved")


def cmd_gaps(a):
    from .build import load_rows
    reg = load_registry()
    sources = _plain(load_sources())
    rows = [r for r in load_rows()
            if (not a.make or r.make.lower() == a.make.lower())
            and (not a.model or r.model.lower() == a.model.lower())
            and (not a.generation or r.generation.get("number") == a.generation)]
    if not rows:
        raise SystemExit("no matching rows")
    n = len(rows)
    prim = [resolve(r, reg, sources) for r in rows]
    print(f"{n} rows\n")
    print(f"{'spec':28} {'filled':>11}  by tier")
    for g in reg.groups:
        print(f"-- {g['label']}")
        for s in g["specs"]:
            k = s["key"]
            tiers = Counter(p[k].get("tier") or (sources.get(p[k].get("source")) or {}).get("tier", "user")
                            for p in prim if k in p)
            filled = sum(tiers.values())
            pct = f"{filled}/{n}"
            bar = ", ".join(f"{t} {c}" for t, c in tiers.most_common())
            mark = " " if filled == n else ("~" if filled else "!")
            print(f"{mark} {k:26} {pct:>11}  {bar}")
    if a.rows:
        print()
        for r, p in zip(rows, prim):
            missing = [k for k in reg.specs if k not in p]
            print(f"{r.id}: missing {len(missing)}: {', '.join(missing)}")


def _validate_report() -> list[str]:
    from .validate import validate
    errs = validate()
    for e in errs:
        print("ERROR", e)
    print(f"validate: {len(errs)} error(s)")
    return errs


def cmd_validate(a):
    sys.exit(1 if _validate_report() else 0)


def cmd_build(a):
    if _validate_report() and not a.force:
        sys.exit("fix the errors above, or pass --force")
    from .build import build
    build()


def cmd_check_quotes(a):
    from .quotes import run
    sys.exit(run(None if a.all else a.base, a.summary, a.include_importer))


def cmd_fetch(a):
    """Print a page's text the same way the quote check sees it, so quotes copied from it will match."""
    import re
    from .quotes import fetch_text
    text = re.sub(r"[ \t\r\f\v]+", " ", fetch_text(a.url))
    text = re.sub(r"\s*\n\s*", "\n", text).strip()
    if a.grep:
        pat = re.compile(a.grep, re.I)
        lines = text.splitlines()
        keep = sorted({j for i, l in enumerate(lines) if pat.search(l)
                       for j in range(max(0, i - a.context), min(len(lines), i + a.context + 1))})
        text = "\n".join(lines[j] for j in keep)
    print(text[: a.max_chars])
    if len(text) > a.max_chars:
        print(f"\n[... {len(text) - a.max_chars} more characters; narrow with --grep]")


def cmd_request(a):
    from pathlib import Path
    from .request import run
    fields = {"make": a.make, "model": a.model, "generations": a.generations, "two_wheel_drive": a.two_wd}
    res = run(a.event, fields, Path(a.out), a.repo or os.environ.get("GITHUB_REPOSITORY"))
    # needs_info is a normal outcome (the workflow replies on the issue); only real errors fail
    sys.exit(1 if res["status"] == "error" and not a.event else 0)


def cmd_sync(a):
    from .sync import commit, report, sync
    after = (lambda make, model: commit(f"Import {make} {model} from EPA and NHTSA")) if a.commit else None
    res = sync(include_existing=a.all, after_each=after)
    text = report(res)
    print("\n" + text)
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as f:
            f.write(text)
    if not a.no_build and res["imported"]:
        errs = _validate_report()
        if not errs:
            from .build import build
            build()


def cmd_serve(a):
    cmd_build(argparse.Namespace(force=False))
    import functools
    import http.server
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(ROOT / "site"))
    print(f"serving http://localhost:{a.port}/")
    http.server.ThreadingHTTPServer(("127.0.0.1", a.port), handler).serve_forever()


def main(argv=None):
    p = argparse.ArgumentParser(prog="carspecs", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("add", help="import a make/model from EPA + NHTSA (no AI)")
    s.add_argument("make")
    s.add_argument("model")
    s.add_argument("--refresh", action="store_true", help="re-download instead of using the cache")
    s.add_argument("--no-nhtsa", action="store_true")
    s.add_argument("--no-build", action="store_true")
    s.set_defaults(fn=cmd_add)

    s = sub.add_parser("set", help="add one claim to a row")
    s.add_argument("row", help="row id, e.g. toyota-4runner-2015-epa-35123")
    s.add_argument("spec", help="spec key from schema/specs.yaml")
    s.add_argument("value", help="value with unit, e.g. '278 lb-ft' or '4WD (part-time)'")
    s.add_argument("--source", help="source id or URL")
    s.add_argument("--ref", help="page/section within the source")
    s.add_argument("--tier", choices=load_registry().tiers[:-1])
    s.add_argument("--level", choices=["variant", "year", "trim", "generation"], default="variant",
                   help="where to store it (generation = applies to every row in the file)")
    s.add_argument("--raw", help="value exactly as written in the source (default: VALUE)")
    s.add_argument("--note")
    s.add_argument("--by", choices=["user", "ai"], default="user")
    s.set_defaults(fn=cmd_set)

    s = sub.add_parser("source", help="add or update a source")
    s.add_argument("id")
    s.add_argument("--title")
    s.add_argument("--url")
    s.add_argument("--publisher")
    s.add_argument("--tier", choices=load_registry().tiers[:-1])
    s.add_argument("--date", help="publication date")
    s.add_argument("--archive-url", dest="archive_url")
    s.add_argument("--notes")
    s.set_defaults(fn=cmd_source)

    s = sub.add_parser("gaps", help="show coverage per spec")
    s.add_argument("make", nargs="?")
    s.add_argument("model", nargs="?")
    s.add_argument("--generation", type=int)
    s.add_argument("--rows", action="store_true", help="also list missing specs per row")
    s.set_defaults(fn=cmd_gaps)

    s = sub.add_parser("fill", help="pick and log work for the nightly AI research job")
    s.add_argument("action", choices=["next", "done", "status"])
    s.add_argument("file", nargs="?", help="for `done`: the generation file that was worked on")
    s.add_argument("--not-found", default="", help="for `done`: comma-separated core specs searched for but not found")
    s.add_argument("--note", help="for `done`: one line on what happened")
    s.add_argument("--base", default="origin/main", help="for `done`: git ref to measure progress against")
    s.set_defaults(fn=lambda a: __import__("carspecs.fill", fromlist=["run"]).run(
        a.action, a.file, a.not_found, a.note, a.base))

    s = sub.add_parser("validate")
    s.set_defaults(fn=cmd_validate)
    s = sub.add_parser("build")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_build)
    s = sub.add_parser("check-quotes", help="check that each claim's raw text appears in its cited source")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--base", metavar="REF", help="only check claims added since this git ref (e.g. origin/main)")
    g.add_argument("--all", action="store_true", help="check every claim")
    s.add_argument("--include-importer", action="store_true", help="also check importer claims (normally skipped)")
    s.add_argument("--summary", metavar="FILE", help="append the markdown report to FILE (e.g. $GITHUB_STEP_SUMMARY)")
    s.set_defaults(fn=cmd_check_quotes)

    s = sub.add_parser("fetch", help="print a web page or PDF as plain text (what the quote check sees)")
    s.add_argument("url")
    s.add_argument("--grep", help="only lines matching this regex (case-insensitive), with context")
    s.add_argument("--context", type=int, default=1, help="lines of context around --grep matches")
    s.add_argument("--max-chars", type=int, default=20000, dest="max_chars")
    s.set_defaults(fn=cmd_fetch)

    s = sub.add_parser("request", help="handle a vehicle request (from a GitHub issue event, or by hand)")
    s.add_argument("--event", metavar="FILE", help="GitHub event JSON for an issue using the request form")
    s.add_argument("--make")
    s.add_argument("--model")
    s.add_argument("--generations", help="one per line, e.g. '1996-2002 N180'")
    s.add_argument("--two-wd", help="'Front-wheel drive (FWD)' or 'Rear-wheel drive (RWD)'")
    s.add_argument("--repo", help="owner/name, for the site link (default: $GITHUB_REPOSITORY)")
    s.add_argument("--out", default="request-out", help="folder for result.json and comment.md")
    s.set_defaults(fn=cmd_request)

    s = sub.add_parser("sync", help="import every model in data/models.yaml that has no data yet")
    s.add_argument("--all", action="store_true", help="re-import models that already have data too")
    s.add_argument("--commit", action="store_true", help="git commit data/ after each model")
    s.add_argument("--summary", metavar="FILE", help="append a markdown report to FILE")
    s.add_argument("--no-build", action="store_true")
    s.set_defaults(fn=cmd_sync)

    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
