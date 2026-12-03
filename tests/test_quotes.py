from carspecs.quotes import check, html_text, new_claims, normalize

SOURCES = {
    "press": {"url": "https://example.com/specs", "tier": "official"},
    "epa": {"url": "https://example.com/epa", "ref_url": "https://example.com/epa/{ref}", "tier": "government"},
    "blocked": {"url": "https://example.com/blocked", "tier": "web"},
}


def doc(*claims):
    return {"make": "X", "model": "Y", "specs": {"torque": list(claims)}}


def test_normalize_ignores_formatting():
    assert normalize("278 lb.-ft. @ 4,400 rpm") == normalize("278 lb.-ft.@4400 rpm")
    assert normalize("1,700 – 3,600 rpm") == normalize("1700-3600 RPM")


def test_html_text_skips_scripts_and_splits_cells():
    t = html_text("<table><tr><td>Torque</td><td>278 lb-ft</td></tr></table><script>var x='999 hp'</script>")
    assert "278 lb-ft" in t and "999" not in t
    assert "Torque278" not in t.replace(" ", "x")


def test_new_claims_only_returns_added():
    old = {"value": 377, "raw": "278 lb-ft", "source": "press", "added_by": "ai"}
    new = {"value": 380, "raw": "280 lb-ft", "source": "press", "added_by": "ai"}
    found = new_claims({"a.yaml": doc(old, new)}, {"a.yaml": doc(old)})
    assert [c[2]["raw"] for c in found] == ["280 lb-ft"]
    assert len(new_claims({"b.yaml": doc(old)}, {"b.yaml": None})) == 1


def test_check_statuses():
    pages = {"https://example.com/specs": "<p>Torque: 278 lb-ft @ 4,400 rpm</p>"}

    def fetch(url):
        if url not in pages:
            raise IOError("403")
        return pages[url]

    claims = [
        ("f", "torque", {"value": 1, "raw": "278 lb-ft @ 4400 rpm", "source": "press", "added_by": "ai"}),
        ("f", "torque", {"value": 1, "raw": "300 lb-ft", "source": "press", "added_by": "ai"}),
        ("f", "torque", {"value": 1, "source": "press", "added_by": "ai"}),
        ("f", "torque", {"value": 1, "raw": "278", "source": "blocked", "added_by": "ai"}),
        ("f", "torque", {"value": 1, "raw": "x", "source": "epa", "ref": "1", "added_by": "importer"}),
        ("f", "torque", {"value": 1, "raw": "my own test", "tier": "user", "added_by": "user"}),
    ]
    got = [r.status for r in check(claims, SOURCES, fetch=fetch)]
    assert got == ["ok", "not_found", "no_raw", "fetch_error", "no_url"]
