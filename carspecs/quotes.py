"""Quote check: confirm each claim's `raw` text actually appears in the source it cites.

This is the main guard against made-up values: a claim whose quoted text can't be found
on the cited page gets flagged for review. Pages that can't be fetched (bot blocking,
paywalls, dead links) are reported as warnings, not failures.
"""
from __future__ import annotations

import io
import json
import re
import subprocess
import unicodedata
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from .model import _plain
from .registry import ROOT
from .store import load, load_fast, load_sources, vehicle_files

UA = "Mozilla/5.0 (compatible; carspecs-quote-check/0.1; +https://github.com/duncankl/carspecs)"


# ---- walking claims ---------------------------------------------------------

def iter_claims(doc: dict, rel: str):
    """Yield (where, spec, claim) for every claim in a vehicle file."""
    def block(where, specs):
        for key, cs in (specs or {}).items():
            if cs is None:
                continue
            for c in cs if isinstance(cs, list) else [cs]:
                yield where, str(key), _plain(c)

    yield from block(f"{rel}:specs", doc.get("specs"))
    for y, b in (doc.get("year_specs") or {}).items():
        yield from block(f"{rel}:year_specs.{y}", b)
    for t in doc.get("trims") or []:
        yield from block(f"{rel}:trims[{t.get('name')}]", t.get("specs"))
    for v in doc.get("variants") or []:
        yield from block(f"{rel}:variants[{v.get('id')}]", v.get("specs"))


def _key(where, spec, claim):
    return (where, spec, json.dumps(claim, sort_keys=True, default=str))


def new_claims(head: dict[str, dict], base: dict[str, dict]):
    """Claims in `head` that aren't in `base`. Both map relative path -> parsed doc."""
    old = {_key(*c) for rel, doc in base.items() if doc for c in iter_claims(doc, rel)}
    return [c for rel, doc in head.items() if doc for c in iter_claims(doc, rel) if _key(*c) not in old]


def _load_at(ref: str, rel: str):
    r = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        return None
    from ruamel.yaml import YAML
    return YAML(typ="safe").load(r.stdout)


def collect(base_ref: str | None):
    head = {str(p.relative_to(ROOT)): load_fast(p) for p in vehicle_files()}
    if base_ref is None:
        return [c for rel, doc in head.items() if doc for c in iter_claims(doc, rel)]
    base = {rel: _load_at(base_ref, rel) for rel in head}
    return new_claims(head, base)


# ---- fetching and matching --------------------------------------------------

class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "template"}

    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        self.out.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip:
            self.skip -= 1
        self.out.append(" ")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_text(html: str) -> str:
    p = _Text()
    p.feed(html)
    return "".join(p.out)


def pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    return " ".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages)


_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"), "-")
_QUOTES = {ord("\u2018"): "'", ord("\u2019"): "'", ord("\u201c"): '"', ord("\u201d"): '"'}


def normalize(s: str) -> str:
    """Loose text form so formatting differences don't cause false alarms."""
    s = unicodedata.normalize("NFKC", s).translate(_DASHES).translate(_QUOTES).lower()
    s = re.sub(r"(?<=\d),(?=\d{3})", "", s)          # 4,400 -> 4400
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r" ?([-/@:×]) ?", r"\1", s)          # "1700 - 3600" == "1700-3600"
    return s.strip()


def fetch_text(url: str) -> str:
    import requests
    r = requests.get(url, headers={"User-Agent": UA}, timeout=45)
    r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if "pdf" in ctype or r.content[:5] == b"%PDF-":
        return pdf_text(r.content)
    return html_text(r.text)


@dataclass
class Result:
    where: str
    spec: str
    raw: str | None
    url: str | None
    status: str      # ok | not_found | no_raw | fetch_error | no_url
    detail: str = ""


FAIL = {"not_found", "no_raw"}


def claim_url(claim: dict, sources: dict) -> str | None:
    src = sources.get(claim.get("source") or "") or {}
    if src.get("ref_url") and claim.get("ref"):
        return src["ref_url"].replace("{ref}", str(claim["ref"]))
    return src.get("url")


def check(claims, sources: dict, fetch=fetch_text, include_importer=False) -> list[Result]:
    pages: dict[str, str | Exception] = {}
    out = []
    for where, spec, c in claims:
        if c.get("added_by") == "importer" and not include_importer:
            continue
        if c.get("tier") == "derived":
            continue
        raw, url = c.get("raw"), claim_url(c, sources)
        if not raw:
            # AI claims must quote their source; for user claims it's optional.
            status = "no_raw" if c.get("added_by") == "ai" else "no_url"
            out.append(Result(where, spec, None, url, status, "no raw text recorded"))
            continue
        if not url:
            out.append(Result(where, spec, raw, None, "no_url", "source has no URL"))
            continue
        if url not in pages:
            try:
                pages[url] = normalize(fetch(url))
            except Exception as e:  # noqa: BLE001  (any fetch problem is just reported)
                pages[url] = e
        page = pages[url]
        if isinstance(page, Exception):
            out.append(Result(where, spec, raw, url, "fetch_error", f"{type(page).__name__}: {page}"[:200]))
        elif normalize(str(raw)) in page:
            out.append(Result(where, spec, raw, url, "ok"))
        else:
            out.append(Result(where, spec, raw, url, "not_found", "quoted text not on the page"))
    return out


def report(results: list[Result]) -> str:
    counts = {s: sum(r.status == s for r in results) for s in ("ok", "not_found", "no_raw", "fetch_error", "no_url")}
    summary = ", ".join(f"{n} {s}" for s, n in counts.items() if n) or "nothing new to check"
    lines = ["## Quote check", "", f"{len(results)} claim(s) checked: {summary}", ""]
    bad = [r for r in results if r.status != "ok"]
    if bad:
        lines += ["| Status | Spec | Where | Quoted text | Source | Detail |", "|---|---|---|---|---|---|"]
        for r in sorted(bad, key=lambda r: (r.status not in FAIL, r.where)):
            icon = "❌" if r.status in FAIL else "⚠️"
            cell = lambda s: str(s or "").replace("|", "\\|").replace("\n", " ")
            lines.append(f"| {icon} {r.status} | {r.spec} | {cell(r.where)} | {cell(r.raw)} | {cell(r.url)} | {cell(r.detail)} |")
        lines += ["", "❌ fails the check. ⚠️ needs a human look (site blocked the fetch, or no URL to check)."]
    return "\n".join(lines) + "\n"


def run(base_ref: str | None, summary: str | None, include_importer: bool) -> int:
    sources = _plain(load_sources())
    results = check(collect(base_ref), sources, include_importer=include_importer)
    text = report(results)
    print(text)
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text)
    return 1 if any(r.status in FAIL for r in results) else 0
