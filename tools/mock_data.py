"""Generate a MOCK dataset of fictional vehicles for testing the website.

Makes, models and numbers are invented (plausible, not real). The output goes to its own
folder and is built with the real pipeline, so the UI sees every feature: inheritance levels,
trims, all source tiers, conflicting claims and AI-added values.

    python tools/mock_data.py            # writes .mock/data, builds into site/mock/
    carspecs-style serve:  python -m http.server -d site 8000  ->  http://localhost:8000/mock/
"""
from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT_DATA = ROOT / ".mock" / "data"
OUT_SITE = ROOT / "site" / "mock"
R = random.Random(42)

# unit helpers -> canonical units
hp = lambda x: round(x * 0.745699872, 1)
lbft = lambda x: round(x * 1.3558179, 1)
inch = lambda x: round(x * 25.4, 1)
lb = lambda x: round(x * 0.45359237, 1)
cuft = lambda x: round(x * 28.316847, 1)
gal = lambda x: round(x * 3.785412, 1)
mph = lambda x: round(x * 1.609344, 1)
ft = lambda x: round(x * 304.8, 0)

GEARS = {
    ("Manual", 5): [3.83, 2.06, 1.43, 1.00, 0.84],
    ("Manual", 6): [3.82, 2.36, 1.69, 1.31, 1.00, 0.82],
    ("Automatic", 5): [3.52, 2.04, 1.40, 1.00, 0.72],
    ("Automatic", 6): [4.04, 2.37, 1.56, 1.16, 0.85, 0.67],
    ("Automatic", 8): [4.71, 3.14, 2.10, 1.67, 1.29, 1.00, 0.84, 0.67],
    ("Automatic", 10): [4.70, 2.99, 2.15, 1.80, 1.52, 1.28, 1.00, 0.85, 0.69, 0.64],
    ("Automated manual / DCT", 7): [3.73, 2.43, 1.68, 1.23, 0.92, 0.75, 0.62],
    ("Single-speed", 1): [9.04],
}

# --------------------------------------------------------------------------- catalog
# Each powertrain: engine + transmission + drives. Each trim: what it changes.
CATALOG = [
    dict(make="Ardent", model="Trailmaster", body="SUV", doors=4, seats=7, cls="Standard Sport Utility Vehicle",
         related=["Ardent Pathline"], competitors=["Okada Ridge", "Halden Summit"],
         gens=[dict(n=4, code="T40", years=(2012, 2018), len=190.2, wb=109.8, wid=75.8, hgt=71.5, wt=4400, plant="Riverton, Ohio"),
               dict(n=5, code="T50", years=(2019, 2025), len=192.1, wb=112.2, wid=77.0, hgt=72.0, wt=4600, plant="Riverton, Ohio")],
         pts=[dict(cyl=6, lay="V", disp=4.0, hp=270, tq=278, prpm=5600, trpm=4400, trans=("Automatic", 5), drives=["RWD", "4WD (part-time)", "4WD (full-time)"], gens=[4]),
              dict(cyl=4, lay="Inline", disp=2.4, hp=278, tq=317, prpm=6000, trpm=(1700, 3600), turbo=True, trans=("Automatic", 8), drives=["RWD", "4WD (part-time)"], gens=[5]),
              dict(cyl=4, lay="Inline", disp=2.4, hp=326, tq=465, prpm=6000, trpm=(1700, 3600), turbo=True, hybrid=True, trans=("Automatic", 8), drives=["4WD (part-time)", "4WD (full-time)"], gens=[5])],
         trims=[dict(name="Base", hl=("Halogen", "Reflector"), wheel=17, tire="P265/70R17", price=0),
                dict(name="Trail", hl=("Halogen", "Projector"), wheel=17, tire="LT265/70R17", price=4500, offroad=True, match={"drive": ["4WD (part-time)"]}),
                dict(name="Limited", hl=("LED", "Projector"), wheel=20, tire="P245/60R20", price=9800, match={"drive": ["RWD", "4WD (full-time)"]})],
         offroad=True, tow=5000),
    dict(make="Ardent", model="Pathline", body="Pickup", doors=4, seats=5, cls="Standard Pickup Trucks",
         related=["Ardent Trailmaster"], competitors=["Halden Workhorse"],
         gens=[dict(n=3, code="P30", years=(2016, 2023), len=212.3, wb=127.4, wid=74.4, hgt=70.6, wt=4450, plant="Coldwater, Texas"),
               dict(n=4, code="P40", years=(2024, 2026), len=213.0, wb=131.9, wid=75.6, hgt=73.2, wt=4600, plant="Coldwater, Texas")],
         pts=[dict(cyl=4, lay="Inline", disp=2.7, hp=159, tq=180, prpm=5200, trpm=3800, trans=("Automatic", 6), drives=["RWD"], gens=[3]),
              dict(cyl=6, lay="V", disp=3.5, hp=278, tq=265, prpm=6000, trpm=4600, trans=("Automatic", 6), drives=["RWD", "4WD (part-time)"], gens=[3]),
              dict(cyl=6, lay="V", disp=3.5, hp=278, tq=265, prpm=6000, trpm=4600, trans=("Manual", 6), drives=["4WD (part-time)"], gens=[3]),
              dict(cyl=4, lay="Inline", disp=2.4, hp=278, tq=317, prpm=6000, trpm=(1700, 3600), turbo=True, trans=("Automatic", 8), drives=["RWD", "4WD (part-time)"], gens=[4])],
         trims=[dict(name="Work", hl=("Halogen", "Reflector"), wheel=16, tire="P245/75R16", price=0),
                dict(name="Off-Road", hl=("LED", "Reflector"), wheel=16, tire="LT265/70R16", price=6200, offroad=True, match={"drive": ["4WD (part-time)"]}),
                dict(name="Premium", hl=("LED", "Projector"), wheel=18, tire="P265/60R18", price=11000)],
         offroad=True, tow=6800),
    dict(make="Corvane", model="Civetta", body="Sedan", doors=4, seats=5, cls="Compact Cars",
         related=["Corvane Strada"], competitors=["Okada Ridge"],
         gens=[dict(n=9, code="C9", years=(2014, 2019), len=179.4, wb=106.3, wid=70.8, hgt=55.7, wt=2850, plant="Alliston, Ontario"),
               dict(n=10, code="C10", years=(2020, 2026), len=184.0, wb=107.7, wid=70.9, hgt=55.7, wt=2950, plant="Greensburg, Indiana")],
         pts=[dict(cyl=4, lay="Inline", disp=2.0, hp=158, tq=138, prpm=6500, trpm=4200, trans=("CVT", None), drives=["FWD"]),
              dict(cyl=4, lay="Inline", disp=2.0, hp=158, tq=138, prpm=6500, trpm=4200, trans=("Manual", 6), drives=["FWD"]),
              dict(cyl=4, lay="Inline", disp=1.5, hp=180, tq=177, prpm=6000, trpm=(1700, 5500), turbo=True, trans=("CVT", None), drives=["FWD"]),
              dict(cyl=4, lay="Inline", disp=2.0, hp=315, tq=310, prpm=6500, trpm=(2600, 4000), turbo=True, trans=("Manual", 6), drives=["FWD"], perf=True, gens=[10])],
         trims=[dict(name="LX", hl=("Halogen", "Reflector"), wheel=16, tire="215/55R16", price=0),
                dict(name="Sport", hl=("LED", "Projector"), wheel=18, tire="235/40R18", price=2400),
                dict(name="Type S", hl=("LED", "Projector"), wheel=19, tire="265/30ZR19", price=21000, match={"power": None})],
         tow=0),
    dict(make="Corvane", model="Strada", body="Sedan", doors=4, seats=5, cls="Midsize Cars",
         related=["Corvane Civetta"], competitors=["Nordvik Volt 3"],
         gens=[dict(n=7, code="S7", years=(2018, 2026), len=192.1, wb=111.4, wid=73.3, hgt=57.1, wt=3300, plant="Marysville, Ohio")],
         pts=[dict(cyl=4, lay="Inline", disp=1.5, hp=192, tq=192, prpm=5500, trpm=(1600, 5000), turbo=True, trans=("CVT", None), drives=["FWD"]),
              dict(cyl=4, lay="Inline", disp=2.0, hp=252, tq=273, prpm=6500, trpm=(1500, 4000), turbo=True, trans=("Automatic", 10), drives=["FWD"]),
              dict(cyl=4, lay="Inline", disp=2.0, hp=143, tq=129, prpm=6200, trpm=4500, hybrid=True, sys_hp=212, trans=("CVT", None), drives=["FWD"])],
         trims=[dict(name="LX", hl=("LED", "Reflector"), wheel=17, tire="225/50R17", price=0),
                dict(name="Touring", hl=("LED", "Projector"), wheel=19, tire="235/40R19", price=9000)],
         tow=0),
    dict(make="Halden", model="Spyder", body="Convertible", doors=2, seats=2, cls="Two Seaters",
         related=[], competitors=["Halden GT"],
         gens=[dict(n=3, code="H3", years=(2010, 2015), len=157.3, wb=91.7, wid=67.7, hgt=49.0, wt=2480, plant="Hiroshima, Japan"),
               dict(n=4, code="H4", years=(2016, 2026), len=154.1, wb=90.9, wid=68.3, hgt=48.8, wt=2340, plant="Hiroshima, Japan")],
         pts=[dict(cyl=4, lay="Inline", disp=2.0, hp=167, tq=140, prpm=7000, trpm=5000, trans=("Manual", 6), drives=["RWD"], gens=[3]),
              dict(cyl=4, lay="Inline", disp=2.0, hp=158, tq=140, prpm=7000, trpm=5000, trans=("Automatic", 6), drives=["RWD"], gens=[3]),
              dict(cyl=4, lay="Inline", disp=2.0, hp=181, tq=151, prpm=7000, trpm=4000, trans=("Manual", 6), drives=["RWD"], gens=[4]),
              dict(cyl=4, lay="Inline", disp=2.0, hp=181, tq=151, prpm=7000, trpm=4000, trans=("Automatic", 6), drives=["RWD"], gens=[4])],
         trims=[dict(name="Sport", hl=("Halogen", "Projector"), wheel=16, tire="195/50R16", price=0),
                dict(name="Club", hl=("LED", "Projector"), wheel=17, tire="205/45R17", price=3200, lsd=True),
                dict(name="Grand Touring", hl=("LED", "Projector"), wheel=17, tire="205/45R17", price=5000)],
         tow=0),
    dict(make="Halden", model="GT", body="Coupe", doors=2, seats=4, cls="Subcompact Cars",
         related=["Halden Spyder"], competitors=[],
         gens=[dict(n=6, code="G6", years=(2015, 2023), len=188.3, wb=107.1, wid=75.4, hgt=53.6, wt=3700, plant="Flat Rock, Michigan"),
               dict(n=7, code="G7", years=(2024, 2026), len=189.4, wb=107.1, wid=75.5, hgt=54.4, wt=3800, plant="Flat Rock, Michigan")],
         pts=[dict(cyl=8, lay="V", disp=5.0, hp=435, tq=400, prpm=7000, trpm=4250, trans=("Manual", 6), drives=["RWD"], perf=True),
              dict(cyl=8, lay="V", disp=5.0, hp=460, tq=420, prpm=7250, trpm=4600, trans=("Automatic", 10), drives=["RWD"], perf=True),
              dict(cyl=4, lay="Inline", disp=2.3, hp=310, tq=350, prpm=5500, trpm=3000, turbo=True, trans=("Automatic", 10), drives=["RWD"])],
         trims=[dict(name="Base", hl=("HID", "Projector"), wheel=18, tire="235/50R18", price=0),
                dict(name="GT Premium", hl=("LED", "Projector"), wheel=19, tire="255/40ZR19", price=8000, lsd=True)],
         tow=0, fuel_premium=True),
    dict(make="Nordvik", model="Volt 3", body="Sedan", doors=4, seats=5, cls="Midsize Cars",
         related=["Nordvik Volt Y"], competitors=["Corvane Strada"],
         gens=[dict(n=1, code="V3", years=(2018, 2023), len=184.8, wb=113.2, wid=72.8, hgt=56.8, wt=3650, plant="Fremont, California"),
               dict(n=2, code="V3H", years=(2024, 2026), len=185.8, wb=113.2, wid=72.8, hgt=56.7, wt=3700, plant="Fremont, California")],
         pts=[dict(ev=True, kw=208, tq=420, kwh=60, rng=272, drives=["RWD"]),
              dict(ev=True, kw=366, tq=493, kwh=79, rng=333, drives=["AWD"]),
              dict(ev=True, kw=460, tq=741, kwh=79, rng=296, drives=["AWD"], perf=True)],
         trims=[dict(name="Standard", hl=("LED", "Projector"), wheel=18, tire="235/45R18", price=0)],
         tow=0),
    dict(make="Nordvik", model="Volt Y", body="SUV", doors=4, seats=7, cls="Small Sport Utility Vehicle",
         related=["Nordvik Volt 3"], competitors=["Okada Ridge"],
         gens=[dict(n=1, code="VY", years=(2020, 2026), len=187.0, wb=113.8, wid=75.6, hgt=63.9, wt=4200, plant="Austin, Texas")],
         pts=[dict(ev=True, kw=220, tq=420, kwh=60, rng=260, drives=["RWD"]),
              dict(ev=True, kw=378, tq=510, kwh=79, rng=310, drives=["AWD"])],
         trims=[dict(name="Standard", hl=("LED", "Projector"), wheel=19, tire="255/45R19", price=0),
                dict(name="Performance", hl=("LED", "Projector"), wheel=21, tire="255/35R21", price=6000, match={"drive": ["AWD"]})],
         tow=3500),
    dict(make="Okada", model="Ridge", body="SUV", doors=4, seats=5, cls="Small Sport Utility Vehicle",
         related=[], competitors=["Ardent Trailmaster", "Nordvik Volt Y"],
         gens=[dict(n=5, code="RA5", years=(2017, 2022), len=180.6, wb=104.7, wid=73.0, hgt=66.1, wt=3500, plant="Georgetown, Kentucky"),
               dict(n=6, code="RA6", years=(2023, 2026), len=180.9, wb=105.9, wid=73.4, hgt=67.0, wt=3600, plant="Georgetown, Kentucky")],
         pts=[dict(cyl=4, lay="Inline", disp=2.5, hp=203, tq=184, prpm=6600, trpm=5000, trans=("Automatic", 8), drives=["FWD", "AWD"]),
              dict(cyl=4, lay="Inline", disp=2.5, hp=176, tq=163, prpm=5700, trpm=(3600, 5200), hybrid=True, sys_hp=219, trans=("CVT", None), drives=["AWD"]),
              dict(cyl=4, lay="Flat", disp=2.5, hp=182, tq=176, prpm=5800, trpm=4400, trans=("CVT", None), drives=["AWD"], gens=[6])],
         trims=[dict(name="LE", hl=("Halogen", "Reflector"), wheel=17, tire="225/65R17", price=0),
                dict(name="XLE", hl=("LED", "Reflector"), wheel=18, tire="235/60R18", price=3100),
                dict(name="Adventure", hl=("LED", "Projector"), wheel=19, tire="235/55R19", price=6800, match={"drive": ["AWD"]})],
         tow=1500),
    dict(make="Halden", model="Workhorse", body="Pickup", doors=4, seats=6, cls="Standard Pickup Trucks",
         related=[], competitors=["Ardent Pathline"],
         gens=[dict(n=13, code="W13", years=(2015, 2020), len=231.9, wb=145.0, wid=79.9, hgt=75.6, wt=4950, plant="Dearborn, Michigan"),
               dict(n=14, code="W14", years=(2021, 2026), len=231.7, wb=145.4, wid=79.9, hgt=77.2, wt=5050, plant="Dearborn, Michigan")],
         pts=[dict(cyl=6, lay="V", disp=3.5, hp=400, tq=500, prpm=6000, trpm=3100, turbo=True, trans=("Automatic", 10), drives=["RWD", "4WD (part-time)"]),
              dict(cyl=8, lay="V", disp=5.0, hp=400, tq=410, prpm=6000, trpm=4250, trans=("Automatic", 10), drives=["RWD", "4WD (part-time)"]),
              dict(cyl=6, lay="V", disp=3.0, hp=250, tq=440, prpm=3250, trpm=1750, diesel=True, trans=("Automatic", 10), drives=["4WD (part-time)"], gens=[14])],
         trims=[dict(name="XL", hl=("Halogen", "Reflector"), wheel=17, tire="245/70R17", price=0),
                dict(name="Lariat", hl=("LED", "Reflector"), wheel=20, tire="275/60R20", price=14000),
                dict(name="Desert", hl=("LED", "Projector"), wheel=17, tire="LT315/70R17", price=26000, offroad=True, match={"drive": ["4WD (part-time)"]})],
         offroad=True, tow=13000),
]

MAGS = {"rtj": "The Road Test Journal", "ww": "Wheelbase Weekly"}


# --------------------------------------------------------------------------- helpers
def claim(value, source, raw=None, **kw):
    c = {"value": value, "source": source, "added_by": kw.pop("added_by", "importer" if source.startswith("mock-gov") else "user")}
    if raw is not None:
        c["raw"] = raw
    c.update(kw)
    return [c]


def drive_note(d):
    return {"RWD": "2WD", "FWD": "FWD", "AWD": "AWD"}.get(d, "4WD")


def build_catalog():
    sources = {
        "mock-gov-epa": {"title": "Mock EPA fuel economy record", "publisher": "Mock government agency",
                         "url": "https://example.org/mock-epa", "ref_url": "https://example.org/mock-epa/{ref}", "tier": "government"},
        "mock-gov-ncap": {"title": "Mock NHTSA-style crash rating", "publisher": "Mock government agency",
                          "url": "https://example.org/mock-ncap", "tier": "government"},
        "mock-forum": {"title": "OwnersForum thread (mock)", "publisher": "ownersforum.example", "url": "https://example.com/forum", "tier": "web"},
        "mock-wiki": {"title": "Car wiki page (mock)", "publisher": "carwiki.example", "url": "https://example.com/wiki", "tier": "web"},
    }
    models = {}
    files = []
    for m in CATALOG:
        mk, md = m["make"], m["model"]
        models.setdefault(mk, {})[md] = {
            "related": m["related"] or None, "competitors": m["competitors"] or None,
            "generations": [{"number": g["n"], "code": g["code"], "years": list(g["years"])} for g in m["gens"]]}
        for g in m["gens"]:
            sid = f"mock-{mk}-{md}-gen{g['n']}-specs".lower().replace(" ", "-")
            sources[sid] = {"title": f"{g['years'][0]} {mk} {md} specifications (mock)", "publisher": mk,
                            "url": f"https://example.com/{mk.lower()}/press/{g['years'][0]}", "tier": "official",
                            "date": f"{g['years'][0] - 1}-09-15"}
            sid2 = sid.replace("-specs", "-refresh")
            mid = (g["years"][0] + g["years"][1]) // 2 + 1
            sources[sid2] = {"title": f"{mid} {mk} {md} refresh press kit (mock)", "publisher": mk,
                             "url": f"https://example.com/{mk.lower()}/press/{mid}", "tier": "official", "date": f"{mid - 1}-08-01"}
            for k, name in MAGS.items():
                sources[f"mock-{k}-{mk}-{md}-{g['n']}".lower().replace(" ", "-")] = {
                    "title": f"{name}: {g['years'][0]} {mk} {md} road test (mock)", "publisher": name,
                    "url": f"https://example.com/{k}/{mk.lower()}-{g['n']}", "tier": "secondary"}
            files.append((m, g, sid, sid2))
    return sources, models, files


def gen_file(m, g, sid, sid2):
    mk, md = m["make"], m["model"]
    y0, y1 = g["years"]
    is_ev = all(p.get("ev") for p in m["pts"])
    gspecs = {
        "body_style": claim(m["body"], sid), "doors": claim(m["doors"], sid), "seats": claim(m["seats"], sid, f"Seating for up to {m['seats']}"),
        "platform_code": claim(g["code"], sid), "assembly_plant": claim(g["plant"], sid),
        "length": claim(inch(g["len"]), sid, f"{g['len']} in."), "width": claim(inch(g["wid"]), sid, f"{g['wid']} in."),
        "height": claim(inch(g["hgt"]), sid, f"{g['hgt']} in."), "wheelbase": claim(inch(g["wb"]), sid, f"{g['wb']} in."),
        "track_front": claim(inch(round(g["wid"] * 0.84, 1)), sid), "track_rear": claim(inch(round(g["wid"] * 0.845, 1)), sid),
        "turning_circle": claim(ft(round(g["wb"] / 3.0, 1)), sid, f"{round(g['wb'] / 3.0, 1)} ft"),
        "suspension_front": claim("Double wishbone" if m["body"] in ("SUV", "Pickup") else "MacPherson strut", sid),
        "suspension_rear": claim("4-link solid axle" if m.get("offroad") else "Multi-link", sid),
        "steering": claim("Rack-and-pinion (hydraulic)" if y0 < 2015 else "Rack-and-pinion (electric)", sid),
        "brakes_front": claim("Ventilated disc", sid), "brakes_rear": claim("Ventilated disc" if g["wt"] > 3200 else "Solid disc", sid),
        "rotor_front": claim(inch(13.3 if g["wt"] > 3500 else 11.1), sid),
        "bolt_pattern": claim("6x139.7" if m.get("offroad") else "5x114.3", "mock-wiki", added_by="ai"),
        "cargo_volume": claim(cuft({"SUV": 38.9, "Pickup": 0, "Sedan": 14.8, "Coupe": 13.5, "Convertible": 4.6}[m["body"]] or 1), sid),
        "esc": claim("Standard", "mock-gov-ncap", added_by="importer"),
        "iihs_award": claim(R.choice(["Top Safety Pick", "Top Safety Pick+", "None"]), sid2, added_by="ai"),
    }
    if m["body"] == "Pickup":
        del gspecs["cargo_volume"]
    if m["body"] == "SUV":
        gspecs["cargo_volume_max"] = claim(cuft(round(g["len"] * 0.46, 1)), sid)
    if not is_ev:
        gspecs["fuel_tank"] = claim(gal(round(g["wt"] / 190, 1)), sid, f"{round(g['wt'] / 190, 1)} gal")
    if m.get("offroad"):
        gspecs["approach_angle"] = claim(33.0, sid)
        gspecs["departure_angle"] = claim(26.0, sid)
        gspecs["breakover_angle"] = claim(21.0, sid)
        gspecs["ground_clearance"] = claim(inch(9.0), sid, "9.0 in.")
        gspecs["transfer_case"] = claim("Part-time 2-speed", sid)
        gspecs["low_range_ratio"] = claim(2.566, "mock-forum", "2.566:1")
    # a mid-generation refresh: newer official source overrides some values for later years
    mid = (y0 + y1) // 2 + 1
    year_specs = {}
    for y in range(y0, y1 + 1):
        ys = {"msrp": claim(round(28000 + g["wt"] * 4 + (y - y0) * 650, -1), sid2 if y >= mid else sid)}
        if y >= mid:
            ys["height"] = claim(inch(g["hgt"] + 0.3), sid2, f"{g['hgt'] + 0.3} in.")
        year_specs[y] = ys

    trims = []
    for t in m["trims"]:
        ts = {"headlight_source": claim(t["hl"][0], sid), "headlight_optics": claim(t["hl"][1], sid),
              "wheel_diameter": claim(inch(t["wheel"]), sid, f"{t['wheel']}-in. alloy"),
              "tire_size_front": claim(t["tire"], sid), "tire_size_rear": claim(t["tire"], sid),
              "fog_lights": claim("LED" if t["hl"][0] == "LED" else ("Halogen" if t["price"] else "None"), sid),
              "spare_tire": claim("Full-size matching" if m.get("offroad") else ("None (repair kit)" if is_ev else "Compact"), sid)}
        if t.get("offroad"):
            ts["rear_diff"] = claim("Locking (selectable)", sid, "Electronic locking rear differential")
            ts["ground_clearance"] = claim(inch(9.6), sid, "9.6 in.")
            ts["approach_angle"] = claim(33.0 + 2.5, sid)
        if t.get("lsd"):
            ts["rear_diff"] = claim("Limited-slip (Torsen/helical)", sid)
        trim = {"name": t["name"], "specs": ts}
        if t.get("match") and "power" not in t["match"]:
            trim["match"] = t["match"]
        trims.append(trim)

    variants = []
    vid = 1000 * g["n"]
    for y in range(y0, y1 + 1):
        for pi, p in enumerate(m["pts"]):
            if "gens" in p and g["n"] not in p["gens"]:
                continue
            for d in p["drives"]:
                vid += 1
                ref = f"{mk[:2].upper()}{y}{vid}"
                epa = lambda v, raw=None: claim(v, "mock-gov-epa", raw, ref=ref, added_by="importer")
                s = {}
                wt = g["wt"] + (150 if d not in ("RWD", "FWD") else 0) + (250 if p.get("hybrid") else 0) + (400 if p.get("ev") and p["kwh"] > 70 else 0)
                if p.get("ev"):
                    hpv = round(p["kw"] / 0.7457)
                    s.update(powertrain_type=epa("Electric"), fuel_type=epa("Electricity"),
                             motor_power=claim(p["kw"], sid, f"{p['kw']} kW"), power=claim(p["kw"], sid, f"{hpv} hp"),
                             torque=claim(p["tq"], sid, f"{p['tq']} N·m"), battery_capacity=claim(p["kwh"], sid, f"{p['kwh']} kWh"),
                             battery_chemistry=claim("NCA lithium-ion" if p["kwh"] > 70 else "LFP lithium-ion", "mock-forum"),
                             range=epa(mph(p["rng"]), f"{p['rng']} mi"),
                             transmission_type=epa("Single-speed"), gears=epa(1), gear_ratios=claim(GEARS[("Single-speed", 1)], sid))
                    mpge = round(140 - wt / 60 - (10 if d == "AWD" else 0))
                    s.update(mpg_city=epa(mpge + 8, f"{mpge + 8} MPGe"), mpg_highway=epa(mpge - 8, f"{mpge - 8} MPGe"), mpg_combined=epa(mpge, f"{mpge} MPGe"))
                    hp_eff = hpv
                else:
                    pt = "Hybrid" if p.get("hybrid") else "Gasoline/diesel"
                    s.update(powertrain_type=epa(pt), cylinders=epa(p["cyl"]), displacement=epa(p["disp"], f"{p['disp']} L"),
                             aspiration=epa("Turbocharged" if p.get("turbo") or p.get("diesel") else "Naturally aspirated"),
                             fuel_type=epa("Diesel" if p.get("diesel") else "Gasoline"),
                             engine_layout=claim(p["lay"], sid), valvetrain=claim("DOHC", sid), valves_per_cylinder=claim(4, sid),
                             power=claim(hp(p["hp"]), sid, f"{p['hp']} hp @ {p['prpm']:,} rpm"),
                             power_rpm=claim(p["prpm"], sid),
                             torque=claim(lbft(p["tq"]), sid, f"{p['tq']} lb-ft"),
                             compression_ratio=claim(9.8 if p.get("turbo") else (16.0 if p.get("diesel") else 11.8), sid),
                             fuel_injection=claim("Direct injection" if y >= 2016 else "Port injection", sid),
                             engine_code=claim(f"{mk[0]}{p['cyl']}{int(p['disp'] * 10)}{'T' if p.get('turbo') else ''}", "mock-wiki", added_by="ai"),
                             redline=claim(p["prpm"] + 500, "mock-forum", added_by="user"))
                    if not p.get("diesel"):
                        s["fuel_grade"] = epa("Premium" if m.get("fuel_premium") or p.get("perf") else "Regular")
                    trpm = p["trpm"]
                    s["torque_rpm"] = [dict(value=trpm[0], value_max=trpm[1], source=sid, added_by="user")] if isinstance(trpm, tuple) else claim(trpm, sid)
                    bore = round((p["disp"] * 1e6 / p["cyl"] / 0.785 / 1.0) ** (1 / 3), 1)
                    s["bore"] = claim(bore, sid, f"{bore} mm")
                    s["stroke"] = claim(round(p["disp"] * 1e6 / p["cyl"] / (0.785398 * bore ** 2), 1), sid)
                    if p.get("hybrid"):
                        sys_hp = p.get("sys_hp", p["hp"])
                        s["system_power"] = claim(hp(sys_hp), sid, f"{sys_hp} hp combined")
                        s["battery_capacity"] = claim(1.6, sid)
                        s["battery_chemistry"] = claim("Lithium-ion", sid)
                    tt, n = p["trans"]
                    s["transmission_type"] = epa(tt, f"{tt} {n or ''}".strip())
                    if n:
                        s["gears"] = epa(n)
                        ratios = GEARS[(tt, n)]
                        s["gear_ratios"] = claim(ratios, sid if pi % 2 == 0 else "mock-forum", added_by="ai" if pi % 2 else "user")
                        s["reverse_ratio"] = claim(round(ratios[0] * 0.92, 2), sid)
                    s["final_drive"] = claim(R.choice([3.73, 3.909, 4.10, 3.15, 3.55]), sid)
                    hp_eff = p.get("sys_hp", p["hp"])
                    base = 52 - hp_eff * 0.045 - (wt - 2500) * 0.0045
                    if p.get("hybrid"):
                        base += 12
                    if p.get("diesel"):
                        base += 4
                    if d not in ("RWD", "FWD"):
                        base -= 1.5
                    if tt == "Manual":
                        base -= 1
                    comb = max(12, round(base - (y - y0) * 0.1))
                    s.update(mpg_city=epa(comb - 3, f"{comb - 3} mpg"), mpg_highway=epa(comb + 4, f"{comb + 4} mpg"), mpg_combined=epa(comb, f"{comb} mpg"))
                    s["start_stop"] = epa(y >= 2018)
                s["drive"] = epa(d)
                s["epa_size_class"] = epa(f"{m['cls']}" + (f" {drive_note(d)}" if m["body"] in ("SUV", "Pickup") else ""))
                s["curb_weight"] = claim(lb(wt), sid, f"{wt:,} lbs")
                if R.random() < 0.15:  # a web source that disagrees with the manufacturer
                    s["curb_weight"] += claim(lb(wt + R.choice([-120, 90, 160])), "mock-forum", "weighed at a scale", added_by="user")
                s["weight_dist_front"] = claim(round(R.uniform(50, 59), 0) if m["body"] != "Pickup" else 57, "mock-wiki")
                if m["tow"]:
                    s["towing"] = claim(lb(m["tow"] - (1000 if p.get("disp", 3) < 2.8 and m["body"] == "Pickup" else 0)), sid)
                    if m["body"] == "Pickup":
                        s["payload"] = claim(lb(R.choice([1440, 1655, 1985, 2240])), sid)
                        s["gvwr"] = claim(lb(wt + 1700), sid)
                if d == "4WD (full-time)":
                    s["center_diff"] = claim("Limited-slip (Torsen/helical)", sid, "Torsen locking center differential")
                elif d == "AWD":
                    s["center_diff"] = claim("Electronic clutch coupling", sid)
                elif d == "4WD (part-time)":
                    s["center_diff"] = claim("None", sid)
                # performance: road tests, sometimes two magazines that disagree
                t60 = round(max(2.3, 1.0 + 0.33 * wt / hp_eff - (1.2 if p.get("ev") else 0)), 1)
                mag_ids = [f"mock-{k}-{mk}-{md}-{g['n']}".lower().replace(" ", "-") for k in MAGS]
                if y in (y0, mid) or p.get("perf"):
                    s["zero_to_60"] = claim(t60, mag_ids[0], f"{t60} sec")
                    if R.random() < 0.5:
                        s["zero_to_60"] += claim(round(t60 + R.choice([-0.3, 0.2, 0.4]), 1), mag_ids[1], added_by="ai")
                    s["quarter_mile"] = claim(round(t60 * 1.55 + 4.6, 1), mag_ids[0])
                    s["quarter_mile_speed"] = claim(mph(round(1250 / t60 ** 0.85 / 5.5, 0)), mag_ids[0])
                    s["braking_60_0"] = claim(ft(R.choice([108, 115, 122, 131, 142])), mag_ids[1], added_by="ai")
                    s["top_speed"] = claim(mph(R.choice([112, 124, 130, 145, 155, 162])), sid)
                if y >= 2011:
                    s["nhtsa_overall"] = claim(R.choice([4, 5, 5]), "mock-gov-ncap", added_by="importer")
                    s["nhtsa_frontal"] = claim(R.choice([4, 5]), "mock-gov-ncap", added_by="importer")
                    s["nhtsa_side"] = claim(5, "mock-gov-ncap", added_by="importer")
                    s["nhtsa_rollover"] = claim(3 if m["body"] in ("SUV", "Pickup") else R.choice([4, 5]), "mock-gov-ncap", added_by="importer")
                    s["ncap_method"] = claim("2011+", "mock-gov-ncap", added_by="importer")
                    s["forward_collision_warning"] = claim("Standard" if y >= 2018 else "Optional", "mock-gov-ncap", added_by="importer")
                    s["lane_departure_warning"] = claim("Standard" if y >= 2019 else "Not available", "mock-gov-ncap", added_by="importer")
                if y0 <= 2015 and R.random() < 0.1:
                    s["emissions_cert"] = claim("California", "mock-gov-epa", added_by="importer")
                label_eng = "Electric" if p.get("ev") else f"{p['disp']:.1f}L {p['cyl']}-cyl" + (" turbo" if p.get("turbo") else "") + (" hybrid" if p.get("hybrid") else "") + (" diesel" if p.get("diesel") else "")
                tt, n = ("Single-speed", 1) if p.get("ev") else p["trans"]
                label = f"{label_eng} · {tt}{f' {n}-spd' if n and not p.get('ev') else ''} · {d}"
                # trims: a "Type S"-style trim that only exists on the performance powertrain
                v = {"id": f"mock-{vid}", "year": y, "label": label, "specs": s}
                perf_trims = [t["name"] for t in m["trims"] if t.get("match") and "power" in t["match"]]
                if perf_trims:
                    v["trims"] = perf_trims if p.get("perf") else [t["name"] for t in m["trims"] if t["name"] not in perf_trims
                                                                      and (not t.get("match") or d in t["match"].get("drive", [d]))]
                variants.append(v)
    doc = {"make": mk, "model": md, "region": "US",
           "generation": {"number": g["n"], "code": g["code"], "years": [y0, y1]},
           "specs": gspecs, "year_specs": year_specs, "trims": trims, "variants": variants}
    return doc


def main():
    if OUT_DATA.parent.exists():
        shutil.rmtree(OUT_DATA.parent)
    sources, models, files = build_catalog()
    (OUT_DATA / "vehicles").mkdir(parents=True)
    dump = lambda obj, p: p.write_text(yaml.safe_dump(obj, sort_keys=False, allow_unicode=True, width=200))
    dump(sources, OUT_DATA / "sources.yaml")
    dump(models, OUT_DATA / "models.yaml")
    for m, g, sid, sid2 in files:
        d = OUT_DATA / "vehicles" / m["make"].lower() / m["model"].lower().replace(" ", "-")
        d.mkdir(parents=True, exist_ok=True)
        dump(gen_file(m, g, sid, sid2), d / f"gen{g['n']}.yaml")
    # site copy with its own data folder
    if OUT_SITE.exists():
        shutil.rmtree(OUT_SITE)
    OUT_SITE.mkdir(parents=True)
    for f in ("index.html", "app.js", "style.css"):
        shutil.copy(ROOT / "site" / f, OUT_SITE / f)
    env = dict(os.environ, CARSPECS_DATA=str(OUT_DATA), CARSPECS_SITE_DATA=str(OUT_SITE / "data"),
               CARSPECS_DIST=str(OUT_DATA.parent / "dist"), CARSPECS_MOCK="1")
    for cmd in (["validate"], ["build"]):
        r = subprocess.run([sys.executable, "-m", "carspecs.cli", *cmd], env=env, cwd=ROOT)
        if r.returncode:
            sys.exit(r.returncode)
    print(f"mock site: {OUT_SITE}")


if __name__ == "__main__":
    main()
