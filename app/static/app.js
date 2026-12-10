"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, text) => {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  return n;
};
const clear = (id, nodes) => $(id).replaceChildren(...nodes);
const split = (value) =>
  value
    .toUpperCase()
    .split(/[,\s]+/)
    .filter(Boolean);
let config,
  tab = "dashboard",
  audio = null,
  previous = null,
  offset = 0,
  auditTotal = 0,
  busy = false;
// A message at the top of the page. It fades out by itself after a few
// seconds (longer for problems), unless it describes an ongoing state
// ({ stay: true }, e.g. "disconnected"), which stays until replaced.
let noticeTimer = 0;
function notice(message, { stay = false } = {}) {
  const n = $("notice");
  clearTimeout(noticeTimer);
  n.classList.remove("fading");
  n.textContent = message;
  n.hidden = !message;
  if (!message || stay) return;
  const quiet = /saved|applied|requested/i.test(message);
  noticeTimer = setTimeout(() => {
    n.classList.add("fading");
    noticeTimer = setTimeout(() => {
      n.hidden = true;
      n.classList.remove("fading");
    }, 600);
  }, quiet ? 4000 : 10000);
}
async function api(path, method = "GET", body) {
  const response = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-DX-Hunter": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 409) {
    location.href = "/setup";
    throw Error("Setup required");
  }
  if (!response.ok) {
    let detail;
    try {
      detail = (await response.json()).detail;
    } catch {}
    throw Error(detail || "Station request failed (" + response.status + ")");
  }
  return response.json();
}
function on(id, event, fn) {
  $(id).addEventListener(event, async (e) => {
    e.preventDefault();
    try {
      await fn(e);
    } catch (err) {
      notice(err.message);
    }
  });
}
function options(select, values) {
  select.replaceChildren(...values.map((v) => new Option(v, v)));
}
function chips(root, name, values, labels = {}, help = "", legend = "") {
  const field = el("fieldset"),
    group = el("div");
  group.className = "choices";
  field.append(el("legend", legend || name[0].toUpperCase() + name.slice(1)), group);
  if (help) {
    const p = el("p", help);
    p.className = "help";
    field.append(p);
  }
  values.forEach((v) => {
    const label = el("label"),
      input = el("input");
    input.type = "checkbox";
    input.name = name;
    input.value = v;
    label.append(input, document.createTextNode(labels[v] || v));
    group.append(label);
  });
  $(root).append(field);
}
// Modes, grouped (CW, Phone, WSJT-X modes...). A group's name toggles all
// of its modes; each mode can also be ticked on its own.
function modeChips(root, groups, selected) {
  const field = el("fieldset");
  field.className = "modegroups";
  field.append(el("legend", "Modes"));
  for (const [group, list] of Object.entries(groups)) {
    const row = el("div"),
      head = el("button", group),
      box = el("div");
    row.className = "modegroup";
    head.type = "button";
    head.className = "grouphead";
    head.title =
      "Tick or untick every " + group + " mode. Spots come from " +
      (config.mode_from?.[group] || "any source") + ".";
    box.className = "choices";
    for (const v of list) {
      const label = el("label"),
        input = el("input");
      input.type = "checkbox";
      input.name = "modes";
      input.value = v;
      input.checked = !!selected?.includes(v);
      label.append(input, document.createTextNode(v));
      box.append(label);
    }
    head.onclick = () => {
      const boxes = [...box.querySelectorAll("input")];
      const on = !boxes.every((b) => b.checked);
      boxes.forEach((b) => (b.checked = on));
    };
    row.append(head, box);
    field.append(row);
  }
  const note = el("p", "RBN skimmers decode CW, RTTY, FT8 and FT4 only. Phone and image spots come from people on a DX cluster, so they need the DX cluster turned on.");
  note.className = "hint";
  field.append(note);
  $(root).append(field);
}
function mark(form, name, values) {
  form
    .querySelectorAll('input[name="' + name + '"]')
    .forEach((i) => (i.checked = values.includes(i.value)));
}
function checked(form, name) {
  return Array.from(
    form.querySelectorAll('input[name="' + name + '"]:checked'),
    (i) => i.value,
  );
}
function setFilters(v) {
  const f = $("filterform");
  for (const k of ["bands", "modes", "sources", "regions", "continents"])
    mark(f, k, v[k]);
  for (const k of ["profile", "age", "snr", "radius"])
    f.elements[k].value = v[k] ?? "";
  for (const k of ["countries", "zones", "allow", "block"])
    f.elements[k].value = v[k].join(", ");
  f.elements.lotw.checked = v.lotw;
  f.elements.cluster_any.checked = v.cluster_any ?? true;
  paintProfileHelp();
}
function filters() {
  const f = $("filterform"),
    v = {
      profile: f.elements.profile.value,
      lotw: f.elements.lotw.checked,
      cluster_any: f.elements.cluster_any.checked,
    };
  for (const k of ["bands", "modes", "sources", "regions", "continents"])
    v[k] = checked(f, k);
  for (const k of ["age", "snr", "radius"])
    v[k] = f.elements[k].value === "" ? null : Number(f.elements[k].value);
  for (const k of ["countries", "zones", "allow", "block"])
    v[k] = split(f.elements[k].value);
  return v;
}
function editRow(id, values) {
  const row = el("div");
  row.className = "editrow";
  for (const [k, v] of Object.entries(values)) {
    const label = el("label", k),
      input = k === "entity" ? el("select") : el("input");
    if (k === "entity")
      for (const [n, name] of Object.entries(config.entities).sort((a, b) =>
        a[1].localeCompare(b[1]),
      ))
        input.add(new Option(name, n));
    input.dataset.key = k;
    input.value = v;
    input.required = ["callsign", "grid", "entity"].includes(k);
    label.append(input);
    row.append(label);
  }
  const del = el("button", "Remove");
  del.type = "button";
  del.onclick = () => row.remove();
  row.append(del);
  $(id).append(row);
}
function receiver(call = "", r = {}) {
  editRow("receivers", {
    callsign: call,
    grid: r.grid || "",
    region: r.region || "",
    country: r.country || "",
    continent: r.continent || "",
    zone: r.zone || "",
  });
}
function readRows(id) {
  return Array.from($(id).children, (row) =>
    Object.fromEntries(
      Array.from(row.querySelectorAll("[data-key]"), (i) => [
        i.dataset.key,
        i.value.trim().toUpperCase(),
      ]),
    ),
  );
}
function refreshPresets() {
  options($("presets"), [
    "Choose a saved filter set",
    ...Object.keys(config.profiles),
  ]);
}
function paintDxped(d) {
  if (!d) return;
  $("dxped_url").value = d.url || "";
  $("dxped_key").value = "";
  $("dxped_key").placeholder = d.has_key ? "Stored · leave blank to keep" : "";
  $("dxpedstate").textContent = d.url ? "Status: " + (d.state || "Waiting for the first read") : "Off.";
}
function setup() {
  paintDxped(config.dxped);
  const f = $("filterform"),
    s = $("stationform");
  options(f.elements.profile, config.hunts);
  chips("chips", "bands", config.bands, {}, "Spots on bands you untick are hidden.");
  modeChips("chips", config.modes, []);
  chips(
    "chips",
    "sources",
    config.sources,
    SOURCE_LABEL,
    "Where spots come from: My WSJT-X = stations your own radio decoded; RBN = automatic skimmers (CW, RTTY, FT8, FT4); DX cluster = spots posted by people (the only source of phone spots). A source must also be turned on in Station settings → Feeds.",
    "Heard by",
  );
  const regions = { ...config.regions };
  for (const r of Object.values(config.station.receivers))
    if (r.region && !regions[r.region]) regions[r.region] = r.region;
  chips(
    "geochips",
    "regions",
    Object.keys(regions),
    regions,
    "Only spots heard in these states or provinces. None ticked = anywhere.",
  );
  chips(
    "geochips",
    "continents",
    ["NA", "SA", "EU", "AF", "AS", "OC", "AN"],
    {},
    "Only spots heard on these continents. It is not the DX station's continent. None ticked = anywhere; usually unnecessary if you picked regions above.",
  );
  chips(
    "feedchips",
    "feeds",
    config.sources,
    SOURCE_LABEL,
    "Which spot sources DX Hunter connects to at all. A source that's off here sends nothing, whatever the filters say.",
  );
  refreshPresets();
  setFilters(config.filters);
  for (const k of [
    "call",
    "cluster_login",
    "cluster_host",
    "cluster_port",
    "url",
    "wsjt_ip",
    "wsjt_group",
    "wsjt_iface",
    "grid",
  ])
    s.elements[k].value = config.station[k] ?? "";
  for (const k of ["extra", "excluded"])
    s.elements[k].value = (config.station[k] || []).join(", ");
  s.elements.key.placeholder = config.has_key
    ? "Stored · leave blank to keep"
    : "Enter read-only key";
  mark(s, "feeds", config.station.feeds);
  s.elements.locate_spotters.checked = config.station.locate_spotters ?? true;
  const plain = () => {
    const u = s.elements.url.value.trim().toLowerCase();
    $("wlwarn").hidden =
      s.elements.logbook.value !== "wavelog" ||
      !u.startsWith("http://") ||
      /^http:\/\/(localhost|127\.|\[::1\])/.test(u);
  };
  s.elements.logbook.value = config.station.logbook || "wavelog";
  s.elements.lotw_user.value = config.station.lotw_user || "";
  s.elements.lotw_password.placeholder = config.has_lotw
    ? "Stored · leave blank to keep"
    : "";
  const showLogbook = () => {
    const lb = s.elements.logbook.value;
    s.querySelectorAll("[data-lb]").forEach((n) => (n.hidden = n.dataset.lb !== lb));
    $("lbhint").textContent = LOGBOOK_HELP[lb];
    plain();
  };
  s.elements.logbook.addEventListener("change", showLogbook);
  showLogbook();
  s.elements.url.addEventListener("input", plain);
  plain();
  for (const [call, v] of Object.entries(config.station.receivers))
    receiver(call, v);
  for (const [call, v] of Object.entries(config.station.overrides))
    editRow("overrides", { callsign: call, entity: v });
}
function card(name, value) {
  const d = el("div");
  d.append(el("strong", name), el("span", value));
  return d;
}
function tr(values) {
  const row = el("tr");
  values.forEach((v) => {
    const td = el("td");
    if (v instanceof Node) td.append(v);
    else td.textContent = v ?? "—";
    row.append(td);
  });
  return row;
}
function callCell(s) {
  if (!s.dxped) return s.call;
  // On the DX bulletin's list (DX Needed): tag it, with what the list says.
  const span = el("span", s.call + " ");
  const tag = el("span", "DXPED");
  tag.className = "dxtag";
  const p = s.dxped;
  tag.title = [
    "DXpedition from " + (p.bulletin || "the ARRL DX Bulletin") + (p.dxcc ? " · " + p.dxcc : ""),
    p.start || p.end ? "Active " + (p.start || "?") + " to " + (p.end || "?") : "No dates given",
    { new: "A new one for you", need_qsl: "Worked, still need the QSL", have: "You have this one" }[p.kind] || "",
  ].filter(Boolean).join("\n");
  span.append(tag);
  return span;
}
function chancePill(c) {
  // Label only: a number here could be mistaken for a signal report.
  const pill = el("span", c ? c.label : "—");
  pill.className = "chance " + (c?.score == null ? "" : c.label);
  if (c) pill.title = c.reasons.join("\n");
  return pill;
}

// ---- quick controls: heard by, bands, sort ---------------------------------
// Each spot source is its own switch, with a light showing whether it is
// connected and receiving.
const SOURCE_LABEL = { "WSJT-X": "My WSJT-X", RBN: "RBN", Cluster: "DX cluster" };
function paintQuick() {
  const f = config.filters;
  paintReach();
  document.querySelectorAll("[data-src]").forEach((b) => {
    b.classList.toggle("on", f.sources.includes(b.dataset.src));
    b.setAttribute("aria-pressed", String(f.sources.includes(b.dataset.src)));
  });
  document.querySelectorAll("[data-modegroup]").forEach((b) => {
    const list = config.modes[b.dataset.modegroup],
      n = list.filter((m) => f.modes.includes(m)).length;
    // Green when any of its modes is shown (e.g. Phone with just SSB).
    b.classList.toggle("on", n > 0);
    const noFeed =
      config.needs_cluster.includes(b.dataset.modegroup) &&
      !config.station.feeds.includes("Cluster");
    b.classList.toggle("nofeed", noFeed);
    const shown = list.filter((m) => f.modes.includes(m));
    b.title =
      (n === list.length
        ? "All shown"
        : n
          ? "Showing " + shown.join(", ") + " (Filters tab picks which)"
          : "Hidden") +
      ". Spots come from " +
      config.mode_from[b.dataset.modegroup] +
      "." +
      (noFeed ? " Turn on a DX cluster in Station settings to get these." : "");
  });
  document.querySelectorAll("[data-band]").forEach((b) => {
    b.classList.toggle("on", f.bands.includes(b.dataset.band));
    b.setAttribute("aria-pressed", String(f.bands.includes(b.dataset.band)));
  });
}
async function applyQuick(change) {
  const next = { ...config.filters, ...change };
  await api("filters", "PUT", next);
  config.filters = next;
  setFilters(next);
  paintQuick();
  previous = null;
  await dashboard();
}
// ---- "Heard" presets and the plain summary of what's being filtered -------
// Receiver geography reset: none of the "where it was heard" filters set.
const ANYWHERE = {
  radius: null,
  regions: [],
  countries: [],
  continents: [],
  zones: [],
  allow: [],
  cluster_any: true,
};
const REACH = {
  mine: () => ({ ...ANYWHERE, sources: ["WSJT-X"] }),
  near: () => ({ ...ANYWHERE, radius: 800, sources: config.sources }),
  any: () => ({ ...ANYWHERE, sources: config.sources }),
};
function geoSet(f) {
  return (
    f.radius != null ||
    f.regions.length ||
    f.countries.length ||
    f.continents.length ||
    f.zones.length ||
    f.allow.length
  );
}
function reachOf(f) {
  const all = config.sources.every((x) => f.sources.includes(x));
  if (f.sources.length === 1 && f.sources[0] === "WSJT-X" && !geoSet(f)) return "mine";
  if (!all) return "";
  const otherGeo =
    f.regions.length || f.countries.length || f.continents.length || f.zones.length || f.allow.length;
  if (f.radius === 800 && !otherGeo) return "near";
  if (!geoSet(f)) return "any";
  return "";
}
function summarize(f) {
  const parts = [f.profile];
  const bands = config.bands.filter((b) => b !== "2m");
  parts.push(
    f.bands.length >= bands.length
      ? "all bands"
      : f.bands.length
        ? f.bands.join(" ")
        : "no bands!",
  );
  const all = Object.values(config.modes).flat();
  const off = all.filter((m) => !f.modes.includes(m));
  parts.push(
    !off.length
      ? "all modes"
      : off.length <= 4
        ? "all modes except " + off.join(", ")
        : f.modes.length
          ? f.modes.join(", ")
          : "no modes!",
  );
  const src = config.sources.filter((x) => f.sources.includes(x)).map((x) => SOURCE_LABEL[x] || x);
  parts.push(src.length === config.sources.length ? "every source" : "from " + src.join(" + "));
  const where = [];
  if (f.radius != null) where.push("within " + f.radius + " km");
  if (f.regions.length) where.push("in " + f.regions.join(", "));
  if (f.countries.length) where.push("countries " + f.countries.join(", "));
  if (f.continents.length) where.push("continents " + f.continents.join(", "));
  if (f.zones.length) where.push("CQ zone " + f.zones.join(", "));
  if (f.allow.length) where.push("only " + f.allow.length + " chosen spotters");
  parts.push(where.length ? "heard " + where.join(", ") + " (your decodes always show)" : "heard anywhere");
  if (f.snr != null) parts.push("SNR ≥ " + f.snr + " dB");
  if (f.lotw) parts.push("LoTW users only");
  parts.push("last " + Math.round(f.age / 60) + " min");
  return "Showing: " + parts.join(" · ");
}
function paintReach() {
  const f = config.filters,
    r = reachOf(f);
  document.querySelectorAll("[data-reach]").forEach((b) => b.classList.toggle("on", b.dataset.reach === r));
  $("filtersummary").querySelector("span").textContent = summarize(f);
}
on("reach", "click", (e) => {
  const r = e.target.closest("[data-reach]")?.dataset.reach;
  if (r) return applyQuick(REACH[r]());
});
on("resetfilters", "click", () =>
  applyQuick({
    ...REACH.near(),
    bands: config.bands.filter((b) => b !== "2m"),
    modes: Object.values(config.modes)
      .flat()
      .filter((m) => m !== "Unknown"),
    age: 600,
    snr: null,
    lotw: false,
  }),
);

// Connection lights on the Heard by switches: green = spots arriving in the
// last 10 minutes, amber = connected/listening but nothing yet, red =
// reconnecting or failed, grey = turned off in Station settings.
// "34 spots in the last 10 min: 5 shown, 9 already shown from another
// source, hidden: 12 Entity worked…" so nothing from a source goes missing.
function sourceCounts(b) {
  if (!b) return "";
  const mins = Math.round(config.filters.age / 60);
  const hidden = Object.entries(b.hidden)
    .map(([why, n]) => n + " " + why.toLowerCase())
    .join(", ");
  return (
    " · " + b.received + " spot" + (b.received === 1 ? "" : "s") + " in the last " + mins + " min: " +
    b.shown + " shown" +
    (b.also ? ", " + b.also + " already shown from another source" : "") +
    (hidden ? "; hidden: " + hidden : "")
  );
}
function paintSources(states, counts) {
  document.querySelectorAll("[data-src]").forEach((b) => {
    const src = b.dataset.src,
      v = states?.[src] || { state: "Disabled" },
      enabled = config.station.feeds.includes(src),
      recent = v.last && Date.now() / 1000 - v.last < 600;
    const light = !enabled || v.state === "Disabled"
      ? "off"
      : recent
        ? "live"
        : /fail|reconnect|error|refused/i.test(v.state)
          ? "bad"
          : "wait";
    b.dataset.light = light;
    b.title =
      (SOURCE_LABEL[src] || src) +
      ": " +
      (!enabled ? "turned off in Station settings → Feeds" : v.state) +
      (v.last ? " · last spot " + when(v.last) : "") +
      sourceCounts(counts?.[src]) +
      (b.classList.contains("on") ? " · switched on (click to hide)" : " · switched off (click to show)");
  });
}
function setupQuick() {
  const box = $("bandtoggles");
  for (const band of config.bands.filter((b) => b !== "2m")) {
    const b = el("button", band.replace("m", ""));
    b.type = "button";
    b.dataset.band = band;
    b.title = band;
    box.append(b);
  }
  const modebox = $("modetoggles");
  for (const group of Object.keys(config.modes)) {
    const b = el("button", group === "Other" ? "Unknown" : group.replace(" modes", ""));
    b.type = "button";
    b.dataset.modegroup = group;
    modebox.append(b);
  }
  modebox.addEventListener("click", (e) => {
    const group = e.target.dataset?.modegroup;
    if (!group) return;
    const list = config.modes[group],
      any = list.some((m) => config.filters.modes.includes(m));
    // On (any of it shown) -> hide the whole group; off -> show all of it.
    const modes = any
      ? config.filters.modes.filter((m) => !list.includes(m))
      : [...new Set([...config.filters.modes, ...list])];
    applyQuick({ modes }).catch((err) => notice(err.message));
  });
  const heard = $("heardby");
  const order = ["WSJT-X", "RBN", "Cluster"];
  const srcs = [...config.sources].sort((a, b) => order.indexOf(a) - order.indexOf(b));
  for (const src of srcs) {
    const b = el("button"),
      dot = el("i");
    b.type = "button";
    b.dataset.src = src;
    dot.className = "dot";
    b.append(dot, document.createTextNode(SOURCE_LABEL[src] || src));
    heard.append(b);
  }
  heard.addEventListener("click", (e) => {
    const src = e.target.closest("[data-src]")?.dataset.src;
    if (!src) return;
    const on = config.filters.sources.includes(src);
    if (on && config.filters.sources.length === 1)
      return notice("Keep at least one source on.");
    if (!on && !config.station.feeds.includes(src))
      notice(
        (SOURCE_LABEL[src] || src) +
          " is turned off in Station settings → Feeds, so it isn't sending any spots.",
      );
    const sources = on
      ? config.filters.sources.filter((x) => x !== src)
      : [...config.filters.sources, src];
    applyQuick({ sources }).catch((err) => notice(err.message));
  });
  box.addEventListener("click", (e) => {
    const band = e.target.dataset?.band;
    if (!band) return;
    const bands = config.filters.bands.includes(band)
      ? config.filters.bands.filter((x) => x !== band)
      : [...config.filters.bands, band];
    applyQuick({ bands }).catch((err) => notice(err.message));
  });
  try {
    $("sort").value = localStorage.getItem("dxh-sort") || "new";
  } catch {}
  $("sort").addEventListener("change", () => {
    try {
      localStorage.setItem("dxh-sort", $("sort").value);
    } catch {}
    dashboard().catch((e) => notice(e.message));
  });
  paintQuick();
}
function when(t) {
  return t ? new Date(t * 1000).toLocaleString() : "Never";
}
function beep() {
  const osc = audio.createOscillator(),
    gain = audio.createGain();
  osc.connect(gain);
  gain.connect(audio.destination);
  osc.frequency.value = 740;
  gain.gain.setValueAtTime(0.08, audio.currentTime);
  gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.2);
  osc.start();
  osc.stop(audio.currentTime + 0.2);
}
function draw(d) {
  $("call").textContent = d.call;
  $("hunt").textContent = d.profile;
  clear(
    "metrics",
    ["Confirmed", "Worked", "Unconfirmed", "ATNO"].map((k) => {
      const n = el("div");
      n.className = "metric";
      n.append(el("span", k), el("b", d.stats?.[k.toLowerCase()] ?? "—"));
      return n;
    }),
  );
  $("progress").value = Math.min(100, d.stats?.confirmed || 0);
  $("goal").textContent = (d.stats?.confirmed ?? "—") + " / 100";
  const locations = Object.entries(d.stations || {})
    .map(([id, n]) => n + " (#" + id + ")")
    .join(", ");
  const source = {
    wavelog: "Wavelog",
    lotw: "LoTW",
    adif: "ADIF file",
    none: "No logbook",
  }[d.logbook || "wavelog"];
  $("syncinfo").textContent =
    source +
    " · " +
    d.sync +
    (d.last_sync ? " · Last update " + when(d.last_sync) : "") +
    (d.qsos ? " · " + d.qsos + " QSOs" : "") +
    (locations ? " · " + locations : "") +
    (d.live ? " · " + d.live + " logged in WSJT-X since" : "");
  $("sync").hidden = d.logbook === "adif" || d.logbook === "none";
  $("result").textContent =
    d.visible +
    " opportunities" +
    (d.visible > 250 ? " · newest 250 shown" : "");
  const rows =
    $("sort").value === "chance"
      ? [...d.spots].sort(
          (a, b) => (b.chance?.score ?? -1) - (a.chance?.score ?? -1),
        )
      : d.spots;
  clear(
    "spots",
    rows.map((s) =>
      tr([
        callCell(s),
        chancePill(s.chance),
        s.entity,
        s.khz.toFixed(2),
        s.band,
        s.mode_est ? s.mode + "?" : s.mode,
        s.spotter,
        s.location,
        s.snr == null ? "—" : s.snr + " dB",
        s.distance == null ? "—" : s.distance + " km",
        s.age + "s",
        (s.sources || [s.source]).map((x) => SOURCE_LABEL[x] || x).join(" + "),
      ]),
    ),
  );
  $("empty").hidden = d.spots.length > 0;
  $("empty").textContent =
    !d.stats && d.profile !== "All spots"
      ? "Award hunting needs your log: choose a logbook in Station settings (Wavelog, LoTW or an ADIF file)."
      : "No spots match the selected filters.";
  paintSources(d.sources, d.by_source);
  clear(
    "sources",
    Object.entries(d.sources).map(([k, v]) =>
      card(
        SOURCE_LABEL[k] || k,
        v.state +
          (v.last ? " · last spot " + when(v.last) : "") +
          sourceCounts(d.by_source?.[k]) +
          (k === "Cluster" && d.spotter_lookups
            ? " · spotters located: " +
              d.spotter_lookups.located +
              (d.spotter_lookups.pending ? ", " + d.spotter_lookups.pending + " to look up" : "") +
              (/Paused|limit/.test(d.spotter_lookups.state) ? " (" + d.spotter_lookups.state + ")" : "") +
              (d.spotter_lookups.state === "Off" ? " (lookups off)" : "")
            : ""),
      ),
    ),
  );
  clear(
    "counts",
    Object.entries({ ...d.counts, ...d.dropped }).map(([k, v]) =>
      card(k, String(v)),
    ),
  );
  if (!$("counts").childElementCount)
    $("counts").append(
      card("No exclusions recorded", d.retained + " retained spots"),
    );
  $("refs").textContent = Object.entries(d.references)
    .map(([k, v]) => k + " · " + v)
    .join("  |  ");
  const current = new Set(
    d.spots.map((s) =>
      d.profile === "Band-specific DXCC needed"
        ? s.dxcc + "/" + s.band
        : s.dxcc,
    ),
  );
  if (
    audio &&
    previous &&
    d.sync === "Current" &&
    d.profile !== "All spots" &&
    [...current].some((k) => !previous.has(k))
  )
    beep();
  previous = current;
}
async function dashboard() {
  draw(await api("dashboard"));
}
async function inspect() {
  const data = await api(
    "inspect?q=" + encodeURIComponent($("query").value) + "&offset=" + offset,
  );
  auditTotal = data.total;
  clear(
    "audit",
    data.rows.map((s) =>
      tr([s.id, s.call, s.spotter, s.source, s.reasons.join(" · ") || "Shown"]),
    ),
  );
  $("prev").disabled = offset === 0;
  $("next").disabled = offset + 100 >= auditTotal;
  $("page").textContent = data.total
    ? offset + 1 + "–" + (offset + data.rows.length) + " of " + data.total
    : "No matching reports";
  $("raw").textContent =
    data.raw
      .map(
        (r) =>
          when(r.time) + "   " + r.source + "   " + r.reason + "   " + r.sample,
      )
      .join("\n") || "No rejected source messages.";
}
function show(name) {
  tab = name;
  document
    .querySelectorAll("main>section")
    .forEach((s) => (s.hidden = s.id !== name));
  document
    .querySelectorAll("[data-tab]")
    .forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  if (name === "inspect") inspect().catch((e) => notice(e.message));
}
document
  .querySelectorAll("[data-tab]")
  .forEach((b) => (b.onclick = () => show(b.dataset.tab)));
on("filterform", "submit", async () => {
  config.filters = filters();
  await api("filters", "PUT", config.filters);
  paintQuick();
  previous = null;
  show("dashboard");
  await dashboard();
  notice("Filters applied.");
});
// What each hunting profile shows, in plain words.
const PROFILE_HELP = {
  ATNO: "All Time New Ones: only countries (DXCC entities) you have never worked on any band or mode.",
  "All-time unconfirmed":
    "Countries you have never confirmed: never worked, or worked but no QSL/LoTW confirmation yet.",
  "Digital DXCC needed":
    "Digital-mode spots (FT8, RTTY, PSK…) of countries you haven't confirmed on a digital mode.",
  "Band-specific DXCC needed":
    "Countries you haven't confirmed on the band they're spotted on (for band DXCC / DXCC Challenge).",
  "All spots": "Every spot that passes the other filters, needed or not. Needs no logbook.",
};
function paintProfileHelp() {
  const f = $("filterform");
  $("profilehelp").textContent = PROFILE_HELP[f.elements.profile.value] || "";
}
$("filterform").elements.profile.addEventListener("change", paintProfileHelp);
on("presets", "change", () => {
  const p = config.profiles[$("presets").value];
  if (p) setFilters(p);
});
on("savepreset", "click", async () => {
  const name = $("presetname").value.trim();
  if (!name) throw Error("Enter a profile name.");
  const v = filters();
  await api("profiles", "POST", { name, filters: v });
  config.profiles[name] = v;
  refreshPresets();
  $("presets").value = name;
  notice("Filter set saved.");
});
on("addreceiver", "click", () => receiver());
on("addoverride", "click", () =>
  editRow("overrides", { callsign: "", entity: 291 }),
);
on("dxpedform", "submit", async () => {
  const r = await api("dxpeditions", "PUT", {
    url: $("dxped_url").value.trim(),
    key: $("dxped_key").value.trim(),
  });
  $("dxped_key").value = "";
  $("dxpedstate").textContent = "Status: " + r.state;
  notice(r.state === "Off" ? "DXpedition list turned off." : "Saved. Reading the list…");
  // Show the outcome of the first read.
  setTimeout(async () => paintDxped((await api("settings")).dxped), 4000);
});
on("stationform", "submit", async () => {
  const f = $("stationform"),
    v = {};
  for (const k of [
    "call",
    "cluster_login",
    "cluster_host",
    "url",
    "wsjt_ip",
    "wsjt_group",
    "wsjt_iface",
    "grid",
  ])
    v[k] = f.elements[k].value.trim();
  v.call = v.call.toUpperCase();
  v.cluster_login = v.cluster_login.toUpperCase();
  v.cluster_port = Number(f.elements.cluster_port.value) || 8000;
  for (const k of ["extra", "excluded"])
    v[k] = split(f.elements[k].value).map(Number);
  v.feeds = checked(f, "feeds");
  v.receivers = Object.fromEntries(
    readRows("receivers").map(({ callsign, ...r }) => [callsign, r]),
  );
  v.overrides = Object.fromEntries(
    readRows("overrides").map((r) => [r.callsign, Number(r.entity)]),
  );
  v.logbook = f.elements.logbook.value;
  v.locate_spotters = f.elements.locate_spotters.checked;
  v.lotw_user = f.elements.lotw_user.value.trim();
  await api("station", "PUT", {
    station: v,
    key: f.elements.key.value.trim(),
    lotw_password: f.elements.lotw_password.value,
  });
  f.elements.key.value = "";
  f.elements.lotw_password.value = "";
  const fresh = await api("settings");
  config.station = fresh.station;
  if (fresh.has_key) f.elements.key.placeholder = "Stored · leave blank to keep";
  if (fresh.has_lotw)
    f.elements.lotw_password.placeholder = "Stored · leave blank to keep";
  notice("Station settings saved.");
  await dashboard();
});
// ---- logbooks other than Wavelog -------------------------------------------
const LOGBOOK_HELP = {
  wavelog:
    "DX Hunter reads your Wavelog log (read-only) every hour to know what you've worked and confirmed.",
  lotw:
    "Downloads your QSOs from ARRL Logbook of the World every 6 hours. Only QSOs you've uploaded to LoTW count, and only LoTW confirmations (not paper QSLs). Your password is stored encrypted.",
  adif:
    "Export an ADIF (.adi) file from your logging program (Log4OM, N1MM, HRD, MacLoggerDX, WSJT-X's wsjtx_log.adi…) and upload it here. Upload a fresh one now and then; QSOs you log in WSJT-X are added automatically in between.",
  none: "Without a logbook only the All spots hunt works. QSOs you log in WSJT-X still count as worked.",
};
on("testlotw", "click", async () => {
  const f = $("stationform");
  $("lotwstatus").textContent = "Asking LoTW… (it can be slow)";
  try {
    const r = await api("setup/lotw", "POST", {
      user: f.elements.lotw_user.value.trim(),
      password: f.elements.lotw_password.value,
    });
    $("lotwstatus").textContent = "Login works" + (r.today ? " · " + r.today + " QSO(s) today" : "");
  } catch (e) {
    $("lotwstatus").textContent = e.message;
  }
});
async function uploadAdif(file, status) {
  if (!file) throw Error("Choose an ADIF file first.");
  status.textContent = "Reading " + file.name + "…";
  const response = await fetch("/api/logbook/adif?name=" + encodeURIComponent(file.name), {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream", "X-DX-Hunter": "1" },
    body: file,
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(body.detail || "Upload failed (" + response.status + ")");
  status.textContent =
    body.qsos + " QSOs · " + body.entities + " DXCC entities" +
    (body.skipped ? " · " + body.skipped + " skipped (no DXCC and callsign not recognised)" : "");
  return body;
}
on("uploadadif", "click", async () => {
  try {
    await uploadAdif($("adiffile").files[0], $("adifstatus"));
    previous = null;
    await dashboard();
  } catch (e) {
    $("adifstatus").textContent = e.message;
  }
});
on("sync", "click", async () => {
  await api("sync", "POST");
  notice("Synchronization requested.");
});
on("audio", "click", async () => {
  if (audio) {
    await audio.close();
    audio = null;
  } else {
    audio = new AudioContext();
    await audio.resume();
  }
  previous = null;
  $("audio").textContent = audio ? "Mute audio" : "Enable audio";
  $("audio").setAttribute("aria-pressed", String(!!audio));
});
on("searchform", "submit", async () => {
  offset = 0;
  await inspect();
});
on("prev", "click", async () => {
  offset = Math.max(0, offset - 100);
  await inspect();
});
on("next", "click", async () => {
  offset += 100;
  await inspect();
});
async function poll() {
  if (busy || document.hidden) return;
  busy = true;
  try {
    await dashboard();
    if (tab === "inspect" && !offset) await inspect();
    if ($("notice").dataset.network) {
      notice("");
      delete $("notice").dataset.network;
    }
  } catch (e) {
    notice("Dashboard disconnected · " + e.message, { stay: true });
    $("notice").dataset.network = "1";
    previous = null;
  } finally {
    busy = false;
  }
}
(async () => {
  try {
    config = await api("settings");
    setup();
    setupQuick();
    updates();
    await poll();
    setInterval(poll, 5000);
  } catch (e) {
    notice(e.message);
  }
})();
function clock() {
  $("clock").textContent = new Date().toISOString().slice(11, 19) + " UTC";
}
clock();
setInterval(clock, 1000);

// ---- in-app updates ----------------------------------------------------------
// "Update available" in the header; one click on "Update now" runs it.
// The updater container rebuilds DX Hunter and rolls back if it fails.
let upd = { unavailable: true },
  updTimer = 0;
function paintUpdate() {
  const b = $("update"),
    busy = upd.state === "updating",
    failed = upd.state === "failed" || upd.state === "rolled_back";
  b.hidden = !!upd.unavailable || (!busy && !failed && !(upd.behind > 0));
  b.classList.toggle("busy", busy);
  b.textContent = busy
    ? "Updating" + (upd.step ? ": " + upd.step : "…")
    : failed
      ? "Update failed"
      : "Update available";
  b.title = failed ? upd.error || "" : "";
  $("version").textContent = upd.current
    ? "DX Hunter version " + upd.current
    : "DX Hunter";
  $("updatenow").hidden = !!upd.unavailable || busy || !(upd.behind > 0);
  $("updatenow").textContent = failed ? "Try again" : "Update now";
  const list = $("changes").querySelector("ul");
  list.replaceChildren(
    ...(upd.changes || []).map((c) => el("li", c.subject + " · " + c.when)),
  );
  $("changes").hidden = !(upd.behind > 0 && upd.changes?.length);
  $("updmsg").textContent = updateMessage(busy, failed);
}
function updateMessage(busy, failed) {
  if (upd.unavailable)
    return "In-app updates aren't running yet: on the server run git pull && docker compose up -d --build once.";
  if (busy) return "Updating: " + (upd.step || "starting") + " · DX Hunter restarts by itself.";
  if (failed)
    return "The last update didn't work: " + (upd.error || "") + " DX Hunter is still on the previous version.";
  if (upd.behind > 0) return upd.note || "An update is available.";
  if (upd.state === "error") return "Couldn't check: " + (upd.error || "unknown error");
  if (upd.checkedAt) return "Up to date · checked " + new Date(upd.checkedAt).toLocaleTimeString();
  return "";
}
async function updateStatus() {
  try {
    upd = await api("update/status");
  } catch {
    if (upd.state === "updating") upd.step = "Restarting…";
  }
  paintUpdate();
  return upd;
}
function watchUpdate() {
  clearInterval(updTimer);
  updTimer = setInterval(async () => {
    const s = await updateStatus();
    if (s.state === "done") setTimeout(() => location.reload(), 1500);
    if (s.state && s.state !== "updating") clearInterval(updTimer);
  }, 2000);
}
function updateDialog() {
  const failed = upd.state === "failed" || upd.state === "rolled_back";
  const wrap = el("div"),
    card = el("div");
  wrap.className = "modal";
  card.append(
    el("h2", failed ? "Update didn't work" : "Update available"),
    el(
      "p",
      failed
        ? (upd.error || "") + " DX Hunter is still running the previous version."
        : (upd.note ? upd.note + " " : "") +
            "DX Hunter restarts for about a minute; your settings and logbook data are kept.",
    ),
  );
  if (upd.changes?.length) {
    const more = el("details"),
      list = el("ul");
    more.append(el("summary", "What's new"), list);
    upd.changes.forEach((c) => list.append(el("li", c.subject + " · " + c.when)));
    card.append(more);
  }
  const actions = el("div"),
    later = el("button", "Not now"),
    go = el("button", failed ? "Try again" : "Update now");
  actions.className = "actions";
  go.className = "primary";
  actions.append(later, go);
  card.append(actions);
  wrap.append(card);
  document.body.append(wrap);
  const close = () => wrap.remove();
  later.onclick = close;
  // Braces matter: an on* handler that returns false cancels the click, which
  // stopped "What's new" from opening.
  wrap.onclick = (e) => {
    if (e.target === wrap) close();
  };
  wrap.onkeydown = (e) => {
    if (e.key === "Escape") close();
  };
  go.onclick = () => {
    close();
    startUpdate();
  };
  go.focus();
}
async function startUpdate() {
  try {
    upd = await api("update/start", "POST");
  } catch (e) {
    upd = { ...upd, state: "failed", error: e.message };
  }
  paintUpdate();
  watchUpdate();
}
function updates() {
  $("updatenow").addEventListener("click", startUpdate);
  $("checkupd").addEventListener("click", async () => {
    const b = $("checkupd");
    b.disabled = true;
    b.textContent = "Checking…";
    try {
      upd = await api("update/check", "POST");
    } catch (e) {
      upd = { ...upd, state: "error", error: e.message };
    }
    paintUpdate();
    b.disabled = false;
    b.textContent = "Check for updates";
  });
  $("update").addEventListener("click", () => {
    if (upd.state !== "updating") updateDialog();
  });
  updateStatus().then((s) => s.state === "updating" && watchUpdate());
  setInterval(updateStatus, 10 * 60 * 1000);
}
