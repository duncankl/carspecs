# Car Specs

A car spec database you can filter and sort on any value, with a source for every number.

- **Data** lives in plain YAML files under `data/` (reviewable in git).
- **`carspecs build`** turns it into a SQLite database (`dist/carspecs.sqlite`) and JSON for the website.
- **The website** (`site/`) is static: open it with `carspecs serve`, or host the folder anywhere (GitHub Pages works).

## Setup

```bash
pip install -e '.[dev]'
```

## Adding cars (no AI)

```bash
carspecs add Toyota 4Runner
```

This pulls every US-market record for the model from two government sources:

| Source | What it gives |
|---|---|
| EPA fueleconomy.gov | Every year since 1984 and every engine/transmission/drive combination; cylinders, displacement, turbo/supercharger, fuel, transmission type and gear count, drive type, MPG, EV range, size class, start-stop |
| NHTSA 5-Star Safety Ratings | Star ratings, standard/optional stability control, collision and lane-departure warning |

Each EPA record becomes a **variant** (one year + engine + transmission + drive). EPA doesn't list trims, so trims are added later.

Re-running `add` is safe: it only replaces values it wrote itself. Anything you or the AI added stays.

Before adding a new model, give it generation year ranges in `data/models.yaml`. Without them, everything goes into `unassigned.yaml`.

### Adding many models at once

List them in `data/models.yaml` (generations optional) and push to `main`. The **Sync models** workflow imports every listed model that has no data yet, commits each one as it finishes, and redeploys. Models whose names EPA doesn't know are skipped, and the run summary suggests the right spelling (or add `epa_base_model:` to the entry). Locally:

```bash
carspecs sync              # import listed models with no data yet
carspecs sync --all        # re-import everything (refresh from EPA/NHTSA)
```

### Requests from the website

Anyone with a GitHub account can ask for a model: **Request a vehicle** on the site (or *New issue → Request a vehicle* on GitHub). The `Vehicle request` workflow then:

1. matches the make and model against EPA's list (and replies with close matches if there's no match),
2. adds the model, plus any generation years given in the form, to `data/models.yaml`,
3. runs the same import as `carspecs add`, then validates and builds,
4. commits the result to `main`, redeploys the site, replies on the issue and closes it.

Only government data comes in this way, so there's no review step. Requests run one at a time. To run a request by hand: Actions → Vehicle request → Run workflow, or locally:

```bash
carspecs request --make Toyota --model Tacoma --generations "2016-2023 N300"
```

The detail panel's **Report an error or add a value** link opens a correction issue. Those are handled by hand for now.

## Adding values by hand

```bash
carspecs set toyota-4runner-2015-epa-35123 torque "278 lb-ft @ 4,400 rpm" \
    --source https://pressroom.toyota.com/... --tier official
```

- Units are converted for you. `--level generation` stores the value once for every row in that generation file.
- Row ids are shown in the website's detail panel.
- Or edit the YAML directly. A claim can carry a `unit:` (e.g. `{value: 278, unit: lb-ft, ...}`) and the build converts it.

Then run:

```bash
carspecs validate
```

```bash
carspecs build
```

## Filling in more with AI (optional)

Ask Claude Code in a session on this repo, e.g. *"fill in gen 5 4Runner specs"*. It follows the rules in `CLAUDE.md`: manufacturer sources first, every value cited, every value marked `added_by: ai`. The website marks AI-added values, and **Official/government only** hides anything from press, web or user sources.

### Nightly job

A scheduled Claude session follows [`prompts/nightly-ai-fill.md`](prompts/nightly-ai-fill.md). Each night it:

1. Checks the account's usage and stops at 80% of the 5-hour limit or 60% of the weekly limit.
2. Takes generations one at a time from `carspecs fill next`, newest and most-requested models first, with a small fixed search budget for each.
3. Logs every attempt in `data/ai-fill.yaml`, so no generation is researched twice.
4. Opens a pull request and merges it once the quote check passes.

It turns itself off when every generation has had one pass, or when the last 10 generations averaged under 2 specs filled each (the cars left are poorly documented). `carspecs fill status` shows progress.

## Checks and publishing

Every pull request and every push to `main` runs **CI** (`.github/workflows/ci.yml`): tests, `carspecs validate` and `carspecs build`. On pull requests it also runs the **quote check**:

```bash
carspecs check-quotes --base origin/main
```

It fetches the source of each newly added claim and confirms the claim's `raw` text appears on that page (HTML or PDF). Results:

- ❌ **not_found**: the quoted text isn't on the cited page. Fails the check.
- ❌ **no_raw**: an AI claim with no quote. Fails the check.
- ⚠️ **fetch_error / no_url**: the page couldn't be read (sites often block bots), or the source has no URL. Needs a human look.

Importer claims are skipped. Use `--all` to check every claim.

Every push to `main` also **deploys the site** to GitHub Pages (`.github/workflows/deploy.yml`), including the SQLite download and the mock demo at `/mock/`. `site/data/` is generated, so it isn't committed.

## See what's missing

```bash
carspecs gaps Toyota 4Runner --generation 5
```

## How values are stored

Every spec is a list of **claims**:

```yaml
torque:
  - {value: 377, raw: "278 lb-ft @ 4,400 rpm", source: toyota-2015-4runner-specs, added_by: ai}
  - {value: 380, raw: "280 lb-ft", source: caranddriver-2015-test, added_by: user}
```

- `value` is in the spec's canonical unit (SI: kg, kW, N·m, mm, L; mpg for fuel economy). `raw` is the value exactly as the source wrote it.
- The source's **tier** decides which claim is shown: manufacturer > government > press > web > user. Calculated values count as trusted only when all their inputs are.
- Ties go to the most specific level (variant > trim > year > generation), then the newest source.
- When claims disagree by more than 1%, the site shows **±** and lists all of them in the detail panel.
- All attributes, units, allowed values and sanity ranges are defined in `schema/specs.yaml`. Adding a spec means one edit there.

## Layout

```
schema/specs.yaml        spec registry (attributes, units, enums, tiers)
data/models.yaml         generations, related/competitor models
data/sources.yaml        every source, with tier and URL
data/vehicles/<make>/<model>/gen<N>-<years>.yaml
carspecs/                Python package (importers, validate, build, CLI)
site/                    static website; site/data/ is generated
tests/
```

## Hosting later

The site is static, so friends can use it on GitHub Pages as-is. If you later want other people to *edit* data through the website, add a small API with logins on top of the same SQLite schema. That's an addition, not a rewrite.
