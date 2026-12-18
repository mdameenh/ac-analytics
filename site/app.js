// AC Analytics dashboard: a static page that reads index.json (see scripts/build_index.py) and the lap
// files it lists. No framework, no build step. Sections: helpers · data · filters · summary ·
// lap table · telemetry (cards, charts, track map) · start-up.
"use strict";

// -- helpers ----------------------------------------------------------------------------------

const $ = (id) => document.getElementById(id);
const BASE = /\/site\/(index\.html)?$/.test(location.pathname) ? "../" : "./"; // local server vs Pages
const TOP_LAPS = 10; // the table and the comparison only ever offer the fastest laps
const MAX_COMPARE = 3;
const LAP_COLORS = ["var(--lap-1)", "var(--lap-2)", "var(--lap-3)"];

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const words = (s) => (s || "–").replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase()); // "ks_nordschleife" -> "Ks Nordschleife"
const SVG = "http://www.w3.org/2000/svg";

function fmtTime(ms) {
  if (ms == null) return "–";
  const m = Math.floor(ms / 60000);
  const s = (ms % 60000) / 1000;
  return `${m}:${s.toFixed(3).padStart(6, "0")}`;
}
const fmtDelta = (ms) => (ms === 0 ? "Best" : `+${(ms / 1000).toFixed(3)}`);
const fmtDate = (iso) => new Date(iso).toLocaleString(undefined, { year: "numeric", month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/** Index of the point whose x is closest to `x` (points are sorted by x). */
function nearest(points, x) {
  if (!points.length) return null;
  let lo = 0;
  let hi = points.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (points[mid].x < x) lo = mid + 1; else hi = mid;
  }
  if (lo > 0 && Math.abs(points[lo - 1].x - x) < Math.abs(points[lo].x - x)) lo--;
  return points[lo];
}

/** Round a lap's tick positions to a "nice" step so the labels do not crowd. */
function niceStep(range, maxTicks, steps = [0.25, 0.5, 1, 2, 5, 10]) {
  return steps.find((s) => range / s <= maxTicks) ?? steps[steps.length - 1];
}

// -- state and data ------------------------------------------------------------------------------

const state = {
  index: null,
  laps: [],            // laps matching the filters
  selected: [],        // lap ids, in selection order (this decides the colour)
  filtered: [],        // all laps matching the filters (the ideal lap uses these)
  totalLaps: 0,        // laps matching the filters (the table shows only the fastest TOP_LAPS)
  sortKey: "lap_time_ms",
  sortDir: "asc",
  cache: new Map(),    // lap_id -> parsed lap file
  defaults: { track: "" },
};
let telemetry = null;  // { laps, charts, track, max } for the current selection
let cursor = null;     // distance in metres under the pointer, or null
let renderToken = 0;

async function loadLap(lap) {
  if (state.cache.has(lap.lap_id)) return state.cache.get(lap.lap_id);
  const res = await fetch(BASE + lap.file);
  if (!res.ok) throw new Error(`Could not load ${lap.file}`);
  const doc = await res.json();
  state.cache.set(lap.lap_id, doc);
  return doc;
}

// -- filters -------------------------------------------------------------------------------------

function fillSelect(id, values, allLabel, value) {
  const el = $(id);
  const unique = [...new Set(values.filter(Boolean))].sort();
  el.innerHTML = `<option value="">${esc(allLabel)}</option>` + unique.map((v) => `<option value="${esc(v)}">${esc(words(v))}</option>`).join("");
  el.value = value ?? "";
}

function matchingSessions() {
  const track = $("trackFilter").value;
  const date = $("dateFilter").value;
  const car = $("carFilter").value;
  return state.index.sessions.filter((s) =>
    (!track || s.track === track) && (!date || s.started_at.slice(0, 10) === date) && (!car || s.car === car));
}

function resetFilters() {
  $("trackFilter").value = state.defaults.track;
  $("dateFilter").value = "";
  $("carFilter").value = "";
}

// -- summary ---------------------------------------------------------------------------------------

function renderSummary(sessions, laps) {
  const best = laps.length ? Math.min(...laps.map((l) => l.lap_time_ms)) : null;
  const bestLap = laps.find((l) => l.lap_time_ms === best);
  $("bestLap").textContent = fmtTime(best);
  $("bestMeta").textContent = bestLap ? words(bestLap.car) : " ";
  $("lapCount").textContent = laps.length;
  $("sessionCount").textContent = `${sessions.length} session${sessions.length === 1 ? "" : "s"}`;
  const tracks = [...new Set(laps.map((l) => l.track))];
  $("trackName").textContent = tracks.map(words).join(", ") || "–";
  const cars = [...new Set(laps.map((l) => l.car))];
  $("carName").textContent = cars.map(words).join(", ") || " ";

  $("bestAvg").textContent = fmtSpeed(bestLap?.avg_speed_kmh);
  $("bestTop").textContent = fmtSpeed(bestLap?.top_speed_kmh);
}

// -- ideal lap and target -----------------------------------------------------------------------------

const targetKey = (track) => `ac-target:${track}`;
const signed = (ms) => `${ms > 0 ? "+" : ms < 0 ? "−" : "±"}${(Math.abs(ms) / 1000).toFixed(3)}`;

function readTarget(track) {
  try { return localStorage.getItem(targetKey(track)) || ""; } catch { return ""; }
}
function storeTarget(track, text) {
  try { text ? localStorage.setItem(targetKey(track), text) : localStorage.removeItem(targetKey(track)); } catch { /* private mode */ }
}

function renderIdeal(laps) {
  const tracks = new Set(laps.map((l) => `${l.track}|${l.layout ?? ""}`));
  const cars = new Set(laps.map((l) => l.car));
  const empty = $("idealEmpty"), body = $("idealBody"), input = $("targetInput");
  const message = !laps.length ? "No laps match these filters."
    : tracks.size > 1 || cars.size > 1 ? "Pick one track and one car to see the ideal lap."
    : null;
  const ideal = message ? null : Ideal.computeIdeal(laps);
  const track = laps[0]?.track ?? "";

  input.disabled = !ideal;
  if (!ideal) {
    empty.textContent = message || "No lap has complete sector times, so there is no ideal lap yet.";
    empty.hidden = false; body.hidden = true;
    return;
  }
  empty.hidden = true; body.hidden = false;
  if (document.activeElement !== input) input.value = readTarget(track);

  $("idealTime").textContent = fmtTime(ideal.total);
  $("idealGain").textContent = ideal.gainOverBestLap > 0
    ? `${(ideal.gainOverBestLap / 1000).toFixed(3)}s faster than your best lap · ${ideal.count} laps used`
    : `Your best lap is already the ideal lap · ${ideal.count} laps used`;

  const cell = (v, cls = "") => `<td class="num ${cls}">${v}</td>`;
  const rows = [
    `<tr><td>Best sector</td>${ideal.best.map((v) => cell(fmtTime(v), "good")).join("")}${cell(fmtTime(ideal.total))}</tr>`,
    `<tr><td>Your best lap</td>${ideal.inBestLap.map((v) => cell(fmtTime(v))).join("")}${cell(fmtTime(ideal.bestLap.lap_time_ms))}</tr>`,
    `<tr><td>Lost in it</td>${ideal.lost.map((v) => cell(v ? signed(v) : "–", v ? "bad" : "")).join("")}${cell(ideal.gainOverBestLap ? signed(ideal.gainOverBestLap) : "–", ideal.gainOverBestLap ? "bad" : "")}</tr>`,
  ];
  const target = Ideal.parseTime(input.value);
  input.setAttribute("aria-invalid", input.value.trim() && target == null ? "true" : "false");
  if (target != null) {
    const parts = Ideal.splitTarget(target, ideal.best);
    const gap = (v) => cell(signed(v), v <= 0 ? "good" : "bad");
    rows.push(
      `<tr><td>Target</td>${parts.map((v) => cell(fmtTime(v))).join("")}${cell(fmtTime(target))}</tr>`,
      `<tr><td>Best lap vs target</td>${ideal.inBestLap.map((v, i) => gap(v - parts[i])).join("")}${gap(ideal.bestLap.lap_time_ms - target)}</tr>`,
      `<tr><td>Ideal lap vs target</td>${ideal.best.map((v, i) => gap(v - parts[i])).join("")}${gap(ideal.total - target)}</tr>`,
    );
  }
  $("idealRows").innerHTML = rows.join("");
}

function onTargetInput() {
  const track = state.filtered[0]?.track ?? "";
  storeTarget(track, $("targetInput").value.trim());
  renderIdeal(state.filtered);
}

/** Static numbers for the whole lap, shown next to the lap number. */
const speedNote = (lap) => `<div class="meter-note"><span>Top <b>${fmtSpeed(lap.top_speed_kmh)}</b></span><span>Average <b>${fmtSpeed(lap.avg_speed_kmh)}</b></span><span>km/h</span></div>`;
const fmtSpeed = (v) => (Number.isFinite(v) ? v.toFixed(1) : "–");

// -- lap table ---------------------------------------------------------------------------------------

function sortValue(lap, key) {
  if (key === "top_speed") return lap.top_speed_kmh ?? -Infinity;
  if (key.startsWith("sector")) return lap.sector_times_ms?.[Number(key.slice(-1)) - 1] ?? Infinity;
  return lap[key] ?? Infinity;
}

function sortedLaps() {
  const dir = state.sortDir === "asc" ? 1 : -1;
  return [...state.laps].sort((a, b) => {
    const x = sortValue(a, state.sortKey);
    const y = sortValue(b, state.sortKey);
    return (typeof x === "string" ? x.localeCompare(y) : x - y) * dir;
  });
}

function renderTable() {
  const laps = state.laps;
  const best = laps.length ? Math.min(...laps.map((l) => l.lap_time_ms)) : null;
  const bestSector = [0, 1, 2].map((i) => {
    const v = laps.map((l) => l.sector_times_ms?.[i]).filter((x) => x != null);
    return v.length ? Math.min(...v) : null;
  });
  const ordered = sortedLaps();

  $("lapHeadingCount").textContent = laps.length;
  $("emptyState").hidden = laps.length > 0;
  $("lapRows").innerHTML = ordered.map((lap) => {
    const slot = state.selected.indexOf(lap.lap_id);
    const sectors = [0, 1, 2].map((i) => {
      const v = lap.sector_times_ms?.[i];
      return `<td class="num col-sector ${v != null && v === bestSector[i] ? "is-best" : ""}">${v == null ? "–" : fmtTime(v)}</td>`;
    }).join("");
    return `<tr data-id="${esc(lap.lap_id)}" class="${slot >= 0 ? "is-selected" : ""}" ${slot >= 0 ? `style="--row-color:${LAP_COLORS[slot]}"` : ""}>
      <td><input type="checkbox" aria-label="Compare the lap of ${fmtTime(lap.lap_time_ms)}" ${slot >= 0 ? "checked" : ""}></td>
      <td class="time ${lap.lap_time_ms === best ? "is-best" : ""}">${fmtTime(lap.lap_time_ms)}</td>
      <td class="num ${lap.lap_time_ms === best ? "is-best" : ""}">${fmtDelta(lap.lap_time_ms - best)}</td>
      ${sectors}
      <td class="num col-extra">${lap.top_speed_kmh == null ? "–" : `${lap.top_speed_kmh.toFixed(1)} km/h`}</td>
      <td class="col-extra">${esc(fmtDate(lap.completed_at))}</td></tr>`;
  }).join("");

  for (const th of document.querySelectorAll("th:has([data-sort])")) {
    const active = th.querySelector("[data-sort]").dataset.sort === state.sortKey;
    if (active) th.setAttribute("aria-sort", state.sortDir === "asc" ? "ascending" : "descending");
    else th.removeAttribute("aria-sort");
  }

  const total = state.totalLaps;
  $("lapPagination").innerHTML = total > laps.length
    ? `<span>The fastest ${laps.length} of ${total} laps</span><span></span>`
    : `<span>${laps.length} lap${laps.length === 1 ? "" : "s"}</span><span></span>`;
}

function toggleLap(id) {
  const at = state.selected.indexOf(id);
  if (at >= 0) {
    state.selected.splice(at, 1);
  } else if (state.selected.length >= MAX_COMPARE) {
    $("selectionNote").textContent = `At most ${MAX_COMPARE} laps at once: untick one first.`;
    return;
  } else {
    state.selected.push(id);
  }
  render();
}

// -- svg helper ---------------------------------------------------------------------------------------

function svgOpen(w, h, label) {
  return `<svg viewBox="0 0 ${w} ${h}" width="${w}" height="${h}" role="img" aria-label="${esc(label)}">`;
}

// -- telemetry: definitions --------------------------------------------------------------------------------

// scale: file value -> display value. auto: take the upper bound from the data, rounded up to `round`.
const CHARTS = [
  { key: "speed_kmh", title: "Speed", unit: "km/h", min: 0, max: 400, round: 50, step: 100, auto: true },
  { key: "throttle", title: "Throttle", unit: "%", scale: 100, min: 0, max: 100, step: 25, tick: (v) => `${v}%` },
  { key: "brake", title: "Brake", unit: "%", scale: 100, min: 0, max: 100, step: 25, tick: (v) => `${v}%` },
  { key: "gear", title: "Gear", unit: "", min: 0, max: 8, auto: true, round: 1, stepped: true, tick: (v) => (v === 0 ? "N" : v < 0 ? "R" : v) },
  { key: "steering", title: "Steering", unit: "%", scale: 100, min: -100, max: 100, step: 50, tick: (v) => `${v}%` },
  { key: "rpm", title: "Engine", unit: "rpm", min: 0, max: 15000, round: 1000, step: 2000, auto: true, tick: (v) => (v === 0 ? "0" : `${v / 1000}k`) },
];

/** One series per lap: points {x: metres, y: display value}, cut where the distance wraps (lap end). */
function seriesFor(doc, cfg) {
  const xi = doc.columns.indexOf("distance_m");
  const yi = doc.columns.indexOf(cfg.key);
  if (xi < 0 || yi < 0) return [];
  const ti = doc.columns.indexOf("elapsed_ms");
  const points = [];
  let prev = -Infinity;
  for (const row of doc.samples) {
    const d = row[xi];
    const v = row[yi];
    if (!Number.isFinite(d)) continue;
    if (d < prev - 100) break;
    prev = d;
    if (Number.isFinite(v)) points.push({ x: d, y: v * (cfg.scale ?? 1), t: ti < 0 ? 0 : row[ti] });
  }
  if (cfg.key === "gear" && ti >= 0) return Clean.dropShiftNeutrals(points); // the game shows N for a moment in a shift
  return points;
}

function buildModel(laps, docs) {
  const maxDistance = Math.max(0, ...docs.map((d) => {
    const i = d.columns.indexOf("distance_m");
    return i < 0 ? 0 : Math.max(0, ...d.samples.map((r) => r[i]).filter(Number.isFinite));
  }));
  const charts = CHARTS.map((cfg) => {
    const series = docs.map((doc, i) => ({ lap: laps[i], colour: LAP_COLORS[i], points: seriesFor(doc, cfg) }));
    const top = Math.max(0, ...series.flatMap((s) => s.points.map((p) => p.y)));
    const max = cfg.auto && top > 0 ? Math.max(cfg.round, Math.ceil(top / cfg.round) * cfg.round) : cfg.max;
    return { cfg, series, min: cfg.min, max, step: cfg.step ?? (max > 6 ? 2 : 1) };
  });
  const maxOf = (key) => charts.find((c) => c.cfg.key === key)?.max;
  const tracks = docs.map((doc) => trackOutline(doc));
  return { laps, docs, charts, maxDistance, tracks, maxSpeed: maxOf("speed_kmh"), maxRpm: maxOf("rpm") };
}

// -- telemetry: lap cards (live values under the cursor) ---------------------------------------------------

const METERS = [
  { key: "speed_kmh", label: "Speed", unit: "km/h", max: (m) => m.maxSpeed },
  { key: "rpm", label: "Engine", unit: "rpm", max: (m) => m.maxRpm },
  { key: "throttle", label: "Throttle", unit: "%", scale: 100, max: () => 100, cls: "throttle" },
  { key: "brake", label: "Brake", unit: "%", scale: 100, max: () => 100, cls: "brake" },
  { key: "steering", label: "Steering", unit: "%", scale: 100, max: () => 100, centered: true },
  { key: "gear", label: "Gear", text: true },
];

function renderCards(model) {
  $("lapTelemetryCards").innerHTML = model.laps.map((lap, i) => `
    <article class="lap-card" data-lap="${esc(lap.lap_id)}" style="--lap-color:${LAP_COLORS[i]}">
      <div class="lap-card-head"><div class="lap-card-title"><h3>Lap ${esc(lap.number)}</h3>${speedNote(lap)}</div><span class="lap-card-time">${fmtTime(lap.lap_time_ms)}</span></div>
      <div class="cursor-position" data-pos></div>
      <div class="meters">${METERS.map((m) => m.text
        ? `<div class="meter-row"><span>${m.label}</span><span></span><b data-m="${m.key}">–</b></div>`
        : `<div class="meter-row"><span>${m.label}</span><div class="meter ${m.cls || ""} ${m.centered ? "centered" : ""}">${m.centered ? '<span class="neg"></span><span class="pos"></span>' : "<span></span>"}</div><b data-m="${m.key}">–<small>${m.unit}</small></b></div>`).join("")}
      </div>
    </article>`).join("");
}

function updateCards(model, distance) {
  model.laps.forEach((lap, i) => {
    const card = document.querySelector(`[data-lap="${CSS.escape(lap.lap_id)}"]`);
    if (!card) return;
    card.querySelector("[data-pos]").textContent = distance == null ? "Hover or touch a chart to read values" : `${(distance / 1000).toFixed(3)} km · ${Math.round(distance)} m`;
    for (const m of METERS) {
      const chart = model.charts.find((c) => c.cfg.key === m.key);
      const p = distance == null || !chart ? null : nearest(chart.series[i].points, distance);
      const out = card.querySelector(`[data-m="${m.key}"]`);
      const value = p ? p.y : null;
      if (m.text) { out.textContent = value == null ? "–" : (Math.round(value) === 0 ? "N" : Math.round(value)); continue; }
      out.innerHTML = `${value == null ? "–" : Math.round(value)}<small>${m.unit}</small>`;
      const max = m.max(model) || 1;
      const fills = out.parentElement.querySelectorAll(".meter span");
      if (m.centered) {
        const half = value == null ? 0 : Math.min(50, (Math.abs(value) / max) * 50);
        fills[0].style.width = `${value != null && value < 0 ? half : 0}%`;
        fills[1].style.width = `${value != null && value > 0 ? half : 0}%`;
      } else {
        fills[0].style.width = `${value == null ? 0 : Math.max(0, Math.min(100, (value / max) * 100))}%`;
      }
    }
  });
}

// -- telemetry: charts --------------------------------------------------------------------------------------

function renderChartCards(model) {
  const root = $("telemetryCharts");
  root.innerHTML = "";
  const legend = model.laps.map((l, i) => `<span><i style="background:${LAP_COLORS[i]}"></i>Lap ${esc(l.number)}</span>`).join("");
  for (const chart of model.charts) {
    const available = chart.series.some((s) => s.points.length);
    const card = document.createElement("article");
    card.className = "chart-card";
    card.innerHTML = `<div class="chart-title-row"><span class="chart-title">${chart.cfg.title}</span><span class="chart-unit">${chart.cfg.unit ? `${chart.cfg.unit} · ` : ""}km</span></div>
      ${available ? `<div class="chart-legend">${legend}</div><div class="chart-plot"></div>` : '<div class="empty">Not recorded for the selected laps.</div>'}`;
    root.appendChild(card);
    chart.plot = available ? card.querySelector(".chart-plot") : null;
  }
}

function drawChart(model, chart, W) {
  if (!chart.plot) return;
  const { cfg, min, max, step } = chart;
  const H = W < 480 ? 150 : 180;
  const L = 50, R = 12, T = 8, B = 26;
  const plotW = W - L - R;
  const sx = (d) => L + (d / (model.maxDistance || 1)) * plotW;
  const sy = (v) => T + ((max - v) / (max - min)) * (H - T - B);
  chart.sx = sx; chart.L = L; chart.plotW = plotW;

  let grid = "";
  for (let v = min; v <= max + 1e-9; v += step) {
    const label = cfg.tick ? cfg.tick(v) : v;
    grid += `<line class="chart-grid" x1="${L}" x2="${W - R}" y1="${sy(v)}" y2="${sy(v)}"/><text class="axis-label" x="${L - 8}" y="${sy(v) + 4}" text-anchor="end">${label}</text>`;
  }
  const km = model.maxDistance / 1000;
  const xStep = niceStep(km, Math.max(3, Math.floor(plotW / 60)));
  for (let t = 0; t <= km + 1e-9; t += xStep) {
    grid += `<line class="chart-grid" x1="${sx(t * 1000)}" x2="${sx(t * 1000)}" y1="${T}" y2="${H - B}"/><text class="axis-label" x="${sx(t * 1000)}" y="${H - 7}" text-anchor="${t === 0 ? "start" : "middle"}">${+t.toFixed(2)}</text>`;
  }
  const paths = chart.series.filter((s) => s.points.length).map((s) => {
    const stride = !cfg.stepped && s.points.length > plotW * 2 ? Math.floor(s.points.length / (plotW * 1.5)) : 1;
    let d = "";
    for (let i = 0; i < s.points.length; i += stride) {
      const p = s.points[i];
      const px = sx(p.x).toFixed(1);
      const py = sy(p.y).toFixed(1);
      d += i === 0 ? `M${px} ${py}` : cfg.stepped ? `H${px}V${py}` : `L${px} ${py}`;
    }
    return `<path class="line" d="${d}" style="stroke:${s.colour}"><title>Lap ${s.lap.number}</title></path>`;
  }).join("");
  const dots = chart.series.map((s) => `<circle class="cursor-dot" r="4.5" fill="${s.colour}" stroke="var(--bg)" stroke-width="2" visibility="hidden"/>`).join("");

  chart.plot.innerHTML = `${svgOpen(W, H, `${cfg.title} against distance`)}${grid}${paths}
    <line class="cursor-line" y1="${T}" y2="${H - B}" visibility="hidden"/>${dots}
    <rect class="hit" x="${L}" y="${T}" width="${plotW}" height="${H - T - B}" fill="transparent"/></svg>`;
  chart.svg = chart.plot.querySelector("svg");
  chart.sy = sy;

  const hit = chart.svg.querySelector(".hit");
  const at = (e) => {
    const box = chart.svg.getBoundingClientRect();
    const px = ((e.clientX - box.left) * W) / box.width;
    return Math.max(0, Math.min(model.maxDistance, ((px - L) / plotW) * model.maxDistance));
  };
  hit.addEventListener("pointermove", (e) => setCursor(at(e)));
  hit.addEventListener("pointerdown", (e) => setCursor(at(e)));
  hit.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") setCursor(null); });
}

// -- telemetry: track map -------------------------------------------------------------------------------------

/** World positions of a lap as {x: distance, wx, wz}, or null if the lap has no position channels. */
function trackOutline(doc) {
  const xi = doc.columns.indexOf("world_x_m");
  const zi = doc.columns.indexOf("world_z_m");
  const di = doc.columns.indexOf("distance_m");
  if (xi < 0 || zi < 0 || di < 0) return null;
  const pts = [];
  let prev = -Infinity;
  for (const row of doc.samples) {
    const [d, wx, wz] = [row[di], row[xi], row[zi]];
    if (![d, wx, wz].every(Number.isFinite)) continue;
    if (d < prev - 100) break;
    prev = d;
    pts.push({ x: d, wx, wz });
  }
  return pts.length > 1 ? pts : null;
}

function drawTrackMap(model) {
  const host = $("trackMap");
  const pts = model.tracks[0];
  if (!pts) { host.innerHTML = '<div class="empty">No position data for this lap.</div>'; model.mapDots = []; return; }
  const W = Math.max(200, Math.floor(host.clientWidth));
  const H = Math.max(160, Math.floor(host.clientHeight));
  const pad = 22;
  const xs = pts.map((p) => p.wx);
  const zs = pts.map((p) => p.wz);
  const [minX, maxX, minZ, maxZ] = [Math.min(...xs), Math.max(...xs), Math.min(...zs), Math.max(...zs)];
  const scale = Math.min((W - pad * 2) / (maxX - minX || 1), (H - pad * 2) / (maxZ - minZ || 1));
  const ox = (W - (maxX - minX) * scale) / 2;
  const oy = (H - (maxZ - minZ) * scale) / 2;
  const project = (p) => ({ x: ox + (p.wx - minX) * scale, y: H - (oy + (p.wz - minZ) * scale) });
  const d = pts.map((p, i) => { const q = project(p); return `${i ? "L" : "M"}${q.x.toFixed(1)} ${q.y.toFixed(1)}`; }).join("");
  const start = project(pts[0]);
  host.innerHTML = `${svgOpen(W, H, `${words(model.laps[0].track)} circuit outline`)}<path class="track-line" d="${d}"/>
    <circle class="track-start" cx="${start.x}" cy="${start.y}" r="5"/>
    ${model.laps.map((_, i) => `<circle class="track-dot" data-dot="${i}" r="7" fill="${LAP_COLORS[i]}" visibility="hidden"/>`).join("")}</svg>`;
  model.project = project;
}

function updateMap(model, distance) {
  for (let i = 0; i < model.laps.length; i++) {
    const dot = $("trackMap").querySelector(`[data-dot="${i}"]`);
    if (!dot) continue;
    const pts = model.tracks[i];
    const p = distance == null || !pts || !model.project ? null : nearest(pts, distance);
    if (!p) { dot.setAttribute("visibility", "hidden"); continue; }
    const q = model.project(p);
    dot.setAttribute("cx", q.x);
    dot.setAttribute("cy", q.y);
    dot.setAttribute("visibility", "visible");
  }
}

// -- telemetry: cursor and layout ------------------------------------------------------------------------------

function setCursor(distance) {
  cursor = distance;
  if (!telemetry) return;
  for (const chart of telemetry.charts) {
    if (!chart.svg) continue;
    const line = chart.svg.querySelector(".cursor-line");
    const dots = chart.svg.querySelectorAll(".cursor-dot");
    if (distance == null) {
      line.setAttribute("visibility", "hidden");
      dots.forEach((d) => d.setAttribute("visibility", "hidden"));
      continue;
    }
    const x = chart.sx(distance);
    line.setAttribute("x1", x);
    line.setAttribute("x2", x);
    line.setAttribute("visibility", "visible");
    chart.series.forEach((s, i) => {
      const p = nearest(s.points, distance);
      if (!p) { dots[i].setAttribute("visibility", "hidden"); return; }
      dots[i].setAttribute("cx", x);
      dots[i].setAttribute("cy", chart.sy(p.y));
      dots[i].setAttribute("visibility", "visible");
    });
  }
  updateCards(telemetry, distance);
  updateMap(telemetry, distance);
}

/** Draw everything that depends on the width of its container (first draw and after a resize). */
function drawSized() {
  if (!telemetry) return;
  const width = Math.max(260, Math.floor($("telemetryCharts").clientWidth) - 30);
  for (const chart of telemetry.charts) drawChart(telemetry, chart, width);
  drawTrackMap(telemetry);
  setCursor(cursor);
}

async function renderTelemetry() {
  const token = ++renderToken;
  const chosen = state.selected.map((id) => state.laps.find((l) => l.lap_id === id)).filter(Boolean);
  telemetry = null;
  $("telemetryTitle").textContent = chosen.length === 1 ? `Lap ${chosen[0].number}` : chosen.length ? `Comparing ${chosen.length} laps` : "Lap telemetry";
  $("telemetrySub").textContent = chosen.map((l) => `Lap ${l.number} · ${fmtTime(l.lap_time_ms)}`).join("   ") || "Select a lap in the session log.";
  $("selectedLapTag").textContent = chosen.length ? `${chosen.length} lap${chosen.length === 1 ? "" : "s"} selected` : "No lap selected";
  if (!chosen.length) {
    $("lapTelemetryCards").innerHTML = "";
    $("telemetryCharts").innerHTML = '<div class="empty">Select a lap in the session log.</div>';
    $("trackMap").innerHTML = "";
    return;
  }
  try {
    const docs = await Promise.all(chosen.map(loadLap));
    if (token !== renderToken) return; // the selection changed while loading
    telemetry = buildModel(chosen, docs);
    renderCards(telemetry);
    renderChartCards(telemetry);
    drawSized();
  } catch (err) {
    if (token === renderToken) $("telemetryCharts").innerHTML = `<div class="empty">${esc(err.message)}</div>`;
  }
}

// -- render and start-up ----------------------------------------------------------------------------------------

function render() {
  const sessions = matchingSessions();
  const all = sessions.flatMap((s) => s.laps);
  state.totalLaps = all.length;
  state.filtered = all;
  state.laps = [...all].sort((a, b) => a.lap_time_ms - b.lap_time_ms).slice(0, TOP_LAPS);
  state.selected = state.selected.filter((id) => state.laps.some((l) => l.lap_id === id));
  if (!state.selected.length && state.laps.length) {
    state.selected = [state.laps[0].lap_id]; // already fastest first
  }
  $("selectionNote").textContent = `Select up to ${MAX_COMPARE} laps to compare`;
  renderSummary(sessions, all);
  renderIdeal(all);
  renderTable();
  renderTelemetry();
}

function onFilterChange() {
  state.selected = [];
  render();
}

async function init() {
  try {
    const res = await fetch(BASE + "index.json");
    if (!res.ok) throw new Error("index.json not found. Run: python scripts/build_index.py");
    state.index = await res.json();
    const sessions = state.index.sessions;
    state.defaults.track = [...new Set(sessions.map((s) => s.track))].sort()[0] ?? "";
    fillSelect("trackFilter", sessions.map((s) => s.track), "All tracks", state.defaults.track);
    fillSelect("dateFilter", sessions.map((s) => s.started_at.slice(0, 10)), "All dates");
    fillSelect("carFilter", sessions.map((s) => s.car), "All cars");
    for (const id of ["trackFilter", "dateFilter", "carFilter"]) $(id).addEventListener("change", onFilterChange);
    $("targetInput").addEventListener("input", onTargetInput);
    $("clearFilters").addEventListener("click", () => { resetFilters(); onFilterChange(); });

    $("lapRows").addEventListener("click", (e) => {
      const row = e.target.closest("tr");
      if (!row) return;
      if (e.target.tagName === "INPUT") e.preventDefault(); // the row toggles; avoid a double toggle
      toggleLap(row.dataset.id);
    });
    document.querySelectorAll("[data-sort]").forEach((button) => button.addEventListener("click", () => {
      const key = button.dataset.sort;
      if (state.sortKey === key) state.sortDir = state.sortDir === "asc" ? "desc" : "asc";
      else { state.sortKey = key; state.sortDir = key === "completed_at" || key === "top_speed" ? "desc" : "asc"; }
      renderTable();
    }));

    let lastWidth = 0;
    new ResizeObserver(() => {
      const width = document.documentElement.clientWidth;
      if (Math.abs(width - lastWidth) < 2) return;
      lastWidth = width;
      requestAnimationFrame(drawSized);
    }).observe(document.documentElement);

    $("dataFoot").textContent = `${state.index.laps.length} laps · updated ${fmtDate(state.index.generated_at)}`;
    render();
  } catch (err) {
    document.querySelector("main").innerHTML = `<section class="panel" style="margin-top:32px"><h2>The dashboard could not load</h2>
      <p class="note">${esc(err.message)}</p>
      <p class="note">From the repository root run <code>python scripts/build_index.py</code> and then <code>python -m http.server 8000</code>, and open <code>http://localhost:8000/</code>.</p></section>`;
  }
}

init();
