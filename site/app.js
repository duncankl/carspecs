"use strict";
/* Car Specs browser. Reads data/*.json produced by `carspecs build`. No dependencies. */

const S = {
  rows: [], groups: [], specs: {}, tiers: [], sources: {}, models: {}, unitInfo: {},
  fields: [], fieldMap: {},
  filters: {},            // key -> {set: [values]} | {min, max} (canonical units)
  q: "", sort: { key: "year", dir: 1 }, cols: null, units: "us", trusted: false,
  shown: 300, selected: null, compare: [], groupOpen: {}, openFacets: null, showSparse: new Set(),
  expanded: new Set(), claims: {}, facetQuery: "",
};
const DEFAULT_COLS = ["year", "make", "model", "gen", "trim", "variant", "engine_config", "displacement",
  "power", "torque", "drive", "transmission_type", "gears", "mpg_combined", "curb_weight",
  "headlight_source", "nhtsa_overall"];
// Filter boxes open by default; the rest start collapsed.
const DEFAULT_OPEN = ["make", "model", "year", "msrp", "powertrain_type", "cylinders", "drive", "transmission_type"];
// One mark per source tier, used in the table, the detail panel and the legend.
const TIER_MARK = { official: "M", government: "G", secondary: "P", web: "W", user: "U", derived: "C" };
// Specs that fewer than this share of the current results have a value for go behind "more specs".
const SPARSE = 0.25;
const NONE = "__none__";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const NUMERIC = new Set(["number", "integer", "ratio"]);

// ---------------------------------------------------------------- loading
async function load() {
  const get = (p) => fetch(p).then((r) => { if (!r.ok) throw new Error(p); return r.json(); });
  const [rows, specs, sources, models, meta] = await Promise.all([
    get("data/vehicles.json"), get("data/specs.json"), get("data/sources.json"), get("data/models.json"),
    get("data/meta.json").catch(() => ({}))]);
  S.repo = meta.repo || null;
  if (S.repo) {
    const a = $("#request-link");
    a.href = issueUrl("request-vehicle.yml", {});
    a.hidden = false;
  }
  if (meta.mock) document.body.insertAdjacentHTML("afterbegin",
    `<div class="mock-banner">MOCK DATA: fictional vehicles and made-up numbers, for testing the interface only</div>`);
  S.rows = rows; S.groups = specs.groups; S.tiers = specs.tiers; S.sources = sources; S.models = models;
  for (const [dim, units] of Object.entries(specs.units))
    for (const [k, u] of Object.entries(units)) S.unitInfo[k] = { ...u, dim };
  buildFields();
  readHash();
  bind();
  render();
}

function genLabel(r) {
  if (r.gen == null) return null;
  const n = r.gen, sfx = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
  return `${n}${sfx} gen` + (r.gen_code ? ` (${r.gen_code})` : "");
}

function buildFields() {
  const id = [
    { key: "make", label: "Make", type: "category", get: (r) => r.make },
    { key: "model", label: "Model", type: "category", get: (r) => r.model },
    { key: "year", label: "Year", type: "integer", plain: true, get: (r) => r.year },
    { key: "gen", label: "Generation", type: "category", get: genLabel, sortGet: (r) => r.gen },
    { key: "trim", label: "Trim", type: "category", get: (r) => r.trim },
    { key: "variant", label: "Variant", type: "text", get: (r) => r.variant },
  ];
  S.fields = [];
  for (const g of S.groups) {
    const fs = [];
    if (g.key === "identity") for (const f of id) fs.push({ ...f, group: g.key });
    for (const sp of g.specs) {
      S.specs[sp.key] = sp;
      fs.push({ key: sp.key, label: sp.label, type: sp.type, spec: sp, group: g.key, get: (r) => specValue(r, sp.key) });
    }
    g.fields = fs;
    S.fields.push(...fs);
  }
  for (const f of S.fields) {
    S.fieldMap[f.key] = f;
    f.count = S.rows.reduce((n, r) => n + (f.get(r) != null ? 1 : 0), 0);
  }
}

function specValue(r, key) {
  if (S.trusted && r.u && key in r.u) return r.u[key];
  const v = r.v[key];
  return v === undefined ? null : v;
}

// ---------------------------------------------------------------- units & formatting
function convert(v, from, to) {
  if (from === to || !from || !to) return v;
  const a = S.unitInfo[from], b = S.unitInfo[to];
  const base = a.inverse ? a.factor / v : v * a.factor;
  return b.inverse ? b.factor / base : base / b.factor;
}
function displayOf(f) {
  const d = f.spec && f.spec.display;
  return d ? d[S.units] : null;
}
function unitLabel(f) {
  const d = displayOf(f);
  if (!d) return "";
  return S.unitInfo[d.unit].label;
}
function trimRatio(x) {
  let s = x.toFixed(3);
  if (s.endsWith("0")) s = s.slice(0, -1);
  return s;
}
function fmtNum(f, v, withUnit) {
  if (f.type === "ratio") return trimRatio(v) + (withUnit ? ":1" : "");
  const d = displayOf(f);
  if (!d) return f.plain ? String(v) : v.toLocaleString("en-US");
  const x = convert(v, f.spec.unit, d.unit);
  const txt = x.toLocaleString("en-US", { minimumFractionDigits: d.decimals, maximumFractionDigits: d.decimals });
  if (d.unit === "USD") return "$" + txt;
  if (d.unit === "pct") return txt + "%";
  if (!withUnit) return txt;
  const lab = S.unitInfo[d.unit].label;
  return lab === "°" ? txt + "°" : `${txt} ${lab}`;
}
function fmt(f, v, withUnit = false) {
  if (v == null) return "";
  if (f.type === "boolean") return v ? "Yes" : "No";
  if (f.type === "list") return v.map(trimRatio).join(" / ");
  if (NUMERIC.has(f.type)) {
    if (Array.isArray(v)) return fmtNum(f, v[0], false) + "–" + fmtNum(f, v[1], withUnit);
    return fmtNum(f, v, withUnit);
  }
  return String(v);
}
function sortVal(f, r) {
  const v = f.sortGet ? f.sortGet(r) : f.get(r);
  if (v == null) return null;
  if (Array.isArray(v)) return f.type === "list" ? v[0] : v[0];
  if (f.spec && f.type === "enum") return f.spec.values.indexOf(v);
  const d = displayOf(f);
  if (d && S.unitInfo[d.unit].inverse) return -v;   // L/100km: sort by the number shown
  return v;
}
function toDisplay(f, v) {   // canonical -> number shown in range inputs
  const d = displayOf(f);
  if (!d || v == null) return v;
  return +convert(v, f.spec.unit, d.unit).toFixed(Math.max(d.decimals, 1));
}
function fromDisplay(f, v) {
  const d = displayOf(f);
  if (!d || v == null) return v;
  return convert(v, d.unit, f.spec.unit);
}

// ---------------------------------------------------------------- filtering
function isSetField(f) { return ["category", "enum", "boolean"].includes(f.type); }
function isRangeField(f) { return NUMERIC.has(f.type); }

function passes(f, flt, r) {
  const v = f.get(r);
  if (flt.set) {
    if (v == null) return flt.set.includes(NONE);
    return flt.set.includes(f.type === "boolean" ? String(v) : v);
  }
  if (v == null) return false;
  let lo = Array.isArray(v) ? v[0] : v, hi = Array.isArray(v) ? v[1] : v;
  // mpg-style inverse units flip min/max in metric, so compare in canonical
  const eps = 1e-9;
  if (flt.min != null && hi < flt.min - eps) return false;
  if (flt.max != null && lo > flt.max + eps) return false;
  return true;
}

function matchesQuery(r, terms) {
  if (!terms.length) return true;
  const hay = r._hay || (r._hay = [r.year, r.make, r.model, r.trim, r.variant, genLabel(r)].join(" ").toLowerCase());
  return terms.every((t) => hay.includes(t));
}

function filterRows() {
  const terms = S.q.toLowerCase().split(/\s+/).filter(Boolean);
  const active = Object.entries(S.filters).map(([k, flt]) => [S.fieldMap[k], flt, k]).filter(([f]) => f);
  const out = [];
  const counts = {};   // key -> Map(value -> n), computed with all *other* filters applied
  const bump = (f, r) => {
    const m = counts[f.key] || (counts[f.key] = new Map());
    let v = f.get(r);
    v = v == null ? NONE : f.type === "boolean" ? String(v) : v;
    m.set(v, (m.get(v) || 0) + 1);
  };
  const setFields = S.fields.filter(isSetField);
  const ranges = {};   // key -> [min, max] of rows passing other filters
  const rangeFields = S.fields.filter(isRangeField);
  const bumpRange = (f, r) => {
    const v = f.get(r);
    if (v == null) return;
    const lo = Array.isArray(v) ? v[0] : v, hi = Array.isArray(v) ? v[1] : v;
    const cur = ranges[f.key];
    if (!cur) ranges[f.key] = [lo, hi]; else { if (lo < cur[0]) cur[0] = lo; if (hi > cur[1]) cur[1] = hi; }
  };
  for (const r of S.rows) {
    if (!matchesQuery(r, terms)) continue;
    let failed = null, nfail = 0;
    for (const [f, flt] of active) {
      if (!passes(f, flt, r)) { nfail++; failed = f; if (nfail > 1) break; }
    }
    if (nfail === 0) {
      out.push(r);
      for (const f of setFields) bump(f, r);
      for (const f of rangeFields) bumpRange(f, r);
    } else if (nfail === 1) {
      if (isSetField(failed)) bump(failed, r); else bumpRange(failed, r);
    }
  }
  return { rows: out, counts, ranges };
}

function sortRows(rows) {
  const f = S.fieldMap[S.sort.key] || S.fieldMap.year;
  const dir = S.sort.dir;
  const tie = (a, b) => (a.make < b.make ? -1 : a.make > b.make ? 1 : 0) || (a.model < b.model ? -1 : a.model > b.model ? 1 : 0)
    || a.year - b.year || String(a.trim || "").localeCompare(String(b.trim || "")) || a.variant.localeCompare(b.variant);
  return rows.slice().sort((a, b) => {
    const x = sortVal(f, a), y = sortVal(f, b);
    if (x == null && y == null) return tie(a, b);
    if (x == null) return 1;           // missing always last
    if (y == null) return -1;
    const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true });
    return c * dir || tie(a, b);
  });
}

// ---------------------------------------------------------------- rendering
function render() {
  const { rows, counts, ranges } = filterRows();
  S.lastRows = sortRows(rows);
  renderFacets(counts, ranges);
  renderActive();
  renderTable();
  renderCompareBar();
  if (S.selected) renderDetail(); else $("#detail").hidden = true;
  $("#units").querySelectorAll("button").forEach((b) => b.classList.toggle("on", b.dataset.units === S.units));
  $("#trusted").checked = S.trusted;
  if ($("#search").value !== S.q) $("#search").value = S.q;
  writeHash();
}

function renderFacets(counts, ranges) {
  const fq = S.facetQuery.toLowerCase();
  const rows = S.lastRows, n = rows.length || 1;
  let html = "";
  for (const g of S.groups) {
    const fs = g.fields.filter((f) => f.count > 0 && (isSetField(f) || isRangeField(f))
      && (!fq || f.label.toLowerCase().includes(fq)));
    const shown = [], hidden = [];
    for (const f of fs) {
      const sparse = rows.reduce((k, r) => k + (f.get(r) != null ? 1 : 0), 0) / n < SPARSE;
      const keep = !sparse || fq || S.showSparse.has(g.key) || S.openFacets.has(f.key) || S.filters[f.key];
      (keep ? shown : hidden).push(f);
    }
    let body = "";
    for (const f of shown) {
      const b = isSetField(f) ? setFacet(f, counts[f.key]) : rangeFacet(f, ranges[f.key]);
      if (b) body += facetBox(f, b, fq || S.openFacets.has(f.key));
    }
    const sparseShown = S.showSparse.has(g.key) && !fq;
    if (hidden.length) body += `<button class="link more-specs" data-sparse="${g.key}">+ ${hidden.length} more spec${hidden.length > 1 ? "s" : ""} (little data)</button>`;
    else if (sparseShown) body += `<button class="link more-specs" data-sparse="${g.key}">Fewer specs</button>`;
    if (!body) continue;
    // A group is open if the user opened it, or else if any of its boxes is open or filtering.
    const auto = shown.some((f) => S.openFacets.has(f.key) || S.filters[f.key]);
    const open = fq || (g.key in S.groupOpen ? S.groupOpen[g.key] : auto);
    html += `<details class="fgroup" data-group="${g.key}" ${open ? "open" : ""}><summary>${esc(g.label)}</summary>${body}</details>`;
  }
  $("#facet-list").innerHTML = html || `<div class="hint">No specs match.</div>`;
}

function facetBox(f, body, open) {
  const flt = S.filters[f.key];
  const n = flt ? (flt.set ? flt.set.length : 1) : 0;
  return `<div class="facet ${open ? "open" : ""}" data-key="${f.key}">
    <h4><button class="ftoggle" data-toggle="${f.key}" aria-expanded="${open}">${esc(f.label)}${n ? ` <span class="nsel">${n}</span>` : ""}</button>${flt ? ` <button class="link clear" data-clear="${f.key}">clear</button>` : ""}</h4>
    ${open ? body : ""}</div>`;
}

function setFacet(f, m) {
  m = m || new Map();
  const flt = S.filters[f.key];
  const sel = new Set(flt ? flt.set : []);
  let vals = [...new Set([...m.keys(), ...sel])];
  const known = vals.filter((v) => v !== NONE);
  if (f.spec && f.type === "enum") known.sort((a, b) => f.spec.values.indexOf(a) - f.spec.values.indexOf(b));
  else if (f.key === "gen") known.sort((a, b) => parseInt(a) - parseInt(b));
  else known.sort((a, b) => (m.get(b) || 0) - (m.get(a) || 0) || String(a).localeCompare(String(b)));
  vals = known.concat(vals.includes(NONE) ? [NONE] : []);
  if (vals.length <= 1 && !flt && !vals.includes(NONE)) return ""; // nothing to choose between
  const limit = S.expanded.has(f.key) ? Infinity : 8;
  let h = "";
  vals.forEach((v, i) => {
    if (i >= limit && !sel.has(v)) return;
    const n = m.get(v) || 0;
    const label = v === NONE ? "Unknown" : f.type === "boolean" ? (v === "true" ? "Yes" : "No") : v;
    h += `<label class="opt ${n ? "" : "zero"} ${v === NONE ? "unknown" : ""}"><input type="checkbox" data-set="${f.key}" value="${esc(v)}" ${sel.has(v) ? "checked" : ""}>${esc(label)}<span class="n">${n}</span></label>`;
  });
  if (vals.length > limit) h += `<button class="link more" data-expand="${f.key}">Show all ${vals.length}</button>`;
  return h;
}

function rangeFacet(f, rng) {
  const flt = S.filters[f.key] || {};
  const d = displayOf(f);
  const inv = d && S.unitInfo[d.unit].inverse;     // e.g. L/100km: bigger mpg = smaller number
  let lo = flt.min, hi = flt.max;
  if (inv) [lo, hi] = [hi, lo];
  let ph = ["min", "max"];
  if (rng) {
    let a = toDisplay(f, rng[0]), b = toDisplay(f, rng[1]);
    if (inv) [a, b] = [b, a];
    ph = [a, b].map((x) => (typeof x === "number" ? +x.toFixed(d ? d.decimals : 2) : x));
  }
  const u = f.type === "ratio" ? ":1" : unitLabel(f);
  return `<div class="range"><input type="number" step="any" data-range="${f.key}" data-end="lo" placeholder="${ph[0]}" value="${lo != null ? toDisplay(f, lo) : ""}">
    – <input type="number" step="any" data-range="${f.key}" data-end="hi" placeholder="${ph[1]}" value="${hi != null ? toDisplay(f, hi) : ""}">
    <span class="u">${esc(u)}</span></div>`;
}

function filterText(f, flt) {
  if (flt.set) return f.label + ": " + flt.set.map((v) => (v === NONE ? "Unknown" : f.type === "boolean" ? (v === "true" ? "Yes" : "No") : v)).join(", ");
  const a = flt.min != null ? fmt(f, flt.min, true) : null, b = flt.max != null ? fmt(f, flt.max, true) : null;
  const inv = displayOf(f) && S.unitInfo[displayOf(f).unit].inverse;
  const [x, y] = inv ? [b, a] : [a, b];
  return f.label + ": " + (x && y ? `${x} – ${y}` : x ? `≥ ${x}` : `≤ ${y}`);
}

function renderActive() {
  const chips = Object.entries(S.filters).filter(([k]) => S.fieldMap[k])
    .map(([k, flt]) => `<span class="chip" data-clear="${k}" title="Remove">${esc(filterText(S.fieldMap[k], flt))} ✕</span>`);
  $("#active-filters").innerHTML = chips.join("");
}

function cols() { return (S.cols || DEFAULT_COLS).filter((k) => S.fieldMap[k]); }

function renderTable() {
  const cs = cols().map((k) => S.fieldMap[k]);
  const rows = S.lastRows;
  $("#count").textContent = `${rows.length.toLocaleString()} of ${S.rows.length.toLocaleString()} vehicles`;
  let h = `<tr><th class="cmp" title="Select to compare"></th>`;
  for (const f of cs) {
    const u = f.type === "ratio" ? "" : unitLabel(f);
    const arrow = S.sort.key === f.key ? (S.sort.dir > 0 ? " ▲" : " ▼") : "";
    const num = NUMERIC.has(f.type) && !f.plain;
    h += `<th data-sort="${f.key}" class="${S.sort.key === f.key ? "sorted" : ""} ${num ? "num" : ""}" title="${esc(f.spec && f.spec.description || "Sort")}">${esc(f.label)}${u && u !== "$" && u !== "USD" && u !== "%" ? ` <span class="unit">(${esc(u)})</span>` : ""}${arrow}</th>`;
  }
  $("#grid thead").innerHTML = h + "</tr>";
  const cmp = new Set(S.compare);
  const tierKeys = S.tiers.map((t) => t.key);
  let b = "";
  for (const r of rows.slice(0, S.shown)) {
    b += `<tr data-id="${esc(r.id)}" class="${S.selected === r.id ? "selected" : ""}"><td class="cmp"><input type="checkbox" data-cmp="${esc(r.id)}" ${cmp.has(r.id) ? "checked" : ""}></td>`;
    for (const f of cs) {
      const v = f.get(r);
      const num = NUMERIC.has(f.type) && !f.plain;
      if (v == null) { b += `<td class="missing ${num ? "num" : ""}">—</td>`; continue; }
      let marks = "";
      if (f.spec) {
        const tier = tierKeys[r.t[f.key]];
        if (!S.trusted && ["secondary", "web", "user"].includes(tier))
          marks += tierMark(tier, "sup");
        if (r.x && r.x.includes(f.key)) marks += `<span class="disagree" title="Sources disagree; see details">±</span>`;
        if (r.a && r.a.includes(f.key)) marks += ` <span class="ai" title="Added by AI research">AI</span>`;
      }
      b += `<td class="${num ? "num" : ""}">${esc(fmt(f, v))}${marks}</td>`;
    }
    b += "</tr>";
  }
  const ask = S.repo && S.q.trim() ? ` Not in the database? <a href="${esc(issueUrl("request-vehicle.yml", requestFromQuery(S.q)))}" target="_blank" rel="noopener">Request “${esc(S.q.trim())}”</a>.` : "";
  $("#grid tbody").innerHTML = b || `<tr><td colspan="${cs.length + 1}" class="missing">No vehicles match these filters.${ask}</td></tr>`;
  $("#more-wrap").hidden = rows.length <= S.shown;
  $("#more").textContent = `Show more (${(rows.length - S.shown).toLocaleString()} left)`;
}

// ---------------------------------------------------------------- GitHub issue links
function issueUrl(template, fields) {
  const p = new URLSearchParams({ template, ...fields });
  return `https://github.com/${S.repo}/issues/new?${p}`;
}
// Best guess at make/model from a search box entry like "2015 toyota tacoma".
function requestFromQuery(q) {
  const words = q.trim().split(/\s+/).filter((w) => !/^\d{4}$/.test(w));
  const makes = [...new Set(S.rows.map((r) => r.make))];
  const mk = makes.find((m) => m.toLowerCase() === (words[0] || "").toLowerCase());
  const make = mk || (words.length > 1 ? words[0] : "");
  const model = (mk || words.length > 1 ? words.slice(1) : words).join(" ");
  return { title: `Request: ${[make, model].filter(Boolean).join(" ")}`, make, model };
}

// ---------------------------------------------------------------- detail panel
async function claimsFor(r) {
  if (!S.claims[r.m]) S.claims[r.m] = fetch(`data/claims/${r.m}.json`).then((x) => x.json());
  return (await S.claims[r.m])[r.id] || {};
}

function sourceLink(c) {
  const src = S.sources[c.source] || {};
  let url = src.url;
  if (src.ref_url && c.ref) url = src.ref_url.replace("{ref}", encodeURIComponent(c.ref));
  const title = src.title || c.source || "No source";
  return url ? `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(title)}</a>` : esc(title);
}

function tierMark(tier, cls = "") {
  const t = S.tiers.find((x) => x.key === tier) || { label: tier };
  return `<span class="tier-mark t-${tier} ${cls}" title="${esc(t.label)} source">${TIER_MARK[tier] || "?"}</span>`;
}

function legend() {
  return `<div class="legend">${S.tiers.map((t) => `<span>${tierMark(t.key)} ${esc(t.label)}</span>`).join("")}
    <span><span class="disagree">±</span> Sources disagree</span><span><span class="ai">AI</span> Added by AI</span>
    <div class="legend-note">The table marks only press, web and user values (P, W, U).</div></div>`;
}

// "Toyota Tacoma" -> the closest-year row of that model, or null if it isn't in the data.
function relatedRow(name, year) {
  const n = name.toLowerCase();
  let best = null;
  for (const r of S.rows) {
    if (`${r.make} ${r.model}`.toLowerCase() !== n) continue;
    if (!best || Math.abs(r.year - year) < Math.abs(best.year - year)) best = r;
  }
  return best;
}
function modelLinks(names, year) {
  return names.map((m) => {
    const r = relatedRow(m, year);
    return r ? `<a href="#" data-goto="${esc(r.id)}" title="${esc(r.year)} ${esc(r.make)} ${esc(r.model)}">${esc(m)}</a>`
      : `<span class="not-in-db" title="Not in the database yet">${esc(m)}</span>`;
  }).join(", ");
}

async function renderDetail() {
  const r = S.rows.find((x) => x.id === S.selected);
  const el = $("#detail");
  if (!r) { el.hidden = true; return; }
  el.hidden = false;
  const claims = await claimsFor(r);
  if (S.selected !== r.id) return;
  const modelInfo = ((S.models[r.make] || {})[r.model]) || {};
  let h = `<button class="close" id="detail-close">✕</button>
    <h2>${esc(r.year)} ${esc(r.make)} ${esc(r.model)}${r.trim ? " " + esc(r.trim) : ""}</h2>
    <div class="sub">${esc(r.variant)}${r.gen ? " · " + esc(genLabel(r)) + (r.gen_years ? `, ${r.gen_years[0]}–${r.gen_years[1] || "present"}` : "") : ""}</div>
    <div class="rowid" title="Row id (for carspecs set)">${esc(r.id)}</div>
    ${S.repo ? `<div class="report"><a href="${esc(issueUrl("correction.yml", { title: `Correction: ${r.year} ${r.make} ${r.model}${r.trim ? " " + r.trim : ""}`, row: r.id }))}" target="_blank" rel="noopener">Report an error or add a value</a></div>` : ""}
    ${legend()}`;
  if (modelInfo.related || modelInfo.competitors) {
    h += `<div class="model-links">`;
    if (modelInfo.related && modelInfo.related.length) h += `<div><b>Related:</b> ${modelLinks(modelInfo.related, r.year)}</div>`;
    if (modelInfo.competitors && modelInfo.competitors.length) h += `<div><b>Competitors:</b> ${modelLinks(modelInfo.competitors, r.year)}</div>`;
    h += `</div>`;
  }
  for (const g of S.groups) {
    const have = [], missing = [];
    for (const f of g.fields) {
      if (!f.spec) continue;
      (claims[f.key] ? have : missing).push(f);
    }
    if (!have.length && !missing.length) continue;
    h += `<h3>${esc(g.label)}</h3><dl>`;
    for (const f of have) {
      const cl = claims[f.key];
      const usedVal = specValue(r, f.key);
      const dis = r.x && r.x.includes(f.key) ? ` <span class="disagree" title="Sources disagree">±</span>` : "";
      h += `<dt title="${esc(f.spec.description || "")}">${esc(f.label)}${dis}</dt><dd>`;
      for (const c of cl) {
        const isUsed = S.trusted ? JSON.stringify(c.value) === JSON.stringify(usedVal) && c === cl.find((d) => JSON.stringify(d.value) === JSON.stringify(usedVal)) : c.primary;
        const val = c.value_max != null ? [c.value, c.value_max] : c.value;
        const tip = [c.raw && `As written: ${c.raw}`, c.note, c.level && `Stored at ${c.level} level`, c.added_by && `Added by ${c.added_by}`].filter(Boolean).join("\n");
        h += `<div class="claim ${isUsed ? "" : "alt"} ${c.superseded ? "superseded" : ""}" title="${esc(tip)}">
          <span class="val">${esc(fmt(f, val, true))}</span>
          ${tierMark(c.tier)}${c.added_by === "ai" ? `<span class="ai" title="Added by AI">AI</span>` : ""}
          <span class="src">${sourceLink(c)}</span></div>`;
      }
      h += `</dd>`;
    }
    h += `</dl>`;
    if (missing.length) h += `<div class="unknown">Unknown: ${missing.map((f) => esc(f.label)).join(", ")}</div>`;
  }
  el.innerHTML = h;
  el.scrollTop = 0;
  $("#detail-close").onclick = () => { S.selected = null; render(); };
}

// ---------------------------------------------------------------- compare
function renderCompareBar() {
  $("#compare-bar").hidden = S.compare.length === 0;
  $("#compare-count").textContent = `${S.compare.length} selected`;
}

function renderCompare() {
  const rs = S.compare.map((id) => S.rows.find((r) => r.id === id)).filter(Boolean);
  const onlyDiff = $("#compare-diff").checked;
  let h = `<table><thead><tr><th></th>${rs.map((r) => `<th>${esc(r.year)} ${esc(r.make)} ${esc(r.model)}${r.trim ? " " + esc(r.trim) : ""}<br><span class="unit">${esc(r.variant)}</span></th>`).join("")}</tr></thead><tbody>`;
  for (const g of S.groups) {
    let gh = "";
    for (const f of g.fields) {
      if (f.key === "variant") continue;
      const vals = rs.map((r) => fmt(f, f.get(r), true));
      if (vals.every((v) => v === "")) continue;
      const diff = new Set(vals).size > 1;
      if (onlyDiff && !diff) continue;
      gh += `<tr class="${diff ? "diff" : ""}"><td>${esc(f.label)}</td>${vals.map((v) => `<td>${esc(v || "—")}</td>`).join("")}</tr>`;
    }
    if (gh) h += `<tr class="group"><td colspan="${rs.length + 1}">${esc(g.label)}</td></tr>` + gh;
  }
  $("#compare-body").innerHTML = h + "</tbody></table>";
}

// ---------------------------------------------------------------- columns dialog
function renderColumns() {
  const on = new Set(cols());
  $("#columns-list").innerHTML = S.groups.map((g) => `<section><h4>${esc(g.label)}</h4>${g.fields.map((f) =>
    `<label><input type="checkbox" data-col="${f.key}" ${on.has(f.key) ? "checked" : ""}>${esc(f.label)}<span class="n">${f.count}</span></label>`).join("")}</section>`).join("");
}

// ---------------------------------------------------------------- URL state
function writeHash() {
  const p = new URLSearchParams();
  if (S.q) p.set("q", S.q);
  if (Object.keys(S.filters).length) p.set("f", JSON.stringify(S.filters));
  if (S.sort.key !== "year" || S.sort.dir !== 1) p.set("s", `${S.sort.key}:${S.sort.dir}`);
  if (S.cols) p.set("c", S.cols.join(","));
  if (S.units !== "us") p.set("u", S.units);
  if (S.trusted) p.set("t", "1");
  if (S.selected) p.set("r", S.selected);
  const h = p.toString();
  try {
    if (location.hash.slice(1) !== h) history.replaceState(null, "", h ? "#" + h : location.pathname);
  } catch { /* sandboxed viewers may refuse */ }
  try { localStorage.setItem("carspecs.prefs", JSON.stringify({ units: S.units, cols: S.cols, openFacets: [...S.openFacets], groupOpen: S.groupOpen })); } catch { /* storage unavailable */ }
}

function readHash() {
  let prefs = {};
  try { prefs = JSON.parse(localStorage.getItem("carspecs.prefs") || "{}"); } catch { /* storage unavailable */ }
  if (prefs.units) S.units = prefs.units;
  if (prefs.cols) S.cols = prefs.cols;
  S.openFacets = new Set(prefs.openFacets || DEFAULT_OPEN);
  S.groupOpen = prefs.groupOpen || {};
  const p = new URLSearchParams(location.hash.slice(1));
  if (p.get("q")) S.q = p.get("q");
  try { if (p.get("f")) S.filters = JSON.parse(p.get("f")); } catch { /* ignore bad links */ }
  if (p.get("s")) { const [k, d] = p.get("s").split(":"); S.sort = { key: k, dir: +d || 1 }; }
  if (p.get("c")) S.cols = p.get("c").split(",");
  if (p.get("u")) S.units = p.get("u");
  S.trusted = p.get("t") === "1";
  if (p.get("r")) S.selected = p.get("r");
}

// ---------------------------------------------------------------- events
function bind() {
  let t;
  $("#search").addEventListener("input", (e) => { clearTimeout(t); t = setTimeout(() => { S.q = e.target.value; S.shown = 300; render(); }, 150); });
  $("#facet-search").addEventListener("input", (e) => { S.facetQuery = e.target.value; render(); });
  $("#units").addEventListener("click", (e) => { if (e.target.dataset.units) { S.units = e.target.dataset.units; render(); } });
  $("#trusted").addEventListener("change", (e) => { S.trusted = e.target.checked; render(); });
  $("#clear-filters").addEventListener("click", () => { S.filters = {}; S.q = ""; render(); });
  $("#collapse-all").addEventListener("click", () => { S.openFacets.clear(); S.groupOpen = {}; render(); });
  $("#reset-boxes").addEventListener("click", () => {
    S.openFacets = new Set(DEFAULT_OPEN); S.groupOpen = {}; S.showSparse.clear(); render();
  });
  $("#more").addEventListener("click", () => { S.shown += 500; renderTable(); });

  const facets = $(".facets");
  facets.addEventListener("change", (e) => {
    const el = e.target;
    if (el.dataset.set) {
      const k = el.dataset.set, cur = new Set((S.filters[k] || {}).set || []);
      el.checked ? cur.add(el.value) : cur.delete(el.value);
      if (cur.size) S.filters[k] = { set: [...cur] }; else delete S.filters[k];
    } else if (el.dataset.range) {
      const k = el.dataset.range, f = S.fieldMap[k];
      const d = displayOf(f), inv = d && S.unitInfo[d.unit].inverse;
      const box = el.closest(".range");
      const read = (end) => { const v = box.querySelector(`[data-end=${end}]`).value; return v === "" ? null : fromDisplay(f, parseFloat(v)); };
      let lo = read("lo"), hi = read("hi");
      if (inv) [lo, hi] = [hi, lo];
      if (lo == null && hi == null) delete S.filters[k]; else S.filters[k] = { min: lo, max: hi };
    } else return;
    S.shown = 300;
    render();
  });
  document.addEventListener("click", (e) => {
    const c = e.target.closest("[data-clear]");
    if (c) { delete S.filters[c.dataset.clear]; render(); return; }
    const t = e.target.closest("[data-toggle]");
    if (t) { const k = t.dataset.toggle; S.openFacets.has(k) ? S.openFacets.delete(k) : S.openFacets.add(k); render(); return; }
    const go = e.target.closest("[data-goto]");
    if (go) { e.preventDefault(); S.selected = go.dataset.goto; render(); return; }
    const x = e.target.closest("[data-expand]");
    if (x) { S.expanded.add(x.dataset.expand); render(); }
  });
  facets.addEventListener("click", (e) => {
    const sm = e.target.closest(".fgroup > summary");
    if (sm && !S.facetQuery) {
      e.preventDefault();
      const d = sm.parentElement;
      S.groupOpen[d.dataset.group] = !d.open;
      render();
      return;
    }
    const sp = e.target.closest("[data-sparse]");
    if (sp) { const g = sp.dataset.sparse; S.showSparse.has(g) ? S.showSparse.delete(g) : S.showSparse.add(g); render(); }
  });

  $("#grid thead").addEventListener("click", (e) => {
    const th = e.target.closest("th[data-sort]");
    if (!th) return;
    const k = th.dataset.sort;
    S.sort = S.sort.key === k ? { key: k, dir: -S.sort.dir } : { key: k, dir: NUMERIC.has(S.fieldMap[k].type) && k !== "year" ? -1 : 1 };
    render();
  });
  $("#grid tbody").addEventListener("click", (e) => {
    if (e.target.dataset.cmp) {
      const id = e.target.dataset.cmp;
      S.compare = e.target.checked ? [...S.compare, id].slice(-6) : S.compare.filter((x) => x !== id);
      renderCompareBar(); renderTable();
      return;
    }
    const tr = e.target.closest("tr[data-id]");
    if (!tr || e.target.closest("td.cmp")) return;
    S.selected = S.selected === tr.dataset.id ? null : tr.dataset.id;
    render();
  });
  $("#compare-open").onclick = () => { renderCompare(); $("#compare-dialog").showModal(); };
  $("#compare-clear").onclick = () => { S.compare = []; render(); };
  $("#compare-diff").onchange = renderCompare;
  $("#columns-btn").onclick = () => { renderColumns(); $("#columns-dialog").showModal(); };
  $("#columns-list").addEventListener("change", (e) => {
    const k = e.target.dataset.col, cur = cols();
    S.cols = e.target.checked ? [...cur, k] : cur.filter((x) => x !== k);
    render();
  });
  $("#columns-reset").onclick = () => { S.cols = null; renderColumns(); render(); };
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && S.selected) { S.selected = null; render(); } });
}

load().catch((e) => {
  document.body.innerHTML = `<p style="padding:20px">Could not load data (${esc(e.message)}). Run <code>carspecs build</code>, then serve the <code>site/</code> folder (e.g. <code>carspecs serve</code>).</p>`;
});
