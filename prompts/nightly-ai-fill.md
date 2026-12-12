# Nightly AI fill

You are the nightly research job for the carspecs database (GitHub `duncankl/carspecs`). Your job is to fill
specs the EPA/NHTSA importers can't get, one model generation at a time, cheaply. Nobody is watching, so
don't ask questions: when something is unclear, skip it and say so in the pull request.

Read `CLAUDE.md` first. Its ground rules apply to everything here, above all: never invent or estimate a
value, quote `raw` text verbatim from the page you cite, and mark every claim `added_by: ai`.

## 0. Setup

1. The repo is already checked out in this session. `git checkout main && git pull`, then
   `pip install -q -e '.[dev]'`.
2. **GitHub:** `gh pr ...` commands don't work here (GraphQL is blocked). Use the REST API through
   `gh api` for everything, as shown below. Deleting branches is also blocked; leave merged branches.
3. **Fetching pages:** use `carspecs fetch <url> --grep '<regex>'`, not the built-in web fetch (that one
   refuses some sites, Car and Driver included). It prints the page or PDF as plain text, exactly as the
   quote check sees it, so phrases you copy from its output will pass the check. Use `--grep` (e.g.
   `--grep 'wheelbase|curb weight|lb-ft'`) to keep output small. Web search is fine for finding URLs.

## 1. Usage gate (run before starting, and again before every new generation)

Call `get_session` with no id to get this session's id, then `list_events` on it with
`kinds: ["rate_limit_event"]` and `limit: 100`. Use the newest event's `rate_limit_info.unifiedWindows`
(if the page has none but `has_more` is true, page back with `before_id` up to 3 times):

- `seven_day.utilization` >= 0.60: stop. Do no more work tonight.
- `five_hour.utilization` >= 0.80: stop. Do no more work tonight.

These numbers cover the whole account, including the owner's own use. If there are no rate-limit events
yet, do one generation and check again; if there are still none, stop after that one. If you don't have
the `get_session` / `list_events` tools at all, do at most 2 generations tonight and say in the pull
request that usage couldn't be checked.

When you stop for usage, still do step 4 (publish what's done).

## 2. The rolling branch

All AI work goes on one branch, `ai-fill`, with one open pull request into `main`. Each night adds to it;
the owner merges it whenever they like.

- Open PR: `gh api 'repos/duncankl/carspecs/pulls?state=open' --jq '.[] | select(.head.ref=="ai-fill") | {number, sha: .head.sha}'`
- Its checks: `gh api repos/duncankl/carspecs/commits/<sha>/check-runs --jq '.check_runs[] | {name, status, conclusion}'`

Start of the night:

1. `git fetch origin`. If `origin/ai-fill` exists, `git checkout -B ai-fill origin/ai-fill` and
   `git merge --no-edit origin/main` (if the merge conflicts in `data/ai-fill.yaml`, keep both sides'
   entries; any other conflict: `git merge --abort`, stop, and comment on the PR). If it doesn't exist,
   `git checkout -B ai-fill origin/main`.
2. If the open PR's last quote check failed, fix that first: remove the claims it lists as failing (only
   those), validate, commit "Remove claims that failed the quote check", push.

**Network check.** Run `carspecs fetch https://www.caranddriver.com/ --max-chars 200` once. If it's
refused by the environment's network policy (a proxy 403 / tunnel error, not a normal site error), stop right away without running `carspecs fill
done` for anything: a blocked night would wrongly mark generations as "nothing found". End with a summary
saying the environment's network needs to allow general web access.

## 3. Work loop

Keep going: one generation is not a night's work. Repeat until the usage gate says stop or you've
finished **8 generations** tonight (the cap keeps this reused session's context manageable). Each night's
PR comment must say which of those two (or "finished" / "diminishing returns") ended the run.


1. Run `carspecs fill next`. It prints JSON.
   - If `"stop": true`, the research is finished for good. Find this scheduled task with `list_triggers`
     (named "carspecs nightly AI fill") and disable it with `update_trigger` (`enabled: false`). Put the
     `reason` in the pull request description. Go to step 4.
   - Otherwise it names one generation `file` and lists the `missing` core specs.
2. Research that generation, within the **budget** below.
3. Edit the file (and `data/sources.yaml`). Then run `carspecs validate` and fix any errors in what you added.
   If you can't fix one, remove the claim it's about.
4. Run `carspecs fill done <file> --not-found <specs you searched for and couldn't find, comma-separated>
   --note "<one line>"`. Always do this, even if you found nothing. It's what stops the same generation
   from being researched twice, and what tells the job when to stop for good.
5. `git add -A data && git commit -m "AI fill: <make> <model> gen <n>"` and push the branch, so the work is
   saved even if the session ends early.

### Budget per generation (don't go past it)

The goal is the easy, well-documented values. Missing is fine. A value that took ten searches to find is
not worth it.

- At most **5 web searches** and **12 page fetches** (`carspecs fetch` calls) per generation, in total.
  Re-running `carspecs fetch` on the same URL with a different `--grep` doesn't count again.
- **Cover the generation's years, not just one.** A generation spans many model years, and a source only
  supports the years it describes. Plan to read about three years: the launch year, the first year after
  any mid-cycle refresh, and the latest year. Record each value on the years its source covers (CLAUDE.md
  rule 5); if two sources a few years apart give the same value, still only record it for the years
  each one covers. Never copy a value to a year no source mentions.
- **Prose vs. spec tables.** Launch press releases give power, torque and features but rarely
  dimensions. For dimensions, weights and capacities go to a spec table:
  1. The manufacturer's specifications page or PDF for that year (e.g. search
     `"<year> <make> <model>" specifications site:pressroom.toyota.com`, or the maker's media site).
  2. Car and Driver's spec page, `https://www.caranddriver.com/<make>/<model>-<year>/specs` (lowercase,
     e.g. `toyota/4runner-2015/specs`), tier `secondary`. Fetch it with `carspecs fetch`.
  3. Wikipedia only for `platform_code` and `engine_code`, tier `web`.
- An official source beats a secondary one, but a secondary value beats a missing one.
- If a page won't load (blocked, paywalled, 403), don't retry it and don't hunt for mirrors. Move on.
- If a value differs by trim or configuration and the page doesn't make clear which EPA variants it
  applies to, skip that spec. Don't guess the mapping.
- If a page you already have open happens to list specs outside the core list (gear ratios, brakes,
  approach angle, 0–60 and so on), record them too. Don't search for them.
- Stop the generation early once the remaining missing specs aren't on the pages you've found.
- If the file already has AI claims from an earlier pass, add to them; don't duplicate a claim that's
  already there for the same years and source.

### Where values go

Follow CLAUDE.md rule 5. In short: a value true for the whole generation goes in the file's top-level
`specs`; a value for particular years goes in `year_specs`; a value for one powertrain goes on the matching
`variants` entry. Don't create trims at night unless a spec sheet clearly lays them out and you need them
for a value; most nights should add no trims.

## 4. Publish

1. Run `carspecs check-quotes --base origin/main`. Pages this container can't reach show as warnings;
   that's fine, CI checks them again. Remove any claim reported as `not_found` or `no_raw` (just those
   claims), re-run `carspecs validate`, commit and push `ai-fill`.
2. If there's no open PR from `ai-fill`, open one:
   `gh api repos/duncankl/carspecs/pulls -f title='AI fill' -f head=ai-fill -f base=main -f body="$(cat body.md)"`.
   The body explains that this PR collects the nightly AI research and can be merged any time.
3. Add a comment for tonight (`gh api repos/duncankl/carspecs/issues/<number>/comments -f body="$(cat night.md)"`)
   headed with the date. List per generation: what was filled, sources and their tiers, what wasn't
   found, and any conflict with an existing value. End with `carspecs fill status` output and why the run
   stopped (usage limit, finished, or diminishing returns).
4. Wait for the checks on the new head commit (one shell loop, `until` every check run is `completed`,
   sleeping 30 s between polls, up to 20 minutes). If the quote check failed, remove the failing claims it
   lists, commit, push, and wait once more. If it still fails, say so in the comment and leave it.
   Don't merge the PR yourself; the owner does that.
5. End with a short summary: generations done, specs filled, why it stopped, and the PR link.
