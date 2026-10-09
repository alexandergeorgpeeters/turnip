"use strict";

(async function main() {
  const $ = (selector, root = document) => root.querySelector(selector);
  const esc = (value) => String(value).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (x, digits = 0) => Number(x).toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const duration = (hours) => (hours < 48 ? `${fmt(hours)} h` : `${fmt(hours / 24, 1)} days`);
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

  const MODES = ["road", "rail", "sea", "air", "waterway", "ferry"];
  const MODE_DASH = { road: null, rail: "2 6", sea: "9 6", air: "12 4 2 4", waterway: "6 3 1 3", ferry: "10 3 2 3 2 3" };
  const ROLE_COLOR = { cultivation: "--r-cultivation", processing: "--r-processing", consumption: "--r-consumption" };
  const ROLE_WORD = { cultivation: "grown", processing: "processed", consumption: "consumed" };
  const DEBOUNCE_MS = 300;

  // ---------- data ----------
  let meta, outlines;
  try {
    [meta, outlines] = await Promise.all([
      fetch("/api/meta").then((r) => { if (!r.ok) throw new Error(`API ${r.status}`); return r.json(); }),
      fetch("data/countries.json").then((r) => r.json()),
    ]);
  } catch (error) {
    $("#panel").innerHTML = `<p class="fail">Could not reach the model server (${esc(error.message)}). Start it with <code>python -m webapp</code>.</p>`;
    return;
  }
  const countryByCode = Object.fromEntries(meta.countries.map((c) => [c.iso2, c]));
  const classById = Object.fromEntries(meta.classes.map((c) => [c.id, c]));

  const flatten = (obj, prefix = "", out = {}) => {
    for (const [key, value] of Object.entries(obj)) {
      if (value && typeof value === "object") flatten(value, `${prefix}${key}.`, out);
      else out[`${prefix}${key}`] = value;
    }
    return out;
  };
  const nest = (flat) => {
    const out = {};
    for (const [key, value] of Object.entries(flat)) {
      const parts = key.split(".");
      let node = out;
      for (const part of parts.slice(0, -1)) node = node[part] = node[part] || {};
      node[parts[parts.length - 1]] = value;
    }
    return out;
  };
  const defaultsFlat = flatten(meta.defaults);

  // ---------- state, kept in the URL hash so a scenario is a link ----------
  const S = {
    stops: [{ iso2: "BR" }, { iso2: "IT" }, { iso2: "CA" }],
    classes: ["slow_ambient", "medium_ambient"],
    overrides: {},  // flat "speed_kmh.road": value, only where it differs from the default
    points: "roles",
    active: 0,
  };

  function readHash() {
    const q = new URLSearchParams(location.hash.slice(1));
    const codes = (q.get("s") || "").split(",").filter(Boolean);
    if (codes.length >= 2 && codes.length <= meta.max_stops && codes.every((c) => countryByCode[c] || c === "_")) {
      S.stops = codes.map((c) => ({ iso2: c === "_" ? null : c }));
      const classes = (q.get("c") || "").split(",");
      S.classes = S.stops.slice(1).map((_, i) => (classById[classes[i]] ? classes[i] : "medium_ambient"));
    }
    if (q.get("pt") === "centroid") S.points = "centroid";
    try {
      const p = q.get("p") ? JSON.parse(q.get("p")) : {};
      S.overrides = Object.fromEntries(Object.entries(p).filter(([k, v]) => k in defaultsFlat && typeof v === "number" && v !== defaultsFlat[k]));
    } catch { S.overrides = {}; }
  }
  function writeHash() {
    const q = new URLSearchParams();
    q.set("s", S.stops.map((s) => s.iso2 || "_").join(","));
    q.set("c", S.classes.join(","));
    if (S.points !== "roles") q.set("pt", S.points);
    if (Object.keys(S.overrides).length) q.set("p", JSON.stringify(S.overrides));
    history.replaceState(null, "", `#${q.toString()}`);
  }
  readHash();

  // ---------- route bar ----------
  const roleOf = (index) => (S.points !== "roles" ? null : index === 0 ? "cultivation" : index === S.stops.length - 1 ? "consumption" : "processing");
  const roleColor = (index) => css(roleOf(index) ? ROLE_COLOR[roleOf(index)] : "--accent");

  const datalist = document.createElement("datalist");
  datalist.id = "country-names";
  datalist.innerHTML = meta.countries.map((c) => `<option value="${esc(c.name)}"></option>`).join("");
  document.body.appendChild(datalist);

  function renderRouteBar() {
    const chain = $("#route-chain");
    chain.innerHTML = "";
    S.stops.forEach((stop, i) => {
      if (i > 0) {
        const wrap = document.createElement("span");
        wrap.className = "leg-class";
        wrap.innerHTML = `<label class="arrow" for="class-${i}">→ goods:</label><select id="class-${i}" title="Product class of this leg">${meta.classes
          .map((c) => `<option value="${c.id}" title="${esc(c.help)}"${c.id === S.classes[i - 1] ? " selected" : ""}>${esc(c.label)}</option>`).join("")}</select><span class="arrow">→</span>`;
        $("select", wrap).addEventListener("change", (e) => { S.classes[i - 1] = e.target.value; changed(); });
        chain.appendChild(wrap);
      }
      const box = document.createElement("span");
      box.className = `stop${S.active === i ? " active" : ""}`;
      const role = roleOf(i);
      box.innerHTML = `<span class="dot" style="background:${roleColor(i)}" title="${role ? `where it is ${ROLE_WORD[role]}` : "country centre"}">${String.fromCharCode(65 + i)}</span>` +
        `<input list="country-names" aria-label="Country ${i + 1}" placeholder="Choose a country" value="${esc(stop.iso2 ? countryByCode[stop.iso2].name : "")}">` +
        (S.stops.length > 2 ? `<button type="button" class="remove" aria-label="Remove this stop" title="Remove this stop">×</button>` : "");
      const input = $("input", box);
      input.addEventListener("focus", () => { S.active = i; markActive(); });
      input.addEventListener("change", () => {
        const text = input.value.trim().toLowerCase();
        const hit = meta.countries.find((c) => c.name.toLowerCase() === text || c.iso2.toLowerCase() === text);
        if (hit) { stop.iso2 = hit.iso2; changed(); } else { input.value = stop.iso2 ? countryByCode[stop.iso2].name : ""; }
      });
      const remove = $(".remove", box);
      if (remove) remove.addEventListener("click", () => {
        S.stops.splice(i, 1);
        S.classes.splice(Math.max(i - 1, 0), 1);
        S.active = Math.min(S.active, S.stops.length - 1);
        renderRouteBar();
        changed();
      });
      chain.appendChild(box);
    });
    $("#add-stop").disabled = S.stops.length >= meta.max_stops;
    $("#points-mode").value = S.points;
  }
  function markActive() {
    document.querySelectorAll(".stop").forEach((el, i) => el.classList.toggle("active", i === S.active));
  }
  $("#add-stop").addEventListener("click", () => {
    S.stops.push({ iso2: null });
    S.classes.push(S.classes[S.classes.length - 1] || "medium_ambient");
    S.active = S.stops.length - 1;
    renderRouteBar();
    $("#route-chain .stop:last-child input").focus();
  });
  $("#points-mode").addEventListener("change", (e) => { S.points = e.target.value; renderRouteBar(); changed(); });

  // ---------- map ----------
  const map = L.map("map", { worldCopyJump: true, minZoom: 1, zoomSnap: 0.25, preferCanvas: true, attributionControl: false }).setView([25, 10], 2);
  const shiftCoords = (coords, dx) => (typeof coords[0] === "number" ? [coords[0] + dx, coords[1]] : coords.map((c) => shiftCoords(c, dx)));
  const countryLayers = [-360, 0, 360].map((dx) => {
    const data = { type: "FeatureCollection", features: outlines.features.map((f) => ({ ...f, geometry: { ...f.geometry, coordinates: shiftCoords(f.geometry.coordinates, dx) } })) };
    return L.geoJSON(data, {
      style: () => landStyle(null),
      onEachFeature: (feature, layer) => {
        layer.bindTooltip(feature.properties.name, { sticky: true });
        layer.on("click", () => pickFromMap(feature.properties.iso2));
      },
    }).addTo(map);
  });
  function landStyle(color) {
    return color
      ? { fillColor: color, fillOpacity: 0.55, color: css("--land-line"), weight: 0.8 }
      : { fillColor: css("--land"), fillOpacity: 1, color: css("--land-line"), weight: 0.5 };
  }
  function styleCountries() {
    const colors = {};
    S.stops.forEach((s, i) => { if (s.iso2 && !colors[s.iso2]) colors[s.iso2] = roleColor(i); });
    countryLayers.forEach((group) => group.eachLayer((layer) => layer.setStyle(landStyle(colors[layer.feature.properties.iso2] || null))));
  }
  function pickFromMap(iso2) {
    S.stops[S.active].iso2 = iso2;
    const next = S.stops.findIndex((s) => !s.iso2);
    S.active = next >= 0 ? next : S.active;
    renderRouteBar();
    changed();
  }
  const ghostLayer = L.layerGroup().addTo(map);
  const routeLayer = L.layerGroup().addTo(map);

  function legendHtml() {
    const line = (mode) => `<svg viewBox="0 0 32 8"><line x1="0" y1="4" x2="32" y2="4" stroke="${css(`--m-${mode}`)}" stroke-width="4" ${MODE_DASH[mode] ? `stroke-dasharray="${MODE_DASH[mode]}"` : ""}/></svg>`;
    return MODES.map((m) => `<div class="row">${line(m)} ${esc(meta.modes[m])}</div>`).join("") +
      `<div class="row"><svg viewBox="0 0 32 8"><circle cx="16" cy="4" r="3.2" fill="#fff" stroke="${css("--m-hub")}" stroke-width="1.6"/></svg> Hub (mode change)</div>` +
      `<div class="row"><svg viewBox="0 0 32 8"><line x1="0" y1="4" x2="32" y2="4" stroke="#8a8f94" stroke-width="6" opacity=".5"/></svg> Route with default parameters</div>`;
  }

  // ---------- computing ----------
  let requestId = 0;
  let debounce;
  let lastFitKey = "";
  let latest = null;
  const nestedOverrides = () => nest(S.overrides);

  function changed() {
    writeHash();
    styleCountries();
    updateBadge();
    clearTimeout(debounce);
    debounce = setTimeout(compute, DEBOUNCE_MS);
  }
  function showError(message) {
    const el = $("#error");
    el.hidden = !message;
    el.textContent = message || "";
  }
  async function post(url, body) {
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try { const j = await response.json(); detail = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch { /* keep status */ }
      throw new Error(detail);
    }
    return response.json();
  }
  async function compute() {
    const id = ++requestId;
    const ready = S.stops.every((s) => s.iso2);
    const params = nestedOverrides();
    if (!ready) {
      $("#panel").innerHTML = `<p class="muted">Choose a country for every stop to see the route.</p>`;
      ghostLayer.clearLayers(); routeLayer.clearLayers();
      showError("");
      return;
    }
    $("#panel").classList.add("busy");
    try {
      const [route, table] = await Promise.all([
        post("/api/route", { stops: S.stops.map((s) => ({ iso2: s.iso2 })), classes: S.classes, params, compare_default: true, points: S.points }),
        post("/api/cost-table", { params }),
      ]);
      if (id !== requestId) return;
      showError("");
      latest = { route, table };
      renderMap(route);
      renderPanel(route);
      renderDerived(table);
      renderMethod(table);
    } catch (error) {
      if (id !== requestId) return;
      showError(error.message);
    } finally {
      if (id === requestId) $("#panel").classList.remove("busy");
    }
  }

  // ---------- map drawing ----------
  function shiftLeg(result, dx) {
    if (!result || !result.ok || !dx) return result;
    const move = ([lat, lon]) => [lat, lon + dx];
    return {
      ...result,
      segments: result.segments.map((s) => ({ ...s, coords: s.coords.map(move) })),
      approach_start: result.approach_start.map(move),
      approach_end: result.approach_end.map(move),
      stops: result.stops.map((s) => ({ ...s, lon: s.lon + dx })),
    };
  }
  function renderMap(route) {
    ghostLayer.clearLayers();
    routeLayer.clearLayers();
    const bounds = [];
    let previousEnd = null;
    route.legs.forEach((leg, legIndex) => {
      let result = leg.result;
      if (!result.ok) {
        [leg.from, leg.to].forEach((p) => bounds.push([p.lat, p.lon]));
        return;
      }
      const start = result.approach_start[0];
      const dx = previousEnd === null ? 0 : 360 * Math.round((previousEnd - start[1]) / 360);
      result = shiftLeg(result, dx);
      const ghost = shiftLeg(leg.default, dx);
      previousEnd = result.approach_end[1][1];

      if (ghost && ghost.ok) {
        ghost.segments.forEach((s) => L.polyline(s.coords, { color: "#8a8f94", weight: 7, opacity: 0.45, interactive: false }).addTo(ghostLayer));
      }
      [result.approach_start, result.approach_end].forEach((pair) => L.polyline(pair, { color: css("--muted"), weight: 2, dashArray: "3 5", interactive: false }).addTo(routeLayer));
      result.segments.forEach((s) => {
        L.polyline(s.coords, { color: css(`--m-${s.mode}`), weight: 4, opacity: 0.95, dashArray: MODE_DASH[s.mode] || null })
          .bindTooltip(`${meta.modes[s.mode]}: ${fmt(s.km)} km`, { sticky: true }).addTo(routeLayer);
        s.coords.forEach((c) => bounds.push(c));
      });
      result.stops.forEach((s) => {
        L.circleMarker([s.lat, s.lon], { radius: 5, weight: 2, color: css("--m-hub"), fillColor: "#fff", fillOpacity: 1 })
          .bindTooltip(`${esc(s.name || meta.hub_types[s.hub_type] || "Hub")}<br>${meta.modes[s.from_mode] || "start"} → ${meta.modes[s.to_mode] || "end"}, waits ${fmt(s.hours)} h`, { sticky: true }).addTo(routeLayer);
      });
      const at = (p, dxs) => [p.lat, p.lon + dxs];
      pin(at(leg.from, dx), legIndex, leg.from);
      if (legIndex === route.legs.length - 1) pin([leg.to.lat, leg.to.lon + dx], legIndex + 1, leg.to);
      bounds.push(at(leg.from, dx), [leg.to.lat, leg.to.lon + dx]);
    });
    const key = `${S.stops.map((s) => s.iso2)}|${S.classes}|${S.points}`;
    if (key !== lastFitKey && bounds.length) {
      lastFitKey = key;
      map.fitBounds(L.latLngBounds(bounds), { padding: [36, 36], maxZoom: 6 });
    }
  }
  function pin(latlng, index, point) {
    const icon = L.divIcon({ className: "mark", iconSize: [26, 26], iconAnchor: [13, 13], html: `<div class="pin" style="background:${roleColor(index)}">${String.fromCharCode(65 + index)}</div>` });
    L.marker(latlng, { icon }).bindTooltip(`${esc(point.name)}${point.role ? ` (${ROLE_WORD[point.role]})` : ""}`).addTo(routeLayer);
  }

  // ---------- result panel ----------
  const seqPills = (sequence) => (sequence || "").split(",").filter(Boolean).map((m) => `<span class="pill ${m}">${esc(meta.modes[m] || m)}</span>`).join("");
  const money = (x) => fmt(x);

  function stackBar(b) {
    const parts = MODES.map((m) => [m, b.by_mode[m].money + b.by_mode[m].time, meta.modes[m]]).filter((p) => p[1] > 0);
    if (b.transfer.cost > 0) parts.push(["hub", b.transfer.cost, "Waiting at hubs"]);
    return `<div class="stack" role="img" aria-label="Cost by mode">${parts.map(([cls, v, label]) => `<span class="${cls}" style="width:${(100 * v / b.total).toFixed(2)}%" title="${esc(label)}: ${money(v)} EUR/t"></span>`).join("")}</div>`;
  }
  function legCard(leg, index) {
    const r = leg.result;
    const head = `<h4>${esc(leg.from.name)} → ${esc(leg.to.name)} <span class="cls">${esc(classById[leg.class].label)}</span></h4>`;
    if (!r.ok) {
      return `<div class="legcard">${head}<p class="fail">No route: ${r.reason === "no_path" ? "these two points are not connected on the network (islands and remote areas may have no road link)." : esc(r.reason)}</p></div>`;
    }
    const b = r.breakdown;
    const rows = MODES.filter((m) => b.by_mode[m].km > 0).map((m) => {
      const row = b.by_mode[m];
      return `<tr><td><span class="sw" style="background:${css(`--m-${m}`)}"></span>${esc(meta.modes[m])}</td><td>${fmt(row.km)}</td><td>${fmt(row.hours)}</td><td>${money(row.money)}</td><td>${money(row.time)}</td><td>${money(row.money + row.time)}</td></tr>`;
    }).join("");
    const waits = b.transfer.cost > 0 || b.transfer.hours > 0
      ? `<tr><td><span class="sw" style="background:var(--m-hub)"></span>Waiting at hubs</td><td></td><td>${fmt(b.transfer.hours)}</td><td></td><td>${money(b.transfer.cost)}</td><td>${money(b.transfer.cost)}</td></tr>` : "";
    const stops = r.stops.length
      ? `<ul class="stops">${r.stops.map((s) => `<li><span class="pill ${s.from_mode || "hub"}">${esc(meta.modes[s.from_mode] || "start")}</span>→<span class="pill ${s.to_mode || "hub"}">${esc(meta.modes[s.to_mode] || "end")}</span> <span>${esc(s.name || meta.hub_types[s.hub_type] || "hub")}</span><span class="hours">waits ${fmt(s.hours)} h</span></li>`).join("")}</ul>`
      : `<p class="muted" style="margin:6px 0 0;font-size:.83rem">One mode all the way: no hub stops.</p>`;
    const d = leg.default;
    const flipped = d && d.ok && d.mode_sequence !== r.mode_sequence
      ? `<div class="route-changed">With default parameters this leg goes ${seqPills(d.mode_sequence)}</div>` : "";
    return `<div class="legcard">${head}<div class="seq">${seqPills(r.mode_sequence)}</div>${stackBar(b)}
      <div class="split"><span><span class="sw" style="background:var(--money)"></span>freight <b>${money(b.money)}</b></span><span><span class="sw" style="background:var(--time)"></span>time <b>${money(b.time)}</b></span><span><b>${fmt(r.total_km)}</b> km · <b>${duration(r.hours)}</b></span></div>
      <table><thead><tr><th>Mode</th><th>km</th><th>hours</th><th>freight</th><th>time</th><th>EUR/t</th></tr></thead><tbody>${rows}${waits}</tbody>
      <tfoot><tr><td>Leg total</td><td>${fmt(r.total_km)}</td><td>${fmt(r.hours)}</td><td>${money(b.money)}</td><td>${money(b.time)}</td><td>${money(r.total_cost_eur_per_tonne)}</td></tr></tfoot></table>${stops}${flipped}</div>`;
  }
  function renderPanel(route) {
    const t = route.total;
    let head;
    if (t) {
      const d = route.default_total;
      const delta = d ? (() => { const diff = t.cost - d.cost; const pct = d.cost ? (100 * diff) / d.cost : 0; return `<span class="delta" title="Compared with the default parameters">${diff >= 0 ? "+" : "−"}${money(Math.abs(diff))} EUR/t (${diff >= 0 ? "+" : "−"}${fmt(Math.abs(pct), 1)}%) vs defaults</span>`; })() : "";
      head = `<div class="total"><span><span class="big">${money(t.cost)}</span> <span class="unit">EUR per tonne</span></span><span>${fmt(t.km)} km</span><span>${duration(t.hours)} in transit</span>${delta}</div>
        <div class="split"><span><span class="sw" style="background:var(--money)"></span>freight <b>${money(t.money)}</b></span><span><span class="sw" style="background:var(--time)"></span>time <b>${money(t.time)}</b></span></div>`;
    } else {
      head = `<div class="total"><span class="fail">At least one leg has no route.</span></div>`;
    }
    $("#panel").innerHTML = head + route.legs.map(legCard).join("");
  }

  // ---------- danger zone ----------
  function effective(key) { return key in S.overrides ? S.overrides[key] : defaultsFlat[key]; }
  // The plausible range of the parameter registry (low/high; null where it has none yet).
  function plausible(p) { return p.low == null || p.high == null ? "" : ` · plausible ${p.low}-${p.high}`; }
  function outsidePlausible(field) {
    const value = effective(field.dataset.key);
    const low = parseFloat(field.dataset.low), high = parseFloat(field.dataset.high);
    return (!Number.isNaN(low) && value < low) || (!Number.isNaN(high) && value > high);
  }
  function renderGroups() {
    $("#groups").innerHTML = meta.param_groups.map((g) => `<div class="group"><h3>${esc(g.title)}</h3><p>${esc(g.help)}</p>${g.params.map((p) => `
      <div class="field" data-key="${p.key}" data-low="${p.low ?? ""}" data-high="${p.high ?? ""}"><label for="f-${p.key}">${esc(p.label)}</label>
        <span class="ctl"><button type="button" class="reset" title="Back to the default (${esc(defaultsFlat[p.key])})">reset</button>
        <input id="f-${p.key}" type="number" inputmode="decimal" min="${p.min}" max="${p.max}" step="${p.step}" value="${effective(p.key)}"></span>
        <span class="unit">${esc(p.unit)} · default ${esc(defaultsFlat[p.key])}${esc(plausible(p))}</span></div>`).join("")}</div>`).join("");
    document.querySelectorAll(".field").forEach((field) => {
      const key = field.dataset.key;
      const input = $("input", field);
      const sync = () => {
        field.classList.toggle("changed", key in S.overrides);
        field.classList.toggle("outside", outsidePlausible(field));
      };
      sync();
      input.addEventListener("input", () => {
        const value = parseFloat(input.value);
        if (Number.isNaN(value)) return;
        if (value === defaultsFlat[key]) delete S.overrides[key]; else S.overrides[key] = value;
        sync();
        changed();
      });
      $(".reset", field).addEventListener("click", () => { delete S.overrides[key]; input.value = defaultsFlat[key]; sync(); changed(); });
    });
  }
  function syncFields() {
    document.querySelectorAll(".field").forEach((field) => {
      const key = field.dataset.key;
      $("input", field).value = effective(key);
      field.classList.toggle("changed", key in S.overrides);
      field.classList.toggle("outside", outsidePlausible(field));
    });
  }
  function updateBadge() {
    const n = Object.keys(S.overrides).length;
    const badge = $("#model-badge");
    badge.hidden = n === 0;
    badge.textContent = `${n} parameter${n === 1 ? "" : "s"} changed from the defaults`;
  }
  $("#reset-all").addEventListener("click", () => { S.overrides = {}; syncFields(); changed(); });
  $("#copy-link").addEventListener("click", async () => {
    writeHash();
    const note = $("#copy-note");
    try { await navigator.clipboard.writeText(location.href); note.textContent = "Link copied."; } catch { note.textContent = "Copy the address from the browser bar."; }
    setTimeout(() => { note.textContent = ""; }, 3000);
  });
  $("#export").addEventListener("click", () => {
    const scenario = { format: "transport-scenario", version: 1, stops: S.stops.map((s) => s.iso2), classes: S.classes, points: S.points, params: nestedOverrides() };
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([JSON.stringify(scenario, null, 2)], { type: "application/json" }));
    link.download = "transport-scenario.json";
    link.click();
    URL.revokeObjectURL(link.href);
  });
  $("#import").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    try {
      const scenario = JSON.parse(await file.text());
      if (scenario.format !== "transport-scenario") throw new Error("not a scenario file");
      const flat = flatten(scenario.params || {});
      const unknown = Object.keys(flat).filter((k) => !(k in defaultsFlat));
      if (unknown.length) throw new Error(`unknown parameters: ${unknown.join(", ")}`);
      S.overrides = Object.fromEntries(Object.entries(flat).filter(([k, v]) => typeof v === "number" && v !== defaultsFlat[k]));
      if (Array.isArray(scenario.stops) && scenario.stops.length >= 2 && scenario.stops.length <= meta.max_stops && scenario.stops.every((c) => c === null || countryByCode[c])) {
        S.stops = scenario.stops.map((c) => ({ iso2: c }));
        S.classes = S.stops.slice(1).map((_, i) => (classById[(scenario.classes || [])[i]] ? scenario.classes[i] : "medium_ambient"));
      }
      S.points = scenario.points === "centroid" ? "centroid" : "roles";
      S.active = 0;
      renderRouteBar(); syncFields(); changed();
    } catch (error) {
      showError(`Could not load that scenario: ${error.message}`);
    }
    event.target.value = "";
  });

  function renderDerived(table) {
    const used = new Set(S.classes);
    const ids = meta.classes.map((c) => c.id);
    const head = `<tr><th></th>${meta.classes.map((c) => `<th${used.has(c.id) ? ' style="color:var(--text);font-weight:800"' : ""}>${esc(c.label)}</th>`).join("")}</tr>`;
    const modeRows = MODES.map((m) => `<tr><td><span class="sw" style="background:${css(`--m-${m}`)}"></span>${esc(meta.modes[m])}</td>${ids.map((id) => {
      const c = table.classes[id].modes[m];
      return `<td title="freight ${money(c.money)} + time ${money(c.time)}">${money(c.total)}</td>`;
    }).join("")}</tr>`).join("");
    const hubRows = Object.keys(meta.hub_types).map((h) => `<tr><td>One stop at: ${esc(meta.hub_types[h].toLowerCase())}</td>${ids.map((id) => `<td>${money(table.classes[id].hub_stop[h])}</td>`).join("")}</tr>`).join("");
    const extra = `<tr><td>Per flight (fixed)</td>${ids.map((id) => `<td>${money(table.classes[id].air_fixed)}</td>`).join("")}</tr>
      <tr><td>Road: extra per 1,000 km after full-speed part</td>${ids.map((id) => `<td>${money(table.classes[id].road_long_extra)}</td>`).join("")}</tr>`;
    $("#derived").innerHTML = `<h3>What the parameters add up to</h3><p>EUR per tonne for 1,000 km by each mode (hover a number for the freight / time split), and for each mode change. This is what the router compares; columns in bold are the classes on the map.</p>
      <table><thead>${head}</thead><tbody>${modeRows}${hubRows}${extra}</tbody></table>`;
  }

  // ---------- method text (numbers follow the current parameters) ----------
  function renderMethod(table) {
    const id = S.classes[0];
    const cls = classById[id];
    const t = table.classes[id];
    const line = (m) => `${meta.modes[m].toLowerCase()} <b>${money(t.modes[m].total)}</b> (freight ${money(t.modes[m].money)} + time ${money(t.modes[m].time)})`;
    $("#method-text").innerHTML = `
      <p>The model looks for the cheapest journey over one connected network of roads, railways, sea lanes, inland waterways and
      airline hubs. "Cheapest" is a <b>generalized cost in EUR per tonne</b>: what it costs to move the goods, plus what the time
      in transit is worth. Each country is represented by one point per role (where the crop grows, where it is processed, where
      it is eaten) or by its centre.</p>
      <ol>
        <li><b>Freight</b>: km × the mode's rate per tonne-km. Refrigerated goods pay a surcharge on it, and every flight pays a fixed cost on top.</li>
        <li><b>Time</b>: hours in transit × the value of time of the class. Hours are km ÷ the mode's speed, so a slow mode is expensive for urgent goods.</li>
        <li><b>Waiting at hubs</b>: every change of mode costs its layover hours × the value of time. Seaports wait longest, so short sea legs rarely pay.</li>
        <li><b>Road rest</b>: one continuous road run is driven at full speed for a set number of hours and more slowly after that, which makes very long truck runs worse than they look.</li>
      </ol>
      <p>For example, for <b>${esc(cls.label)}</b> goods, moving one tonne 1,000 km costs (EUR): ${MODES.map(line).join("; ")}. Each mode change adds
      <b>${money(t.hub_stop.sea_port)}</b> at a seaport, <b>${money(t.hub_stop.hub)}</b> at an airport or inland port or <b>${money(t.hub_stop.ferry_terminal)}</b> at each end of a ferry crossing. Road is cheap per hour and flexible;
      sea and rail are cheap per km but slow and need hubs; air is fast but pays per km and per flight. That is why the route changes with the class:
      raise the value of time and goods move to faster modes, lower the layover and ports become worth using.</p>
      <p>Read the results as <b>relative</b>, not as quotes: the network is coarse, countries are single points, rates are blended world
      averages, and the parameters above are judgment calls. See <code>docs/explanation/generalized-cost.md</code> and
      <code>docs/explanation/limitations.md</code> in the repository for the sources and the known limits.</p>`;
  }

  // ---------- go ----------
  $("#legend").innerHTML = legendHtml();
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { $("#legend").innerHTML = legendHtml(); styleCountries(); if (latest) renderMap(latest.route); });
  renderRouteBar();
  renderGroups();
  updateBadge();
  styleCountries();
  compute();
})();
