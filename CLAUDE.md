# Car Specs: notes for Claude

Read README.md for the data model. This file covers the **optional AI research step**: filling specs the importers can't get.

## Ground rules

1. **Never invent or estimate a value.** Every value needs a source you actually read. If you can't find it, leave it missing. Missing is fine; wrong is not.
2. **Source priority:**
   1. Manufacturer: press release spec sheets (e.g. pressroom.toyota.com), brochures, owner's manuals → tier `official`
   2. Government (EPA, NHTSA, Transport Canada) → `government`
   3. Major automotive press road tests (Car and Driver, MotorTrend, Edmunds) → `secondary`
   4. Anything else (Wikipedia, forums, enthusiast/dealer sites) → `web`, and only when nothing better exists
3. **Mark everything you add with `added_by: ai`.** Never edit or delete claims with `added_by: user` or `added_by: importer`. If you think one is wrong, add a better-sourced claim next to it, explain it in `note`, and tell the user.
4. **Register every source** in `data/sources.yaml` with `title`, `url`, `publisher`, `tier`, `accessed` and, if known, `date`. Use stable ids like `toyota-2015-4runner-press-specs`. Use `ref` on a claim for a page or section.
5. **Store values at the highest level where they're true.** If a spec sheet covers 2014–2019, put shared values in `year_specs` for each of those years, or in generation `specs` if they hold for the whole generation. Trim-specific values go in `trims`. Variant level is for values specific to one EPA powertrain row.
6. **Record values as written.** Put the source's exact text in `raw`, copied verbatim from the page you cite. CI fetches that page and fails if the text isn't there (`carspecs check-quotes`), so quote a short exact phrase such as `278 lb-ft @ 4,400 rpm` rather than a paraphrase. If the value comes from a PDF, cite the PDF's URL. Either convert to the canonical unit yourself or give a `unit:` and let the build convert it. Use only the enum values in `schema/specs.yaml`. If none fits, stop and ask the user instead of guessing.
7. **Power and torque:** use SAE net figures as published for the US market. For hybrids, `power` is engine-only and `system_power` is the combined output.

## Trims

EPA rows are powertrains, not trims. To add trims, define them in the file's `trims:` list:

```yaml
trims:
  - name: Limited
    years: [2010, 2024]
    match: {drive: ["AWD", "4WD (full-time)"]}   # which EPA variants this trim exists for
    specs:
      headlight_source: [{value: LED, raw: "LED low-beam headlights", source: ..., added_by: ai}]
```

Each matching variant then produces one row per trim. A trim with no `match` applies to every variant in its years, so use `match` to avoid creating trim/powertrain combinations that never existed.

## Workflow

```bash
carspecs gaps Toyota 4Runner --generation 5      # what's missing
# research, then edit YAML (or use `carspecs set ... --by ai`)
carspecs validate
carspecs check-quotes --base origin/main          # every quote must appear on its cited page
carspecs build
carspecs gaps Toyota 4Runner --generation 5      # report before/after coverage
```

Finish by telling the user: what you filled in, which sources you used and their tiers, anything you couldn't find, and any conflicts you found.

## Code conventions

- Python 3.10+, no heavy dependencies. Run `pytest -q` after code changes.
- `schema/specs.yaml` is the single source of truth for specs and units. Python and the site both read it, so don't hard-code units elsewhere.
- The site is plain HTML/CSS/JS in `site/`, with no build step.
