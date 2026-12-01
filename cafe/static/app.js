// cafe — UI. No framework: small helpers, one state object per page.
const $ = (s, r = document) => r.querySelector(s);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) n.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null && k !== false) n.append(k.nodeType ? k : document.createTextNode(k));
  return n;
};
const svgEl = (tag, attrs = {}) => { const n = document.createElementNS("http://www.w3.org/2000/svg", tag); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v); return n; };
async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) throw new Error(body?.detail || body || r.statusText);
  return body;
}
const post = (path, body) => api(path, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });
const fmt = (x, d = 1) => x == null || Number.isNaN(x) ? "—" : Number(x).toFixed(d);
const mmss = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const hms = s => s >= 3600 ? `${Math.floor(s / 3600)}:${mmss(s % 3600).padStart(5, "0")}` : mmss(s);      // 4:05, or 1:04:05 past the hour
const withUnit = (x, d, unit) => x == null || Number.isNaN(x) ? "—" : `${fmt(x, d)} ${unit}`;      // a missing value is a dash, never a dash and a unit
const mag = v => Array.isArray(v) && v.length && v.every(Number.isFinite) ? Math.hypot(...v) : NaN;      // a force vector's size; NaN (a dash) unless every item is a number (a null item is 0 to Math.hypot)
const KIND = { uuv: "under water", usv: "on the water", uav: "over the water" };
// one colour per robot, the same in its list row, route, track and charts. None is green, amber or red: those are verdicts.
const COLORS = ["#E5399B", "#F97316", "#8B5CF6", "#0EA5E9", "#EAB308", "#14B8A6"];
const IN_RANGE = "#22A565", OUT_OF_RANGE = "#E5484D";      // the values of --in and --out in style.css, for lines drawn on the map

// ---------------------------------------------------------------- one drawing per kind of robot (the symbols are in index.html)
const glyphOf = d => d?.kind === "uav" ? "quad" : d?.kind === "usv" ? "boat" : d?.layout === "glider" ? "glider" : "sub";
const glyph = (name, color) => { const s = svgEl("svg", { viewBox: "-14 -14 28 28", class: "glyph", "aria-hidden": "true" }); if (color) s.style.color = color; s.append(svgEl("use", { href: `#g-${name}`, x: -14, y: -14, width: 28, height: 28 })); return s; };
const xBtn = (label, onclick) => el("button", { class: "x", "aria-label": label, title: label, onclick }, "×");

// ---------------------------------------------------------------- routing
const views = ["plan", "hangar", "emulator", "receipts"];
function route(ev) {
  const v = views.includes(location.hash.slice(1)) ? location.hash.slice(1) : "plan";
  views.forEach(x => { const a = $(`nav a[data-view=${x}]`); $(`#view-${x}`).hidden = x !== v; a.classList.toggle("on", x === v); if (x === v) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
  if (v === "plan") { setTimeout(() => chart.invalidateSize(), 0); if (ev) fillRobots(); }      // back from Robots: a robot may have become ready
  if (v === "hangar") loadDesigns();
  if (v === "receipts") loadReceipts();
  if (v === "emulator") loadEmulator();
}
addEventListener("hashchange", route);

// ---------------------------------------------------------------- data coverage + what's real vs assumed
let coverage = null;
async function loadCoverage() {
  coverage = await api("/api/env/coverage");
  if (!coverage.hours) { $("#coverage").textContent = "No weather data on the server."; return; }
  const d = s => s.slice(0, 13).replace("T", " ") + "h";
  // one entry per contiguous run of hours, so a gap of years never reads as continuous weather
  const span = ([a, b]) => a === b ? `${d(a)} (one snapshot)` : `${d(a)} → ${d(b)}`;
  $("#coverage").textContent = `Weather on the server: ${coverage.spans.map(span).join("; ")} UTC`;
  const t0 = $("#t0");
  t0.min = coverage.first.slice(0, 16); t0.max = coverage.last.slice(0, 16);
  if (!t0.value) t0.value = coverage.spans[coverage.spans.length - 1][0].slice(0, 16);
}
function chips(sources) {
  const box = $("#data-chips");
  if (!sources) { box.replaceChildren(); return; }
  const c = (label, text, kind) => el("span", { class: `chip ${kind}`, title: text }, label);
  const snap = /snapshot/.test(sources.wind), nocur = /assumed/.test(sources.current), estw = /estimated/.test(sources.waves);
  box.replaceChildren(
    c("Wind: weather model" + (snap ? " (one hour, held constant)" : ""), sources.wind, snap ? "warn" : "ok"),
    c(nocur ? "Currents: not in data — assumed 0 ± 0.25 m/s" : "Currents: ocean model", sources.current, nocur ? "warn" : "ok"),
    c(estw ? "Waves: estimated from wind" : "Waves: wave model", sources.waves, estw ? "warn" : "ok"));
}

// ---------------------------------------------------------------- chart
const chart = L.map("chart", { zoomControl: true, worldCopyJump: true }).setView([10, -95], 11);
L.control.scale({ imperial: false, position: "bottomright" }).addTo(chart);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { attribution: "© OpenStreetMap contributors", maxZoom: 18, className: "basemap" }).addTo(chart);
const layers = { field: L.layerGroup(), reach: L.layerGroup(), plan: L.layerGroup(), tracks: L.layerGroup(), now: L.layerGroup() };
Object.values(layers).forEach(l => l.addTo(chart));
let fieldInfo = null;

function barb(speed, toN, toE) {   // wind barb: staff points to where the wind comes FROM; half 5 kt, full 10, pennant 50
  const kt = speed * 1.94384, from = Math.atan2(-toE, -toN) * 180 / Math.PI;
  // drawn in currentColor: the style sheet colours barbs and arrows, so they stay readable on the day and the night map
  if (kt < 2.5) return `<svg width="14" height="14" viewBox="-7 -7 14 14"><circle r="4" fill="none" stroke="currentColor"/></svg>`;
  let p = "M0 0 L0 -22", y = -22, rest = Math.round(kt / 5) * 5, shapes = "";
  while (rest >= 50) { shapes += `<path d="M0 ${y} L9 ${y + 3} L0 ${y + 6} Z" fill="currentColor"/>`; y += 7; rest -= 50; }
  while (rest >= 10) { p += ` M0 ${y} L9 ${y - 4}`; y += 4; rest -= 10; }
  if (rest >= 5) p += ` M0 ${y} L5 ${y - 2}`;
  return `<svg width="50" height="50" viewBox="-25 -25 50 50"><g transform="rotate(${from})">${shapes}<path d="${p}" stroke="currentColor" stroke-width="1.3" fill="none"/></g></svg>`;
}
function currentArrow(n, e) {
  const sp = Math.hypot(n, e), ang = Math.atan2(e, n) * 180 / Math.PI, len = 6 + Math.min(sp, 2) * 16;
  return `<svg width="50" height="50" viewBox="-25 -25 50 50"><g transform="rotate(${ang})" stroke="currentColor" stroke-width="1.6" fill="none"><path d="M0 ${len / 2} L0 ${-len / 2} M-3.5 ${-len / 2 + 5} L0 ${-len / 2} L3.5 ${-len / 2 + 5}"/></g></svg>`;
}
let fieldTimer;
function refreshField() {
  clearTimeout(fieldTimer);
  fieldTimer = setTimeout(async () => {
    const b = chart.getBounds(), t = $("#t0").value;
    layers.field.clearLayers();
    if (!t || !(b.getNorth() > b.getSouth() && b.getEast() > b.getWest()) || b.getNorth() - b.getSouth() > 6) return;      // a map with no size yet has a box of no width or height: the server refuses it
    try {
      const f = await api(`/api/env/field?t=${t}:00&lat0=${b.getSouth()}&lat1=${b.getNorth()}&lon0=${b.getWest()}&lon1=${b.getEast()}&n=9`);
      fieldInfo = f; chips(f.sources);
      const showCurrents = !/assumed/.test(f.sources.current);       // never draw arrows for data we don't have
      f.lat.forEach((la, i) => {
        if (f.land[i]) return;
        const [wn, we] = f.wind[i], [cn, ce] = f.current[i], sp = Math.hypot(wn, we);
        L.marker([la, f.lon[i]], { icon: L.divIcon({ html: barb(sp, wn, we), className: "barb", iconSize: [50, 50], iconAnchor: [25, 25] }), keyboard: false })
          .bindTooltip(`wind ${fmt(sp)} m/s from ${fmt((Math.atan2(-we, -wn) * 180 / Math.PI + 360) % 360, 0)}°` +
            (showCurrents ? `, current ${fmt(Math.hypot(cn, ce), 2)} m/s` : "") + `, seas ~${fmt(f.hs[i])} m`).addTo(layers.field);
        if (showCurrents) L.marker([la, f.lon[i]], { icon: L.divIcon({ html: currentArrow(cn, ce), className: "cur", iconSize: [50, 50], iconAnchor: [25, 25] }), interactive: false, keyboard: false }).addTo(layers.field);
      });
      legend();
    } catch (e) { layers.field.clearLayers(); }
  }, 350);
}
chart.on("moveend", refreshField);
$("#t0").addEventListener("change", refreshField);
let legendExtra = [];
function legend(extra) {
  if (extra) legendExtra = extra;
  const items = [el("span", {}, el("i", { class: "k-barb" }), "wind (barb: flag 50 kt, line 10, half 5)")];
  if (fieldInfo && !/assumed/.test(fieldInfo.sources.current)) items.push(el("span", {}, el("i", { class: "k-cur" }), "surface current"));
  $("#legend").replaceChildren(...items, ...legendExtra);
}

// ---------------------------------------------------------------- fleet + links editor
let designs = [];
const fleet = [];
const links = [];
let pick = null;
const defaultZ = k => ({ uuv: 20, usv: 0, uav: 30 }[k] ?? 0);
function setMode(text) { const m = $("#chart-mode"); m.hidden = !text; m.textContent = text || ""; chart.getContainer().style.cursor = text ? "crosshair" : ""; }
chart.on("click", e => {
  if (!pick) return;
  const { lat, lng } = e.latlng, d = pick.drone;
  if (pick.what === "start") d.start = [lat, lng, d.start?.[2] ?? defaultZ(d.kind)];
  else d.legs.push({ type: "goto", to: [lat, lng, d.kind === "uuv" ? 100 : defaultZ(d.kind)] });
  pick = null; setMode(null); renderFleet();
});
addEventListener("keydown", e => { if (e.key === "Escape" && pick) { pick = null; setMode(null); } });

// Adding a robot: choose one of the robots that are ready, press Add, then click the map where it starts.
// The list offers first a robot the mission does not have yet.
function offerRobots() {
  const ready = designs.filter(x => x.status === "done"), next = ready.find(x => !fleet.some(f => f.design === x.id)) || ready[0];
  $("#add-pick").replaceChildren(...(ready.length ? ready.map(x => el("option", { value: x.id, selected: x === next || null }, `${x.name} (${KIND[x.kind]})`))
    : [el("option", { value: "" }, "No robot is ready yet")]));
  $("#add-drone").disabled = !ready.length;
}
async function fillRobots() { designs = await api("/api/designs").catch(() => designs); offerRobots(); }
$("#add-drone").onclick = () => {
  const dsg = designs.find(x => x.id === $("#add-pick").value);
  if (!dsg) return;
  const base = dsg.name.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  let id = base;
  for (let k = 2; fleet.some(f => f.id === id); k++) id = `${base}-${k}`;
  const n = { id, design: dsg.id, kind: dsg.kind, start: null, legs: [], color: COLORS.find(c => !fleet.some(f => f.color === c)) || COLORS[fleet.length % COLORS.length] };
  fleet.push(n);
  pick = { drone: n, what: "start" }; setMode(`Click the map where ${n.id} starts`);
  renderFleet(); offerRobots();
};
const num = (v, on, attrs = {}) => el("input", { type: "number", value: v, step: "any", class: "inline", onchange: e => on(+e.target.value), ...attrs });
const designOf = d => designs.find(x => x.id === d.design);
const isGlider = d => designOf(d)?.layout === "glider";

function legRow(d, l, i) {
  let what;
  if (l.type === "goto" && l.to === "start") what = "Come back to the start";
  else if (l.type === "goto") {
    const z = d.kind === "usv" ? null : num(l.to[2], v => l.to[2] = v, { "aria-label": d.kind === "uuv" ? "depth" : "altitude" });
    what = el("span", {}, `Go to ${fmt(l.to[0], 4)}, ${fmt(l.to[1], 4)}`, z ? (isGlider(d) ? ", gliding down to " : " at ") : "", z, z ? (d.kind === "uuv" ? " m deep" : " m up") : "");
  } else if (l.type === "hold") {
    what = el("span", {}, "Hold there for ", num(l.minutes, v => l.minutes = v, { "aria-label": "minutes to hold" }), " min, within ", num(l.tol_m, v => l.tol_m = v, { "aria-label": "hold tolerance in metres" }), " m");
  } else {
    const others = fleet.filter(f => f !== d);
    if (!l.target && others[0]) l.target = others[0].id;
    what = el("span", {}, "Stay ", num(l.offset[2], v => l.offset[2] = v, { "aria-label": "metres above the robot it follows" }), " m above ",
      el("select", { class: "inline", "aria-label": "robot to follow", onchange: e => l.target = e.target.value }, others.map(o => el("option", { value: o.id, selected: o.id === l.target || null }, o.id))),
      " for ", num(l.minutes, v => l.minutes = v, { "aria-label": "minutes to follow" }), " min, within ", num(l.tol_m, v => l.tol_m = v, { "aria-label": "follow tolerance in metres" }), " m");
  }
  return el("div", { class: "leg" }, el("span", { class: "what" }, what), xBtn("Remove this step", () => { d.legs.splice(i, 1); renderFleet(); }));
}

// A robot's card: who it is, then its route as a line of stops (the start first), then what can be added to the route.
function renderFleet() {
  $("#fleet").replaceChildren(...fleet.map((d, idx) => {
    const dsg = designOf(d);
    return el("div", { class: "drone", style: `--c:${d.color}` },
      el("header", {}, glyph(glyphOf(dsg), d.color), el("span", { class: "name" }, d.id), el("span", { class: "kind" }, KIND[d.kind]),
        xBtn(`Remove ${d.id}`, () => { fleet.splice(idx, 1); links.splice(0, links.length, ...links.filter(l => l.a !== d.id && l.b !== d.id));
          for (const f of fleet) f.legs = f.legs.filter(l => l.target !== d.id);          // a step that followed it has nothing left to follow
          renderFleet(); offerRobots(); })),
      el("div", { class: "route" },
        el("div", { class: "leg" }, el("span", { class: "what" }, d.start
            ? el("span", {}, `Start at ${fmt(d.start[0], 4)}, ${fmt(d.start[1], 4)}`, d.kind !== "usv" ? el("span", {}, ", ", num(d.start[2], v => d.start[2] = v, { "aria-label": d.kind === "uuv" ? "start depth" : "start height" }), d.kind === "uuv" ? " m deep" : " m up") : null)
            : el("em", {}, "No start point yet")),
          el("button", { class: "link", onclick: () => { pick = { drone: d, what: "start" }; setMode(`Click the map where ${d.id} starts`); } }, d.start ? "move" : "place on the map")),
        d.legs.map((l, i) => legRow(d, l, i))),
      el("div", { class: "adds" },
        el("button", { class: "add", onclick: () => { pick = { drone: d, what: "goto" }; setMode(`Click the map where ${d.id} should go`); } }, "Go to a point"),
        el("button", { class: "add", onclick: () => { d.legs.push({ type: "hold", minutes: 20, tol_m: d.kind === "uav" ? 3 : 25 }); renderFleet(); } }, "Hold there"),
        fleet.length > 1 ? el("button", { class: "add", onclick: () => { d.legs.push({ type: "follow", target: null, offset: [0, 0, d.kind === "uav" ? 30 : 0], minutes: 20, tol_m: d.kind === "uav" ? 5 : 100 }); renderFleet(); } }, "Follow a robot") : null,
        el("button", { class: "add", onclick: () => { d.legs.push({ type: "goto", to: "start" }); renderFleet(); } }, "Come back")),
      el("p", { class: "hint" }, dsg ? `Cruises at ${fmt(dsg.cruise, 2)} m/s, ${fmt(dsg.vmax, 2)} m/s at most, ${dsg.battery_wh} Wh. ` : null,
        d.start ? el("button", { class: "link", onclick: () => showReach(d) }, "Where can it reach?") : null));
  }));
  renderLinks(); drawPlan();
}

function renderLinks() {
  const ids = fleet.map(f => f.id);
  $("#links-block").hidden = fleet.length < 2;         // a range needs two robots
  $("#links").replaceChildren(...links.map((l, i) => el("div", { class: "linkrow" }, el("span", { class: "what" },
    el("select", { class: "inline", "aria-label": "first robot", onchange: e => l.a = e.target.value }, ids.map(id => el("option", { value: id, selected: id === l.a || null }, id))),
    " and ",
    el("select", { class: "inline", "aria-label": "second robot", onchange: e => l.b = e.target.value }, ids.map(id => el("option", { value: id, selected: id === l.b || null }, id))),
    " within ", num(l.max_m, v => l.max_m = v, { "aria-label": "range in metres" }), " m ",
    el("select", { class: "inline", "aria-label": "how the distance is measured", onchange: e => l.mode = e.target.value }, [["horizontal", "horizontally"], ["3d", "in 3-D"]].map(([v, t]) => el("option", { value: v, selected: v === l.mode || null }, t))),
    ", ", num(Math.round(l.need * 100), v => l.need = v / 100, { min: 1, max: 100, "aria-label": "share of the time, in percent" }), "% of the time"),
    xBtn("Remove this requirement", () => { links.splice(i, 1); renderLinks(); }))));
}
$("#add-link").onclick = () => {
  if (fleet.length < 2) return;
  links.push({ a: fleet[0].id, b: fleet[1].id, max_m: 1000, mode: "horizontal", need: 0.95 });
  renderLinks();
};

function drawPlan() {
  layers.plan.clearLayers();
  for (const d of fleet) {
    if (!d.start) continue;
    const pts = [d.start.slice(0, 2)];
    L.circleMarker(d.start.slice(0, 2), { radius: 6, color: d.color, weight: 2, fillColor: "#fff", fillOpacity: 1 }).bindTooltip(`${d.id} deployed here`).addTo(layers.plan);
    for (const l of d.legs) if (l.type === "goto") { const p = l.to === "start" ? d.start.slice(0, 2) : l.to.slice(0, 2); pts.push(p); L.circleMarker(p, { radius: 4, color: d.color, weight: 2, fillOpacity: 0 }).addTo(layers.plan); }
    L.polyline(pts, { color: d.color, weight: 2, dashArray: "5 6" }).addTo(layers.plan);
  }
}

// ---------------------------------------------------------------- where can it get to? (reachability)
async function showReach(d) {
  layers.reach.clearLayers();
  say(`Working out where ${d.id} can get to…`);
  try {
    const hours = +$("#max-hours").value || 6;
    const r = await api(`/api/reach?design=${d.design}&lat=${d.start[0]}&lon=${d.start[1]}&t=${$("#t0").value}:00&hours=${hours}&z=${d.start[2] || 0}`);
    const n = r.lat.length, cv = document.createElement("canvas"); cv.width = n; cv.height = n;
    const ctx = cv.getContext("2d"), img = ctx.createImageData(n, n);
    for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
      const h = r.hours[i][j], p = r.pessimistic_hours?.[i]?.[j], k = ((n - 1 - i) * n + j) * 4;   // canvas rows run north -> south
      if (h == null) { if (r.why[i][j] !== "land") img.data.set([213, 43, 30, 40], k); continue; }
      img.data.set(p != null || !r.pessimistic_hours ? [176, 39, 125, 115] : [176, 39, 125, 45], k);
    }
    ctx.putImageData(img, 0, 0);
    const bounds = [[r.lat[0], r.lon[0]], [r.lat[n - 1], r.lon[n - 1]]];
    L.imageOverlay(cv.toDataURL(), bounds, { interactive: false, className: "reach" }).addTo(layers.reach);
    legend([el("span", {}, el("i", { class: "k-reach" }), r.pessimistic_hours ? `${d.id} gets there even against 0.25 m/s of current` : `${d.id} gets there within ${fmt(r.horizon_h, 1)} h`),
      r.pessimistic_hours ? el("span", {}, el("i", { class: "k-reach2" }), "only if the water is slack") : null,
      el("span", {}, el("i", { class: "k-cant" }), "can't get there"),
      el("button", { class: "link", onclick: () => { layers.reach.clearLayers(); legend([]); } }, "clear")].filter(Boolean));
    say(`${d.id}: ${fmt(r.speed_through_fluid, 2)} m/s through the ${r.flow_kind === "wind" ? "air" : "water"}, endurance ${fmt(r.endurance_h, 1)} h, horizon ${fmt(r.horizon_h, 1)} h.` + (r.note ? ` ${r.note}` : "") + (r.warning ? ` Note: ${r.warning}.` : ""));
    chart.fitBounds(bounds, { padding: [10, 10] });
  } catch (e) { say(e.message, true); }
}

// ---------------------------------------------------------------- run + results
function say(t, err) { const h = $("#run-status"); h.textContent = t; h.classList.toggle("err", !!err); }
// the bar under the Run button. null: busy, for a time nobody knows (queued, fetching data); a share from 0 to 1: that far through; false: put away
const runLabel = m => `${m.name ? m.name + " · " : ""}${m.t0?.replace("T", " ").slice(0, 16) || ""}: ${m.drones.join(", ")}`;
// Earlier runs: a run takes minutes, so every finished one on the server can be opened again from a list (newest first, as the server gives them).
async function fillRuns(open) {
  const done = (await api("/api/missions").catch(() => [])).filter(m => m.state === "done");
  $("#past-runs").replaceChildren(el("option", { value: "" }, done.length ? "Open an earlier run…" : "No finished run yet"),
    ...done.map(m => el("option", { value: m.id, selected: m.id === open || null }, runLabel(m))));
}
async function openRun(kind, id) {
  try {
    const m = await api(`/api/${kind}s/${id}`);
    if (!m.result) return say(`That ${kind} hasn't finished (${m.status?.state}).`, true);
    if (m.mission?.t0) $("#t0").value = m.mission.t0.slice(0, 16);
    showResult({ id, kind, mission: m.mission, result: m.result }); say(`Showing ${kind} ${id}.`);
    history.replaceState(null, "", `?${kind}=${id}#plan`);      // the address bar is a link to the run that is open
  } catch (e) { say(e.message, true); }
}
$("#past-runs").onchange = e => { if (e.target.value) openRun("mission", e.target.value); };
function progress(p) { const b = $("#run-progress"); b.hidden = p === false; if (p == null || p === false) b.removeAttribute("value"); else b.value = p; }
$("#run").onclick = async () => {
  if (!fleet.length) return say("Add a robot first.", true);
  const bad = fleet.find(d => !d.start);
  if (bad) return say(`${bad.id} has no start point yet: place it on the map.`, true);
  const body = {
    t0: $("#t0").value + ":00", max_hours: +$("#max-hours").value, samples: +$("#samples").value, reserve: +$("#reserve").value / 100,
    drones: fleet.map(d => ({ id: d.id, design: d.design, start: d.start, legs: d.legs.length ? d.legs : [{ type: "hold", minutes: 10, tol_m: 50 }] })),
    links: links.map(l => ({ ...l })),
  };
  $("#run").disabled = true; progress(null); $("#results").replaceChildren(); layers.tracks.clearLayers(); layers.now.clearLayers(); current = null; $("#scrubber").hidden = true;
  playing = false; $("#play").textContent = "Play";      // the animation of the run that is put away stops with it
  try { const { id } = await post("/api/missions", body); await pollMission(id); } catch (e) { say(e.message, true); }
  $("#run").disabled = false; progress(false);
};
async function pollMission(id) {
  for (;;) {
    const m = await api(`/api/missions/${id}`), st = m.status || {};
    if (st.state === "done") {
      say(`Simulated ${mmss(m.result.t_sim)} of mission time: ${m.result.samples > 1 ? `the nominal run and ${m.result.fleet?.runs ?? m.result.samples - 1} more` : "one run"}.`); showResult(m);
      history.replaceState(null, "", `?mission=${id}#plan`);      // the address bar is now a link to this result
      fillRuns(id);
      return m;
    }
    if (st.state === "failed") { say(st.error || "The simulation failed.", true); return; }
    progress(st.state === "queued" || st.step === "fetching ocean data" ? null : st.progress || 0);
    say(st.state === "queued" ? "Waiting for the simulator…" : st.step === "fetching ocean data" ? "Fetching currents and waves. If the ocean server does not answer, the run uses a wider uncertainty instead…"
      : `Simulating… ${Math.round((st.progress || 0) * 100)}% of the time budget`);
    await new Promise(r => setTimeout(r, 2000));
  }
}

let current = null;
// One verdict: who, the call (its colour comes from data-v in the style sheet), why, what to distrust, and what would fix it.
function verdictBlock(r, title, sub, badges = [], mark = null) {
  return el("div", { class: "verdict", "data-v": r.verdict },
    el("div", { class: "head" }, mark, el("span", { class: "who" }, title), el("span", { class: "call" }, r.verdict)),
    el("p", { class: "why" }, sub),
    badges.length ? el("div", { class: "chips badges" }, ...badges.map(([t, tip]) => el("span", { class: "chip warn", title: tip }, t))) : null,
    r.advice?.length ? el("ul", { class: "fixes" }, el("li", { class: "lead" }, "What would make it pass"), ...r.advice.map(a => el("li", {}, a))) : null);
}
// what the reader must not take for granted about this result: a stand-in platform, and coefficients that were guessed, not computed
function badgesFor(design, kind, src) {
  const out = [];
  if (design?.sample) out.push(["example robot, not yours", "A stand-in platform (its numbers are not from a real vehicle). Set up your own under Robots to test yours."]);
  for (const k of ["drag", "resistance"]) {
    const v = src?.[k];
    if (v && /^estimate/.test(v)) out.push([`${k}: ${v}`, `This ${k} was not computed by CFD (it failed, was skipped, or only covers other directions), so its spread is ±30%.`]);
  }
  if (kind === "usv" && src && !src.resistance) out.push(["resistance: not computed", "No free-surface CFD for this hull: forward resistance is an estimate."]);
  return out;
}
const pct = r => r.p_interval && r.runs ? `${fmt((r.p_success ?? NaN) * 100, 0)}% of ${r.runs} runs (90% sure the true rate is ${fmt((r.p_interval[0] ?? NaN) * 100, 0)}–${fmt((r.p_interval[1] ?? NaN) * 100, 0)}%)` : `${fmt((r.p_success ?? NaN) * 100, 0)}%`;

function showResult(m) {
  const res = m.result, ids = m.mission.drones.map(x => x.id);
  const color = id => fleet.find(f => f.id === id)?.color || COLORS[ids.indexOf(id) % COLORS.length];
  if (res.env) chips(res.env);
  const designFor = id => designs.find(x => x.id === m.mission.drones.find(y => y.id === id)?.design);
  // what the run says of its own robot decides; the list of robots only answers for a run made before it said (and the plan never does)
  const kinds = {};
  for (const id of ids) kinds[id] = res.drones[id].kind || designFor(id)?.kind || (res.drones[id].track.some(r => r.z?.[0] < -2) ? "uuv" : null);      // null: unknown, drawn as a dash
  const kindOf = id => kinds[id];
  const capOf = id => res.drones[id].battery_wh ?? designFor(id)?.battery_wh;
  const rate = r => res.mode === "emulator" ? "One flight" : pct(r);      // a flight of the firmware is one run: no rate
  const glyphFor = id => glyphOf({ kind: kindOf(id), layout: designFor(id)?.layout });
  // a run made before the forces were recorded has no `f` (nor speed, power, g) in its track rows: those views then say so instead of drawing nothing
  const tele = id => !!res.drones[id].track.find(r => r.f);
  current = { m, ids, color, kindOf, glyphFor, capOf, tele, story: {}, cells: {}, tmax: Math.max(...ids.map(id => res.drones[id].track.at(-1)?.t || 0), 1) };
  const parts = [];
  if (res.fleet) {      // the answer first
    const why = res.fleet.reasons.length ? res.fleet.reasons.slice(0, 3).map(x => `${x.reason} (${fmt((x.share ?? NaN) * 100, 0)}% of runs)`).join("; ") : `Every robot did its job and every range requirement held, in every run${res.fleet.verdict === "MARGINAL" ? ", but the runs are too few to be sure" : ""}.`;
    const hero = verdictBlock(res.fleet, "The whole mission", `${rate(res.fleet)}. ${why}${why.endsWith(".") ? "" : "."}`);      // a reason starts with a robot's name, which is left as it is written
    hero.classList.add("hero"); parts.push(hero);
  }
  if (res.mode === "emulator") parts.push(el("p", { class: "note ok" }, `Flown by real autopilot firmware: ${Object.values(res.firmware).join(", ")}`));
  for (const w of res.warnings || []) parts.push(el("p", { class: "note" }, w));
  // each robot: its verdict, then what it does in order (a list of moments to jump to), then the summary that was here before
  parts.push(el("h3", {}, ids.length > 1 ? "Each robot" : "The robot"));
  for (const id of ids) {
    const r = res.drones[id];
    const legs = (r.legs || []).map(l => l.type === "goto" ? (l.eta_min_p50 != null ? `arrives in ${fmt(l.eta_min_p50, 0)} min` + (l.completed > 0 && l.completed < 1 ? ` in ${fmt((l.completed ?? NaN) * 100, 0)}% of runs` : "") : "doesn't arrive") : `${l.type} within ${fmt(l.err95_m_p50, 0)} m`).join(" → ");
    const why = r.reasons?.length ? r.reasons.slice(0, 2).map(x => x.reason).join("; ") : res.mode === "emulator" ? "did its job" : "did its job in every run";
    const card = verdictBlock(r, id, `${rate(r)}. ${why[0].toUpperCase() + why.slice(1)}.`, badgesFor(designFor(id), kindOf(id), r.sources), glyph(glyphFor(id), color(id)));
    card.style.setProperty("--c", color(id));
    card.append(storyBlock(id, r.events), el("dl", {},
      el("div", {}, el("dt", {}, "legs"), el("dd", {}, legs || "—")),
      el("div", {}, el("dt", {}, "battery left at the end"), el("dd", {}, `${fmt((r.battery_left_p50 ?? NaN) * 100, 0)}%`)),
      el("div", {}, el("dt", {}, "cruise speed"), el("dd", {}, r.cruise_mps != null ? `${fmt(r.cruise_mps, 2)} m/s` : "—"))));
    parts.push(card);
  }
  if (res.links?.length) { parts.push(el("h3", {}, "Staying in range")); for (const lk of res.links) parts.push(linkCard(lk)); }
  parts.push(el("h3", { id: "now-head" }, "At 0:00"), el("p", { class: "hint" }, "Move the time slider under the map, press Play, or pick a moment above."), nowBlock(ids));
  parts.push(el("h3", {}, "Over time"), el("p", { class: "hint sub" }, "Depth and height"), profileChart(res, ids, color, kindOf));
  const withF = ids.filter(tele);
  if (!withF.length) parts.push(el("p", { class: "note" }, res.mode === "emulator" ? "A flight of the firmware records position and attitude only: speed, power and forces are not drawn."
    : "This run was made before speed, power and forces were recorded: run it again to get them."));
  else {
    const key = el("p", { class: "hint" }, ...withF.flatMap((id, i) => [i ? ", " : "", el("span", { class: "swatch", style: `--c:${color(id)}` }), id]));
    parts.push(el("p", { class: "hint sub" }, "Speed over the ground (m/s)"),
      lineChart("m/s", withF.map(id => ({ rows: res.drones[id].track, get: r => r.spd, color: color(id), peak: res.drones[id].peaks?.speed_mps, name: withF.length > 1 ? id : "" })), "Speed over the ground against mission time"), key.cloneNode(true));
    parts.push(el("p", { class: "hint sub" }, "Power drawn (W)"),
      lineChart("W", withF.map(id => ({ rows: res.drones[id].track, get: r => r.pw, color: color(id), peak: res.drones[id].peaks?.power_w, name: withF.length > 1 ? id : "" })), "Power drawn against mission time"), key);
    for (const id of withF) {
      const r = res.drones[id], pk = r.peaks || {};
      const jump = (label, p, unit, d) => p?.v != null && p.t != null ? el("button", { class: "link", onclick: () => jumpTo({ t: p.t }) }, `${label} ${fmt(p.v, d)}${unit === "°" ? "" : " "}${unit} at ${hms(p.t)}`) : null;
      const most = [jump("g-load", pk.g, "g", 2), jump("roll", pk.roll_deg, "°", 0)].filter(Boolean);
      parts.push(el("p", { class: "hint sub" }, `Forces on ${id} (N)`),
        lineChart("N", [{ rows: r.track, get: x => mag(x.f?.thrust), color: color(id), peak: pk.thrust_n, name: "thrust" },
          { rows: r.track, get: x => mag(x.f?.drag), color: color(id), dash: true, peak: pk.drag_n, name: "drag" }], `Thrust and drag on ${id} against mission time`),
        el("p", { class: "hint" }, "Solid: thrust, from the propellers. Dashed: drag, on the hull. Both are sizes of the force, whatever its direction. Peaks are the largest of the once-a-second readings, so a spike shorter than a second can be missed. The first 10 s are the simulation settling at launch: a spike there runs off the scale and is not counted as a peak.",
          most.length ? el("span", {}, " Highest: ", ...most.flatMap((b, i) => [i ? ", " : "", b]), ".") : null));
    }
  }
  if (m.id) parts.push(el("h3", {}, "Get the data"), dataBlock(m.kind || "mission", m.id, ids));
  $("#results").replaceChildren(...parts);
  $("#tab-result").checked = true;                  // the panel turns to the answer
  layers.tracks.clearLayers();
  const all = [];
  for (const id of ids) {
    const tr = res.drones[id].track;
    for (let s = Math.min(8, tr[0]?.lat.length || 0) - 1; s >= 0; s--) {
      const pts = tr.map(row => [row.lat[s], row.lon[s]]);
      L.polyline(pts, { color: color(id), weight: s ? 1 : 2.5, opacity: s ? 0.25 : 1 }).addTo(layers.tracks);
      if (!s) all.push(...pts);
    }
  }
  legend([el("span", {}, el("i", { class: "k-trk" }), "track (faint: the other runs)"),
    ...((res.links || []).length ? [el("span", {}, el("i", { class: "k-ok" }), "in range now"), el("span", {}, el("i", { class: "k-bad" }), "out of range now")] : []),
    ...((res.links || []).some(l => l.from_min || l.until_min != null) ? [el("span", {}, el("i", { class: "k-off" }), "not required now")] : [])]);
  if (all.length) chart.fitBounds(all, { padding: [40, 40], maxZoom: 17 });
  $("#scrubber").hidden = false;
  scrub(current.tmax);
  for (const s of Object.values(current.story)) s.list.scrollTop = 0;      // the story reads from its start, though the map opens on the end
}

// what a robot does, in order: one button per moment (the scrubber and the map go there); the one at the scrubbed time is marked
function storyBlock(id, evs) {
  const head = el("p", { class: "sub" }, "What happens");
  if (!evs?.length) return el("div", { class: "story-wrap" }, head, el("p", { class: "hint" }, "This run has no step-by-step account. The track on the map and the charts below still show what it did."));
  const list = el("ol", { class: "story", "aria-label": `What ${id} does, in order` },
    evs.map(e => el("li", {}, el("button", { class: "ev", "data-k": e.kind, onclick: () => jumpTo(e) },
      el("span", { class: "t" }, hms(e.t)), el("span", { class: "mk", "aria-hidden": "true" }), el("span", { class: "tx" }, e.text)))));
  current.story[id] = { list, evs, on: -1 };
  return el("div", { class: "story-wrap" }, head, list);
}
function jumpTo(e) {
  if (!current) return;
  playing = false; $("#play").textContent = "Play";
  scrub(Math.min(Math.max(e.t, 0), current.tmax));
  if (e.lat != null && e.lon != null) chart.panTo([e.lat, e.lon]);
}
function markStory(t) {
  for (const s of Object.values(current.story)) {
    let i = -1;
    while (i + 1 < s.evs.length && s.evs[i + 1].t <= t) i++;
    if (i === s.on) continue;
    const old = s.list.children[s.on]?.firstChild, now = s.list.children[i]?.firstChild;
    old?.classList.remove("on"); old?.removeAttribute("aria-current");
    s.on = i;
    if (!now) continue;
    now.classList.add("on"); now.setAttribute("aria-current", "step");
    const li = now.parentNode;      // kept in view inside its own list; the pane itself does not move
    if (li.offsetTop < s.list.scrollTop || li.offsetTop + li.offsetHeight > s.list.scrollTop + s.list.clientHeight) s.list.scrollTop = li.offsetTop - s.list.clientHeight / 2;
  }
}

// the state of each robot at the scrubbed time, from the nominal run (track index 0); a value the run did not record is a dash
function nowBlock(ids) {
  const { color, glyphFor, kindOf, tele } = current;
  return el("div", { class: "now" }, ids.map(id => {
    const c = {}, cell = (k, label, wide) => el("div", { class: wide ? "wide" : null }, el("dt", {}, label), c[k] = el("dd", {}, "—"));
    const kind = kindOf(id);
    if (!current.m.result.drones[id].track.length) return el("div", { class: "nowbot", style: `--c:${color(id)}` }, el("header", {}, glyph(glyphFor(id), color(id)), id), el("p", { class: "hint" }, "No track was recorded for this robot."));
    const cells = [cell("pos", "position", true), cell("z", kind === "uuv" ? "depth" : kind === "uav" ? "height" : kind === "usv" ? "on the water" : "depth or height"), cell("bat", "battery")];
    if (tele(id)) cells.push(cell("spd", "speed"), cell("pw", "power"), cell("thr", "thrust"), cell("drag", "drag"), cell("g", "g-load"));
    current.cells[id] = c;
    return el("div", { class: "nowbot", style: `--c:${color(id)}` }, el("header", {}, glyph(glyphFor(id), color(id)), id), el("dl", {}, cells));
  }));
}
function fillNow(id, r) {
  const c = current.cells[id]; if (!c) return;
  const kind = current.kindOf(id), cap = current.capOf(id), used = r.wh?.[0];
  c.pos.textContent = `${fmt(r.lat?.[0], 5)}, ${fmt(r.lon?.[0], 5)}`;
  c.z.textContent = kind === "uuv" ? withUnit(Math.max(0, -(r.z?.[0] ?? NaN)), 1, "m") : kind === "uav" ? withUnit(r.z?.[0], 1, "m") : kind === "usv" ? "surface" : "—";      // a depth is never negative: a sub a few cm up reads 0.0, not -0.0
  const left = cap && used != null ? 100 - used / cap * 100 : NaN;     // the nominal run's battery is the robot's own (its scale is 1)
  c.bat.textContent = Number.isNaN(left) ? withUnit(used, 0, "Wh used") : `${fmt(left, 0)}% left`;
  c.bat.title = `${fmt(used, 1)} Wh used`;
  if (!c.spd) return;
  c.spd.textContent = withUnit(r.spd, 2, "m/s");
  c.spd.title = `${fmt(r.spd_w, 2)} m/s through the ${kind === "uav" ? "air" : "water"}`;
  c.pw.textContent = withUnit(r.pw, 0, "W");
  c.thr.textContent = withUnit(mag(r.f?.thrust), 1, "N");
  c.drag.textContent = withUnit(mag(r.f?.drag), 1, "N");
  c.g.textContent = withUnit(r.g, 2, "g");
}

// a small chart of one quantity over mission time: one line per series, its peak marked and labelled on the line itself
const SETTLE_S = 10;      // cafe/story.py SETTLE_S: the first seconds are the simulation settling from its starting pose
function lineChart(unit, series, title) {
  const W = 380, H = 130;
  let hi = 0;
  for (const s of series) for (const r of s.rows) { const v = s.get(r); if (Number.isFinite(v) && r.t >= SETTLE_S) hi = Math.max(hi, v); }      // the axis fits the run after launch settling, as the peaks do
  for (const s of series) if (Number.isFinite(s.peak?.v)) hi = Math.max(hi, s.peak.v);
  const d = hi < 5 ? 2 : hi < 50 ? 1 : 0;      // the peak labels' decimals
  const p10 = 10 ** Math.floor(Math.log10(hi * 1.1 || 1));
  hi = hi > 0 ? Math.ceil(hi * 1.1 / p10 * 2) / 2 * p10 : 1;      // the top of the axis: a round number a little above the highest value
  const { s: svg, X, Y } = axes(W, H, 0, hi, "mission time", Number.isInteger(hi) ? 0 : hi >= 1 ? 1 : 2, title);
  const placed = [];
  for (const s of series) {
    const step = Math.max(1, Math.floor(s.rows.length / 400));
    const pts = s.rows.filter((r, i) => i % step === 0 && Number.isFinite(s.get(r))).map(r => `${X(r.t)},${Y(Math.min(s.get(r), hi))}`).join(" ");
    svg.append(svgEl("polyline", { points: pts, fill: "none", stroke: s.color, "stroke-width": 1.8, "stroke-dasharray": s.dash ? "5 4" : "none" }));
  }
  for (const s of series) {      // peaks after the lines, so a label is never under another line
    let p = s.peak;
    if (!Number.isFinite(p?.v) || !Number.isFinite(p?.t)) {         // the run sent no peak: the highest recorded value of the line
      p = null;
      for (const r of s.rows) { const v = s.get(r); if (Number.isFinite(v) && (!p || v > p.v)) p = { v, t: r.t }; }
    }
    if (!p) continue;
    const x = X(p.t), y = Y(p.v), right = x > W * 0.62;
    svg.append(svgEl("circle", { cx: x, cy: y, r: 3, fill: s.color, class: "peak" }));
    let ly = y < 20 ? y + 12 : y - 5;
    while (placed.some(([px, py]) => Math.abs(px - x) < 130 && Math.abs(py - ly) < 11)) ly += 11;      // two labels never print on top of each other
    placed.push([x, ly]);
    const n = svgEl("text", { x: right ? x - 6 : x + 6, y: ly, "text-anchor": right ? "end" : "start", class: "plabel" });
    n.textContent = `${s.name ? s.name + " " : ""}max ${fmt(p.v, d)} ${unit}`;
    svg.append(n);
  }
  cursor(svg, X, H, W);
  return el("div", { class: "linkcard flat" }, svg);
}

// where to download a run: each file named, with what is in it
function dataBlock(kind, id, ids) {
  const base = `/api/${kind}s/${encodeURIComponent(id)}`;
  const item = (href, name, what, file) => el("li", {}, el("a", { href, download: file }, name), el("span", {}, what));
  return el("ul", { class: "data" },
    kind === "mission" ? ids.map(rid => item(`${base}/drones/${encodeURIComponent(rid)}.csv`, `${rid}.csv`,
      "One row per second for this robot: position, depth or height, attitude, battery used, and on new runs speed, power and forces.", `${id}-${rid}.csv`)) : null,
    kind === "mission" ? item(`${base}/events.csv`, "events.csv", "What happens, for every robot: time, robot, what, and where.", `${id}-events.csv`) : null,
    item(base, `${kind} ${id} (JSON)`, "Everything: the plan, the verdicts and reasons, and every run's track.", `${kind}-${id}.json`));
}

function rowAt(track, t) { let lo = 0, hi = track.length - 1; while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (track[mid].t <= t) lo = mid; else hi = mid - 1; } return track[lo]; }
function scrub(t) {
  if (!current) return;
  const { m, ids, color, kindOf, glyphFor } = current, res = m.result;
  $("#tslider").value = t / current.tmax; $("#tclock").textContent = hms(t);
  const head = $("#now-head"); if (head) head.textContent = `At ${hms(t)}`;
  markStory(t);
  layers.now.clearLayers();
  const pos = {};
  for (const id of ids) {
    const r = rowAt(res.drones[id].track, t);
    if (!r) continue;      // no track was recorded for this robot
    fillNow(id, r);
    pos[id] = [r.lat[0], r.lon[0], r.z[0]];
    const kind = kindOf(id), where = kind === "uuv" ? `${fmt(Math.max(0, -(r.z[0] ?? NaN)), 0)} m deep` : kind === "uav" ? `${fmt(r.z[0], 0)} m up` : kind === "usv" ? "on the surface" : "";
    // the drawing is turned to the simulated heading (yaw, degrees clockwise from north), which is not always the way it is drifting
    L.marker(pos[id].slice(0, 2), { keyboard: false, icon: L.divIcon({ className: "veh", iconSize: [30, 30], iconAnchor: [15, 15],
      html: `<svg viewBox="-14 -14 28 28" style="color:${color(id)};transform:rotate(${(r.yaw?.[0] ?? 0).toFixed(0)}deg)"><use href="#g-${glyphFor(id)}" x="-14" y="-14" width="28" height="28"/></svg>` }) })
      .bindTooltip(where ? `${id}, ${where}` : id).addTo(layers.now);
  }
  for (const lk of res.links || []) {
    const a = pos[lk.a], b = pos[lk.b]; if (!a || !b) continue;
    const dh = chart.distance(a.slice(0, 2), b.slice(0, 2)), d = lk.mode === "3d" ? Math.hypot(dh, a[2] - b[2]) : dh, ok = d <= lk.max_m;
    const off = t < (lk.from_min || 0) * 60 || (lk.until_min != null && t > lk.until_min * 60);   // outside its window: not judged
    L.polyline([a.slice(0, 2), b.slice(0, 2)], off ? { color: "#8a8f98", weight: 1.5, dashArray: "2 6" }
      : { color: ok ? IN_RANGE : OUT_OF_RANGE, weight: 3, dashArray: ok ? null : "6 6" })
      .bindTooltip(`${lk.a} ↔ ${lk.b}: ${fmt(d, 0)} m` + (off ? " (not required now)" : ` (needs ≤ ${lk.max_m} m)`)).addTo(layers.now);
  }
  document.querySelectorAll(".cursor").forEach(c => { const W = +c.dataset.w, x = 40 + (t / current.tmax) * (W - 50); c.setAttribute("x1", x); c.setAttribute("x2", x); });
}
let playing = false;
$("#tslider").oninput = e => { if (!current) return; playing = false; $("#play").textContent = "Play"; scrub(+e.target.value * current.tmax); };
$("#play").onclick = () => {
  if (!current) return;
  playing = !playing; $("#play").textContent = playing ? "Pause" : "Play";
  let last = performance.now(), t = +$("#tslider").value * current.tmax;
  if (t >= current.tmax) t = 0;
  const speed = Math.max(current.tmax / 40, 1);    // the whole mission plays in ~40 s
  (function loop(now) { if (!playing || !current) return; t = Math.min(t + (now - last) / 1000 * speed, current.tmax); last = now; scrub(t); if (t < current.tmax) requestAnimationFrame(loop); else { playing = false; $("#play").textContent = "Play"; } })(last);
};

// small SVG time-series charts: x = mission time, a cursor line follows the scrubber
function axes(W, H, ylo, yhi, label, d = 0, title = label) {
  const s = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "tchart", role: "img", "aria-label": title });
  const T = current?.tmax || 1;
  const X = t => 40 + (t / T) * (W - 50), Y = v => 8 + (1 - (v - ylo) / ((yhi - ylo) || 1)) * (H - 26);
  s.append(svgEl("line", { x1: 40, x2: W - 10, y1: H - 18, y2: H - 18, class: "axis" }));
  const txt = (x, y, a, t) => { const n = svgEl("text", { x, y, "text-anchor": a, class: "tick" }); n.textContent = t; s.append(n); };
  txt(36, Y(ylo) + 4, "end", fmt(ylo, d)); txt(36, Y(yhi) + 4, "end", fmt(yhi, d));
  txt(W - 10, H - 4, "end", hms(T)); txt(40, H - 4, "start", label);
  return { s, X, Y, txt };
}
function cursor(s, X, H, W) { s.append(svgEl("line", { x1: X(0), x2: X(0), y1: 4, y2: H - 18, class: "cursor", "data-w": W })); }
function linkCard(lk) {
  const tl = lk.timeline, W = 380, H = 120;
  const hi = Math.max(lk.max_m * 1.4, ...(tl.p90.length ? tl.p90 : [0]), ...(tl.nominal.length ? tl.nominal : [0]));
  const { s, X, Y, txt } = axes(W, H, 0, hi, "separation (m)", 0, `Distance between ${lk.a} and ${lk.b} against mission time, limit ${lk.max_m} m`);
  s.append(svgEl("rect", { x: 40, y: 8, width: W - 50, height: Math.max(Y(lk.max_m) - 8, 0), class: "toofar" }));
  if (tl.t.length) {
    const band = tl.t.map((t, i) => `${X(t)},${Y(tl.p90[i])}`).join(" ") + " " + tl.t.map((t, i) => `${X(t)},${Y(tl.p10[i])}`).reverse().join(" ");
    s.append(svgEl("polygon", { points: band, class: "band" }));
    s.append(svgEl("polyline", { points: tl.t.map((t, i) => `${X(t)},${Y(tl.nominal[i])}`).join(" "), class: "nominal" }));
  }
  s.append(svgEl("line", { x1: 40, x2: W - 10, y1: Y(lk.max_m), y2: Y(lk.max_m), class: "limit" }));
  txt(W - 12, Y(lk.max_m) - 4, "end", `limit ${lk.max_m} m`);
  cursor(s, X, H, W);
  const v = lk.verdict || (lk.p_success >= 0.9 ? "GO" : "NO-GO");     // older results carry no verdict
  return el("div", { class: "linkcard", "data-v": v },
    el("div", { class: "head" }, el("span", { class: "who" }, `${lk.a} ↔ ${lk.b}`), el("span", { class: "call" }, v)),
    el("p", { class: "hint" }, `Within ${lk.max_m} m for ${fmt((lk.need ?? NaN) * 100, 0)}% of the time in ${fmt((lk.p_success ?? NaN) * 100, 0)}% of runs.`),
    s,
    el("p", { class: "hint key" }, "Line: the nominal run. Shaded: the middle 80% of runs. Red: too far apart."),
    el("p", { class: "hint" }, `In range ${fmt((lk.in_range_p50 ?? NaN) * 100, 0)}% of the time in a typical run (worst 10% of runs: ${fmt((lk.in_range_p10 ?? NaN) * 100, 0)}%). ` +
      `Longest gap: ${fmt(lk.longest_outage_s_p50, 0)} s typical, ${fmt(lk.longest_outage_s_p90, 0)} s in a bad run.` +
      (lk.never_acquired > 0 ? ` Never got within range in ${fmt(lk.never_acquired * 100, 0)}% of runs.` : "")),
    lk.advice?.length ? el("ul", { class: "fixes" }, el("li", { class: "lead" }, "What would make it pass"), ...lk.advice.map(a => el("li", {}, a))) : null);
}
function profileChart(res, ids, color, kindOf) {
  const W = 380, H = 160;
  let lo = 0, hi = 0;
  for (const id of ids) for (const r of res.drones[id].track) { lo = Math.min(lo, r.z[0]); hi = Math.max(hi, r.z[0]); }
  hi = Math.max(hi * 1.1, 5); lo = Math.min(lo * 1.1, -5);
  const { s, X, Y } = axes(W, H, lo, hi, "height above sea level (m); below 0 is depth", 0, "Depth and height of each robot against mission time");
  s.insertBefore(svgEl("rect", { x: 40, y: Y(0), width: W - 50, height: Math.max(Y(lo) - Y(0), 0), class: "sea" }), s.firstChild);
  s.append(svgEl("line", { x1: 40, x2: W - 10, y1: Y(0), y2: Y(0), class: "surface" }));
  for (const id of ids) {
    const tr = res.drones[id].track, step = Math.max(1, Math.floor(tr.length / 400));
    s.append(svgEl("polyline", { points: tr.filter((_, i) => i % step === 0).map(r => `${X(r.t)},${Y(r.z[0])}`).join(" "), fill: "none", stroke: color(id), "stroke-width": 1.8 }));
  }
  cursor(s, X, H, W);
  return el("div", { class: "linkcard" }, s, el("p", { class: "hint" }, ...ids.flatMap((id, i) => [i ? ", " : "", el("span", { class: "swatch", style: `--c:${color(id)}` }), `${id}${KIND[kindOf(id)] ? ` (${KIND[kindOf(id)]})` : ""}`])));
}

// ---------------------------------------------------------------- hangar
let designTimer = null, shapeDefs = null, shown = null, shownAt = null;      // shown: the robot whose detail is open; shownAt: its status and step in the list when it was drawn
const stateOf = id => { const d = designs.find(x => x.id === id); return d ? `${d.status} ${d.step}` : null; };
async function loadDesigns() {
  designs = await api("/api/designs");
  $("#designs").replaceChildren(...designs.map(d => el("div", { class: `design${d.id === shown ? " on" : ""}`, "data-id": d.id, role: "button", tabindex: 0, onclick: () => showDesign(d.id), onkeydown: e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); showDesign(d.id); } } },
    el("span", { class: "badge" }, glyph(glyphOf(d))),
    el("div", {}, el("div", { class: "dname" }, d.name, d.sample ? el("span", { class: "tag" }, "example") : null), el("div", { class: "meta" }, `${KIND[d.kind]}, ${fmt(d.mass, 1)} kg, ${d.power_w} W, ${d.battery_wh} Wh`)),
    el("span", { class: `state ${d.status}` }, d.status === "running" ? d.step : d.status === "done" ? "ready" : d.status),
    d.status === "running" ? el("div", { class: "bar" }, el("i", { style: `width:${Math.round(d.progress * 100)}%` })) : null)));
  const at = stateOf(shown);
  if (at === null && designs.length) showDesign(designs[0].id);          // never an empty page: the first robot is open
  else if (at !== null && at !== shownAt) showDesign(shown);              // it moved on (a new step, or finished): draw its detail again
  clearTimeout(designTimer);
  if (designs.some(d => d.status === "running" || d.status === "queued")) designTimer = setTimeout(() => !$("#view-hangar").hidden && loadDesigns(), 5000);
}
const SRC = v => el("span", { class: `tag ${/cfd|bem/.test(String(v)) ? "cfd" : ""}` }, v);
async function showDesign(id) {
  shown = id; shownAt = stateOf(id);
  for (const n of document.querySelectorAll(".design")) n.classList.toggle("on", n.dataset.id === id);
  const d = await api(`/api/designs/${id}`);
  const r = d.result || {}, g = r.geometry || {}, f = r.fea || {}, p = r.performance || r.estimates || {}, hg = r.hangar || {};
  const facts = [];
  const fact = (k, v, extra) => facts.push(el("div", { class: "fact" }, el("dt", {}, k), el("dd", {}, v, extra || null)));
  const gciText = (gci) => gci == null ? " no index" : ` ±${fmt(gci * 100, 0)}%`;   // null: the server's NaN (no index for this direction), not a converged grid
  if (g.length) fact("size", `${fmt(g.length, 2)} × ${fmt(g.beam, 2)} × ${fmt(g.height, 2)} m`);
  if (p.cruise) fact("cruise / max speed", `${fmt(p.cruise, 2)} / ${fmt(p.vmax, 2)} m/s`);
  if (g.draft) fact("draft / stability (GM)", `${fmt(g.draft, 3)} / ${fmt(g.gm, 3)} m`);
  if (g.net_buoyancy_N != null) fact("net buoyancy", `${fmt(g.net_buoyancy_N, 1)} N`, el("small", {}, Math.abs(g.net_buoyancy_N) < 1 ? " neutral" : g.net_buoyancy_N > 0 ? " floats up" : " sinks"));
  if (hg.cfd) { const q = 0.5 * hg.cfd.rho * hg.cfd.speed ** 2; for (const [dir, x] of Object.entries(hg.cfd.dirs)) { const ax = { x: 0, y: 1, z: 2 }[dir[1]], s = dir[0] === "+" ? 1 : -1; fact(`drag area ${dir}`, `${fmt(-s * (x.force[ax] ?? NaN) / q, 4)} m²`, el("small", {}, gciText(x.gci))); } }
  if (hg.fs) for (const [U, x] of Object.entries(hg.fs.speeds)) fact(`resistance @ ${fmt(+U, 2)} m/s`, `${fmt(x.resistance, 2)} N`, el("small", {}, gciText(x.gci)));
  if (hg.bem) { const A = hg.bem.added_mass; fact("added mass surge/sway/heave", `${fmt(A[0][0], 1)} / ${fmt(A[1][1], 1)} / ${fmt(A[2][2], 1)} kg`); }
  const cases = f.cases || [];
  const sfClass = sf => sf == null ? "" : sf < 1 ? "bad" : sf < 1.5 ? "warn" : "good";
  const viewer = el("div", { id: "viewer" });
  const caseSel = cases.length ? el("select", { class: "inline", onchange: e => { viewer.replaceChildren(); showModel(id, viewer, e.target.value); } },
    cases.map(c => el("option", { value: c.key, selected: c.name === f.worst_case || null }, c.name))) : null;
  const log = el("div", { class: "log" }, (d.log || []).join("\n") || "waiting in the queue");
  // top to bottom: what it is and looks like, how it performs, whether it holds together, then the working behind the numbers
  $("#design-detail").replaceChildren(...[
    el("h1", {}, d.name, d.sample ? el("span", { class: "tag" }, "example") : null),
    el("p", { class: "lede" }, `${KIND[d.kind]}, ${fmt(d.spec.mass, 1)} kg, ${d.spec.power_w} W, ${d.spec.battery_wh} Wh${d.spec.shape ? `, built from a ${d.spec.shape} shape` : ""}`),
    ...(d.errors || []).map(e => el("div", { class: "note bad" }, e)), ...(d.warnings || []).map(w => el("div", { class: "note" }, w)),
    el("div", { class: "viewer-wrap" }, viewer, caseSel ? el("label", { class: "case" }, "Stress for", caseSel) : null),
    el("h3", {}, "Performance"), el("dl", { class: "facts" }, facts),
    p.sources ? el("p", { class: "sources" }, "Where each number comes from: ", ...Object.entries(p.sources).map(([k, v]) => el("span", {}, ` ${k.replace("_", " ")}`, SRC(v)))) : null,
    cases.length ? el("h3", {}, "Structure") : null,
    cases.length ? el("table", { class: "cases" }, el("thead", {}, el("tr", {}, ["Load case", "What it means", "Safety factor", "Stress", "Deflection"].map(h => el("th", {}, h)))),
      el("tbody", {}, cases.map(c => el("tr", {}, el("td", {}, c.name),
        el("td", { class: "src" }, c.what + (c.crush_depth_m ? `: collapses at ~${fmt(c.crush_depth_m, 0)} m, rated to ${fmt(c.rated_depth_m, 0)} m (limited by ${c.limited_by})` : "") + (c.note ? ` (${c.note})` : "")),
        el("td", { class: `n ${sfClass(c.safety_factor)}` }, fmt(c.safety_factor, 2)), el("td", { class: "n" }, `${fmt(c.vm_p99_mpa, 1)} MPa`), el("td", { class: "n" }, `${fmt(c.u_max_mm, 2)} mm`))))) : null,
    f.frequencies_hz ? el("p", { class: f.resonance ? "note bad" : "hint", style: "margin-top:12px" }, `The frame's first vibration mode is ${fmt(f.frequencies_hz[0], 0)} Hz and the rotors turn at ${fmt(f.hover_rotor_hz, 0)} to ${fmt(f.max_rotor_hz, 0)} Hz: ${f.resonance ? "resonance risk" : "clear of each other"}.`) : null,
    d.status === "done" ? el("details", { class: "logbox" }, el("summary", {}, "Characterization log"), log) : el("div", {}, el("h3", {}, `Working: ${d.step || d.status}`), log),
    el("p", { class: "hint", style: "margin-top:24px" }, el("button", { class: "link", onclick: async () => { await api(`/api/designs/${id}/rerun`, { method: "POST" }); loadDesigns(); } }, "Characterize again"),
      d.sample ? null : " or ", d.sample ? null : el("button", { class: "link", onclick: async () => { if (confirm(`Delete ${d.name}?`)) { await api(`/api/designs/${id}`, { method: "DELETE" }); shown = null; $("#design-detail").replaceChildren(el("p", { class: "empty" }, "No robot yet. Add your own.")); loadDesigns(); } } }, "delete this robot")),
  ].filter(Boolean));          // a section that does not apply is left out (replaceChildren would print "null")
  showModel(id, viewer, caseSel?.value || "");
}

// ---------------------------------------------------------------- 3D model + stress (three.js, vendored)
let THREE, Orbit;
async function three() { if (!THREE) { THREE = await import("/static/vendor/three.module.min.js"); Orbit = (await import("/static/vendor/OrbitControls.js")).OrbitControls; } return THREE; }
const RAMP = ["#1E3B52", "#2E7FA8", "#B0277D", "#D52B1E"];
function rampColor(T, f) { const x = Math.min(Math.max(f, 0), 1) * (RAMP.length - 1), i = Math.min(Math.floor(x), RAMP.length - 2); return new T.Color(RAMP[i]).lerp(new T.Color(RAMP[i + 1]), x - i); }
async function showModel(id, box, kase) {
  const T = await three();
  const m = await api(`/api/designs/${id}/mesh?case=${encodeURIComponent(kase || "")}`);
  const g = new T.BufferGeometry();
  g.setAttribute("position", new T.Float32BufferAttribute(m.vertices, 3)); g.setIndex(m.faces); g.computeVertexNormals();
  let vmax = null;
  if (m.vm) {
    const s = [...m.vm].sort((a, b) => a - b); vmax = s[Math.floor(s.length * 0.99)] || 1;
    const c = new Float32Array(m.vm.length * 3); m.vm.forEach((v, i) => rampColor(T, v / vmax).toArray(c, i * 3));
    g.setAttribute("color", new T.Float32BufferAttribute(c, 3));
  }
  g.computeBoundingBox(); const ctr = new T.Vector3(); g.boundingBox.getCenter(ctr); g.translate(-ctr.x, -ctr.y, -ctr.z);
  const scene = new T.Scene(), cam = new T.PerspectiveCamera(35, box.clientWidth / box.clientHeight, 0.001, 200);
  const r = new T.WebGLRenderer({ antialias: true, alpha: true }); r.setSize(box.clientWidth, box.clientHeight); r.setPixelRatio(devicePixelRatio);
  box.append(r.domElement);
  const mesh = new T.Mesh(g, new T.MeshStandardMaterial({ color: vmax ? 0xffffff : 0x9fb6c3, vertexColors: !!vmax, metalness: 0.1, roughness: 0.7, side: T.DoubleSide }));
  mesh.rotation.x = -Math.PI / 2;                 // model frame: x forward, z up  ->  three.js: y up
  scene.add(mesh, new T.HemisphereLight(0xffffff, 0x445566, 2.2), new T.DirectionalLight(0xffffff, 1.2));
  g.computeBoundingSphere(); const R = g.boundingSphere.radius;
  cam.position.set(R * 1.4, R * 1.0, R * 2.0); cam.lookAt(0, 0, 0);
  const ctl = new Orbit(cam, r.domElement); ctl.enableDamping = true;
  const len = g.boundingBox.max.x - g.boundingBox.min.x;
  box.append(el("div", { class: "scale" }, vmax ? el("div", {}, "von Mises stress", el("div", { class: "ramp" }), `0 to ${fmt(vmax, 1)} MPa (99th percentile)`) : el("div", {}, "Shape only (no FEA yet)"), el("div", {}, `${fmt(len, 2)} m long. Drag to turn it.`)));
  (function loop() { if (!box.isConnected) return r.dispose(); ctl.update(); r.render(scene, cam); requestAnimationFrame(loop); })();
}

// ---------------------------------------------------------------- add a design (shape or file)
const dlg = $("#design-dialog"), form = $("#design-form");
$("#new-design").onclick = async () => {
  if (!$("#material").options.length) for (const [k, v] of Object.entries({ al6061: "Aluminium 6061-T6", ti6al4v: "Titanium Ti-6Al-4V", ss316: "Stainless 316", cfrp: "Carbon fibre", gfrp: "Glass fibre", abs: "ABS", pla: "PLA", petg: "PETG", hdpe: "HDPE", pmma: "Acrylic", pom: "Acetal (POM)" })) $("#material").append(el("option", { value: k }, v));
  if (!shapeDefs) { shapeDefs = await api("/api/shapes"); $("#shape-select").replaceChildren(...Object.entries(shapeDefs).map(([k, v]) => el("option", { value: k }, `${v.label} (${KIND[v.kind]})`))); }
  syncForm(); dlg.showModal();
};
function syncForm() {
  const src = form.source.value, shape = form.shape.value, sd = shapeDefs?.[shape];
  document.querySelectorAll(".only-shape").forEach(n => n.hidden = src !== "shape");
  document.querySelectorAll(".only-file").forEach(n => n.hidden = src !== "file");
  form.mesh.required = src === "file";
  const kind = src === "shape" ? sd?.kind : form.kind.value;
  const glider = src === "shape" ? shape === "glider" : kind === "uuv" && form.layout.value === "glider";
  document.querySelectorAll(".k-sub").forEach(n => n.hidden = kind !== "uuv");
  document.querySelectorAll(".k-glider").forEach(n => n.hidden = !glider);
  document.querySelectorAll(".k-glider-file").forEach(n => n.hidden = !glider || src !== "file");
  document.querySelectorAll(".k-prop").forEach(n => n.hidden = glider);
  form.mass.required = kind !== "uuv";
  form.mass.placeholder = kind === "uuv" ? "blank = neutrally buoyant" : "";
  form.structure.value = kind === "uav" ? "solid" : "shell";
  if (src === "shape" && sd) $("#shape-dims").replaceChildren(...Object.entries(sd.params).map(([k, p]) =>
    el("label", {}, `${p.label} (m)`, el("input", { name: `dim_${k}`, type: "number", step: "any", value: p.default, min: p.min, max: p.max }))));
}
form.addEventListener("change", e => { if (["source", "shape", "kind", "layout"].includes(e.target.name)) syncForm(); });
form.addEventListener("submit", async e => {
  if (e.submitter?.value !== "ok") return;
  e.preventDefault();
  const fd = new FormData(form), spec = {};
  for (const [k, v] of fd) if (!["mesh", "source", "shape"].includes(k) && !k.startsWith("dim_") && v !== "" && !form.querySelector(`[name="${k}"]`).closest("[hidden]")) spec[k] = v;   // hidden fields don't apply
  $("#design-submit").disabled = true; $("#design-error").textContent = "Working…"; $("#design-error").classList.remove("err");
  try {
    let d;
    if (fd.get("source") === "shape") {
      const dims = {}; for (const [k, v] of fd) if (k.startsWith("dim_")) dims[k.slice(4)] = +v;
      delete spec.kind; delete spec.units; delete spec.forward; delete spec.up;
      d = await post("/api/designs/shape", { shape: fd.get("shape"), dims, spec });
    } else {
      const body = new FormData(); body.append("mesh", fd.get("mesh")); body.append("spec", JSON.stringify(spec));
      d = await api("/api/designs", { method: "POST", body });
    }
    dlg.close(); form.reset(); $("#design-error").textContent = "";
    await loadDesigns(); showDesign(d.id);
  } catch (err) { $("#design-error").textContent = err.message; $("#design-error").classList.add("err"); }
  $("#design-submit").disabled = false;
});

// ---------------------------------------------------------------- receipts
async function loadReceipts() {
  const rows = await api("/api/receipts");
  const scored = rows.filter(r => r.kind !== "context"), pass = scored.filter(r => r.ok).length;
  $("#receipt-summary").replaceChildren(...(rows.length ? [el("b", {}, `${pass} of ${scored.length} checks pass`), `${rows.length - scored.length} more rows give context and are not scored.`]
    : ["No receipts yet: the test run on the server produces them."]));
  const body = []; let group = null;
  for (const r of rows) {
    if (r.group !== group) { group = r.group; body.push(el("tr", { class: "group-row" }, el("td", { colspan: 6 }, group))); }
    const ref = r.kind === "bracket" ? `${fmt(r.lo, 3)} … ${fmt(r.hi, 3)}` : fmt(r.reference, 4);
    const err = r.kind === "bracket" || r.kind === "context" ? "" : r.rel ? `${fmt((r.error ?? NaN) * 100, 1)}% (≤${fmt((r.tol ?? NaN) * 100, 0)}%)` : fmt(r.error, 3);
    body.push(el("tr", { class: r.kind === "context" ? "context" : r.ok ? "" : "fail" },
      el("td", {}, r.claim), el("td", { class: "n" }, `${fmt(r.value, 4)} ${r.unit || ""}`), el("td", { class: "n" }, ref), el("td", { class: "n" }, err),
      el("td", {}, r.kind === "context" ? "" : el("span", { class: r.ok ? "pass" : "failt" }, r.ok ? "Pass" : "Fail")), el("td", { class: "src" }, r.source)));
  }
  $("#receipt-table").replaceChildren(el("thead", {}, el("tr", {}, ["Claim", "Ours", "Reference", "Error", "", "Source"].map(h => el("th", {}, h)))), el("tbody", {}, body));
}

// ---------------------------------------------------------------- emulator: ArduPilot SITL, and your own code
async function loadEmulator() {
  const list = await api("/api/missions");
  const sel = $("#emu-mission");
  sel.replaceChildren(...list.filter(m => m.state === "done").map(m => el("option", { value: m.id }, runLabel(m))));
  sel.onchange = () => renderSitl(sel.value);
  if (sel.value) { renderSitl(sel.value); $("#emu-detail").replaceChildren(); } else $("#sitl").replaceChildren();      // with nothing to fly, the page's own line says to run a mission first
  $("#api-snippet").textContent = `import requests
API = "${location.origin}/api"
s = requests.post(f"{API}/live", json={
    "t0": "${$("#t0").value || "2023-03-07T17:00"}:00",
    "drones": [{"id": "glider", "design": "sample-petrel", "start": [10.0, -95.0, 5]},
               {"id": "boat",   "design": "sample-tern",   "start": [9.998, -95.0, 0]}],
    "links":  [{"a": "glider", "b": "boat", "max_m": 1000}]}).json()
sid, state = s["id"], s["state"]
for _ in range(180):                         # 30 minutes in 10 s steps
    g = state["drones"]["glider"]
    targets = {"glider": {"lat": 10.02, "lon": -95.0, "z": 100},
               "boat":   {"lat": g["lat"], "lon": g["lon"]}}     # your logic here
    state = requests.post(f"{API}/live/{sid}/step",
                          json={"seconds": 10, "targets": targets}).json()
    print(state["t"], state["links"])
requests.delete(f"{API}/live/{sid}")`;
}
function renderSitl(missionId) {
  const status = el("p", { class: "hint" }), msgs = el("div", { class: "log", hidden: true });
  const btn = el("button", { class: "go", style: "margin-top:14px", onclick: async () => {
    btn.disabled = true; status.textContent = "Booting ArduPilot…"; status.classList.remove("err");
    try {
      const { id } = await post("/api/emulations", { mission: missionId });
      for (;;) {
        const e = await api(`/api/emulations/${id}`), st = e.status || {};
        if (st.state === "failed") { status.textContent = st.error; status.classList.add("err"); break; }
        if (st.state === "done") {
          status.textContent = Object.entries(e.result.drones).map(([k, d]) => `${k} (${e.result.firmware[k]}): ${d.verdict}${d.reasons.length ? ", " + d.reasons[0].reason : ""}`).join("; ");
          const all = Object.entries(e.result.drones).flatMap(([k, d]) => (d.autopilot_messages || []).map(m => `${k} t=${m.t}s  ${m.text}`));
          msgs.textContent = all.join("\n"); msgs.hidden = !all.length;
          $("#emu-detail").replaceChildren(el("p", {}, "The run flown by the firmware is open on the Mission page: ", el("a", { href: "#plan" }, "see it there"), "."));
          location.hash = "plan"; route(); chart.invalidateSize(); showResult({ id, kind: "emulation", mission: e.mission, result: e.result });
          break;
        }
        status.textContent = `${st.step || st.state}, ${Math.round((st.progress || 0) * 100)}%`;
        await new Promise(r => setTimeout(r, 2000));
      }
    } catch (err) { status.textContent = err.message; status.classList.add("err"); }
    btn.disabled = false;
  } }, "Fly it with ArduPilot");
  $("#sitl").replaceChildren(btn, status, msgs);
}

// ---------------------------------------------------------------- boot
(async () => {
  route();
  try { await loadCoverage(); refreshField(); } catch (e) { $("#coverage").textContent = "Can't reach the server."; }
  await fillRobots();
  legend([]);
  const q = new URLSearchParams(location.search);       // ?mission=<id> or ?emulation=<id> opens a finished run
  fillRuns(q.get("mission"));
  for (const kind of ["mission", "emulation"]) if (q.get(kind)) await openRun(kind, q.get(kind));
})();
