import pytest

from carspecs.request import NeedsInfo, comment, parse_generations, parse_issue_form, resolve

BODY = """### Make

toyota

### Model

4runner

### Generations (optional)

1996-2002 N180
Gen 4: 2003–2009 (N210)
2025-present

### Two-wheel-drive versions are

Rear-wheel drive (RWD)
"""

ROWS = [{"make": "Toyota", "baseModel": m} for m in ("4Runner", "Tacoma", "Land Cruiser Wagon")] + \
       [{"make": "Ford", "baseModel": "F150"}]


def test_parse_issue_form():
    f = parse_issue_form(BODY)
    assert f["make"] == "toyota" and f["model"] == "4runner"
    assert f["two_wheel_drive"] == "Rear-wheel drive (RWD)"
    assert parse_issue_form("### Make\n\nX\n\n### Generations (optional)\n\n_No response_")["generations"] is None


def test_parse_generations():
    g = parse_generations(parse_issue_form(BODY)["generations"])
    assert [x["years"] for x in g] == [[1996, 2002], [2003, 2009], [2025, None]]
    assert [x["number"] for x in g] == [3, 4, 5]
    assert [x["code"] for x in g] == ["N180", "N210", None]


@pytest.mark.parametrize("text", ["1996-2005\n2003-2009", "sometime in the 90s", "1850-1860", "2010-present\n2015-2020", "Gen 3: 1996-2002\nGen 2: 2003-2009"])
def test_parse_generations_rejects(text):
    with pytest.raises(NeedsInfo):
        parse_generations(text)


def test_resolve_matches_loosely():
    assert resolve("toyota", "4runner", ROWS) == ("Toyota", "4Runner")
    assert resolve("FORD", "F-150", ROWS) == ("Ford", "F150")


def test_resolve_suggests():
    with pytest.raises(NeedsInfo, match="Toyota"):
        resolve("Toyotta", "Tacoma", ROWS)
    with pytest.raises(NeedsInfo, match="Land Cruiser Wagon"):
        resolve("Toyota", "Land Cruiser", ROWS)


def test_needs_info_comment():
    assert "Edit the issue" in comment({"status": "needs_info", "message": "x"})
