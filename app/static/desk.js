import { $, el, api } from "./ui.js";
import { bandColor } from "./colors.js";

const prefs = JSON.parse(localStorage.getItem("hunter.display") || "{}");
const save = () => localStorage.setItem("hunter.display", JSON.stringify(prefs));
const identify = s => JSON.stringify([s.call, s.band, s.mode]);
let config, apply, refresh, notice, data, list, view = "", last, paired, band, initialized;
let rules = new Set();
const cooldown = new Map();
const box = () => $("content");
function button(label, action) {
  const b = el("button", label);
  b.type = "button";
  b.onclick = () => Promise.resolve().then(action).catch(e => notice(e.message));
  return b;
}
function sheet(title) {
  $("sheetTitle").textContent = title;
  box().replaceChildren();
  if (!$("sheet").open) $("sheet").showModal();
}
function url(value) {
  try {
    const u = new URL(value);
    if (["http:", "https:"].includes(u.protocol) && !u.username && !u.password) return u;
  } catch {}
}
function openLink(name, address) {
  const target = url(address);
  if (!target) return;
  const a = el("a", name);
  a.href = target.href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  box().append(a);
}
function match(s) {
  return ["call:" + s.call, "entity:" + s.dxcc, "band:" + s.dxcc + ":" + s.band,
    "mode:" + s.mode, s.dxped && "expedition"].some(k => rules.has(k));
}
function label(k) {
  const [type, value, b] = k.split(":");
  return type === "expedition" ? "DXpeditions" : type === "call" || type === "mode"
    ? value : [config().entities[value] || value, b].filter(Boolean).join(" · ");
}
function toggle(k, render) {
  return button((rules.has(k) ? "★ " : "☆ ") + label(k), async () => {
    const next = new Set(rules);
    if (next.has(k)) next.delete(k); else next.add(k);
    await api("v1/opportunities/watchlist", "PUT", { rules: [...next] });
    rules = next;
    render();
    await refresh();
  });
}
function details(s) {
  sheet(s.call);
  const summary = el("strong", [s.entity, s.band, s.mode, s.khz.toFixed(2) + " kHz"].join(" · "));
  summary.style.color = bandColor(s.band);
  box().append(summary, el("p", "Award status · " + (s.award || "Unknown")),
    el("h3", (s.chance?.label || "Unknown") + " chance"));
  for (const text of s.chance?.reasons || []) box().append(el("p", text));
  if (s.dxped) box().append(el("p", [s.dxped.bulletin, s.dxped.start, s.dxped.end].filter(Boolean).join(" · ")));
  box().append(el("p", [s.spotter, s.location, s.distance != null && s.distance + " km from you"].filter(Boolean).join(" · ")));
  box().append(el("h3", "Recent reports · UTC"));
  const reports = el("div", "Reading reports…");
  box().append(reports);
  const query = new URLSearchParams({call:s.call, band:s.band, mode:s.mode});
  api("reports?" + query).then(samples => {
    reports.replaceChildren();
    for (const [call, snr, time] of samples) {
      const at = new Date(time * 1000).toISOString().slice(11,19);
      const row = el("div", at + "   " + call + "   " + (snr == null ? "—" : snr + " dB"));
      row.className = "report";
      reports.append(row);
    }
    if (!samples.length) reports.textContent = "No recent reports";
  }).catch(() => reports.textContent = "Report history unavailable");
  box().append(el("h3", "Watch on this station"));
  for (const k of ["call:" + s.call, "mode:" + s.mode, "expedition",
    ...(s.dxcc ? ["entity:" + s.dxcc, "band:" + s.dxcc + ":" + s.band] : [])])
    box().append(toggle(k, () => details(s)));
  box().append(el("h3", "Actions"), button("Copy callsign", async () => {
    try {
      await navigator.clipboard.writeText(s.call);
      box().append(el("p", "Copied " + s.call));
    } catch { window.prompt("Copy callsign", s.call); }
  }), button("Show on QTHClock", () => {
    const target = url(prefs.clock);
    if (!target) { watches(); box().querySelector('input[type="url"]').focus(); return; }
    const [lat, lon] = s.position || [];
    target.hash = new URLSearchParams({ call: s.call, lat: lat ?? "", lon: lon ?? "", band: s.band, mode: s.mode, f: s.khz });
    paired = window.open(target.href, "stationClock");
  }));
  openLink("QRZ", "https://www.qrz.com/db/" + encodeURIComponent(s.call));
  const log = url(config().station.url);
  if (log && config().station.logbook === "wavelog") {
    log.pathname = log.pathname.replace(/\/(?:index\.php\/)?api(?:\/.*)?$/i, "/");
    log.search = log.hash = "";
    openLink("Wavelog", log.href);
  }
}
function setting(key, text, type, fallback = "") {
  const wrap = el("label", text), field = el("input");
  field.type = type;
  if (type === "checkbox") field.checked = prefs[key] ?? fallback;
  else field.value = prefs[key] ?? fallback;
  if (type === "number") field.min = 1;
  field.onchange = () => {
    if (!field.reportValidity()) return;
    if (type === "url" && field.value && !url(field.value)) {
      field.value = prefs[key] || "";
      return window.alert("Enter an HTTP or HTTPS address without credentials.");
    }
    prefs[key] = type === "checkbox" ? field.checked : field.value;
    save();
  };
  wrap.append(field);
  box().append(wrap);
}
function watches() {
  sheet("Watches & alerts");
  box().append(el("p", "Watch rules are shared. Open any row to watch its entity, band or mode. Alerts use the current hunt’s displayed results."));
  const input = el("input");
  input.placeholder = "Callsign";
  input.setAttribute("aria-label", "Callsign");
  box().append(input, button("Add watch", () => {
    const value = input.value.trim().toUpperCase();
    if (!/^[A-Z0-9/]{2,24}$/.test(value)) return input.focus();
    if (!rules.has("call:" + value)) toggle("call:" + value, watches).click();
  }), el("h3", "Shared watches"));
  for (const k of new Set([...rules, "expedition"])) box().append(toggle(k, watches));
  box().append(el("h3", "On this display"));
  setting("new", "New needed entities", "checkbox", true);
  setting("watch", "Watched station appears", "checkbox", true);
  setting("local", "New local decode", "checkbox", false);
  setting("good", "Chance improves to Good", "checkbox", false);
  setting("suppress", "Mute previously worked entities", "checkbox", false);
  setting("cool", "Cooldown per call (minutes)", "number", 10);
  setting("start", "Quiet from (local)", "time");
  setting("end", "Quiet until (local)", "time");
  setting("goal", "Confirmed goal (blank for automatic)", "number");
  setting("clock", "Trusted QTHClock URL", "url");
  setting("follow", "Follow band in paired QTHClock tab", "checkbox", false);
  box().append(el("p", "Use Show on QTHClock to pair. Audio requires Enable audio. Quiet hours mute sound."));
}
function health() {
  sheet("Feed status");
  for (const [name, feed] of Object.entries(data.sources)) {
    const mins = feed.last ? Math.max(0, Math.floor((Date.now()/1000 - feed.last)/60)) : null;
    const state = !config().station.feeds.includes(name) ? "Disabled" :
      /error|failed|disconnect|retry/i.test(feed.state) ? "Disconnected" :
      mins == null ? "Waiting" : mins >= 15 ? "Stale" : mins >= 5 ? "Delayed" : "Live";
    box().append(el("h3", name + " · " + state), el("p", feed.state + " · " +
      (mins == null ? "No reports yet" : "Last report " + mins + " min ago")));
  }
  box().append(el("p", "A quiet band can delay reports. Check receiver settings and rejected spots before reconnecting."),
    button("Diagnostics", () => { $("sheet").close(); document.querySelector('[data-tab="inspect"]').click(); }));
}
function notify(rows, beep) {
  const next = new Map(rows.map(s => [identify(s), s]));
  const before = last;
  last = next;
  if (!before || !beep) return;
  const now = new Date(), time = now.toTimeString().slice(0,5);
  const quiet = prefs.start && prefs.end && (prefs.start <= prefs.end
    ? time >= prefs.start && time < prefs.end : time >= prefs.start || time < prefs.end);
  const key = s => data.profile === "Band-specific DXCC needed" ? s.dxcc + "/" + s.band : s.dxcc;
  const known = new Set(Array.from(before.values(), key));
  for (const s of rows) {
    const old = before.get(identify(s));
    if (prefs.suppress && ["Confirmed","Worked"].includes(s.award)) continue;
    const reason = !old && s.watched && prefs.watch !== false ? "Watch" :
      s.source === "WSJT-X" && old?.source !== s.source && prefs.local ? "Local decode" :
      old && prefs.good && old.chance?.label !== "Good" && s.chance?.label === "Good" ? "Good chance" :
      data.sync === "Current" && data.profile !== "All spots" && prefs.new !== false && s.dxcc && !known.has(key(s)) ? data.profile : "";
    if (!reason || now - (cooldown.get(s.call) || 0) < Number(prefs.cool || 10)*60000) continue;
    cooldown.set(s.call, +now);
    if (cooldown.size > 500) cooldown.delete(cooldown.keys().next().value);
    $("signal").textContent = reason + " · " + s.call + " · " + s.band + " " + s.mode;
    $("signal").hidden = false;
    setTimeout(() => $("signal").hidden = true, 4500);
    if (!quiet) beep(reason === "Watch" ? 990 : reason === "ATNO" ? 880 : 660);
    break;
  }
}
function deepLink() {
  const args = new URLSearchParams(location.hash.slice(1));
  if (!args.has("call") || !data) return;
  const row = data.spots.find(s => s.call === args.get("call") && (!args.get("band") || args.get("band") === s.band) && (!args.get("mode") || args.get("mode") === s.mode));
  if (row) details(row); else notice("Station no longer matches the current hunt.");
  history.replaceState(null, "", location.pathname + location.search);
}
export function present(d, rows, beep) {
  data = d;
  rules = new Set(d.watches || []);
  for (const s of rows) s.watched = match(s);
  notify(rows, beep);
  const n = d.stats?.confirmed ?? 0;
  const goal = Number(prefs.goal) || Math.min(n + (d.stats?.unconfirmed || 0) + (d.stats?.atno || 0) || 100, Math.max(100, (Math.floor(n/25)+1)*25));
  $("progress").max = goal;
  $("progress").value = n;
  $("target").textContent = !d.stats ? "DXCC" : n >= goal ? "Goal reached" : (goal-n) + " to go";
  $("goal").textContent = (d.stats ? n : "—") + " / " + goal;
  $("profileQuick").value = d.profile;
  $("alerts").textContent = "Watches" + (rules.size ? " · " + rules.size : "");
  if (paired?.closed || (!paired && !window.opener)) band = "";
  const selected = prefs.follow && band;
  list = rows.filter(s => (!selected || s.band === selected) &&
    (!view || (view === "watch" ? s.watched : !!s.dxped)));
  $("clearView").hidden = !(view || selected);
  if (view || selected) $("result").textContent = list.length + " matches · " + [view, selected].filter(Boolean).join(" · ");
  if (!initialized) { initialized = true; deepLink(); }
  return list;
}
export function desk(get, change, reload, message) {
  config = get; apply = change; refresh = reload; notice = message;
  $("health").onclick = health;
  $("alerts").onclick = watches;
  $("clearView").onclick = () => { view = ""; band = ""; prefs.follow = false; save(); refresh(); };
  const panel = $("quickBox");
  const small = matchMedia("(max-width: 760px)");
  panel.hidden = small.matches;
  small.onchange = () => { panel.hidden = small.matches; more.setAttribute("aria-expanded", String(!panel.hidden)); };
  const more = $("moreFilters");
  more.setAttribute("aria-expanded", String(!panel.hidden));
  more.onclick = () => { panel.hidden = !panel.hidden; more.setAttribute("aria-expanded", String(!panel.hidden)); };
  for (const name of config().hunts) $("profileQuick").add(new Option(name, name));
  $("profileQuick").onchange = e => apply({profile:e.target.value}).catch(e => notice(e.message));
  const presets = $("presetQuick");
  const populate = () => {
    presets.replaceChildren(new Option("Quick views", ""));
    for (const [k, label] of Object.entries({watch:"Watched only", dx:"DXpeditions", strong:"SNR ≥ −10 dB", six:"6 m only"}))
      presets.add(new Option(label, k));
    for (const name of Object.keys(config().profiles)) presets.add(new Option("Saved · " + name, "saved:" + name));
  };
  populate();
  presets.onpointerdown = populate;
  presets.onfocus = populate;
  presets.onchange = async () => {
    const k = presets.value;
    presets.value = "";
    view = k === "watch" || k === "dx" ? k : "";
    try {
      if (k === "strong") await apply({ snr:-10 });
      else if (k === "six") await apply({ bands:["6m"] });
      else if (k.startsWith("saved:")) await apply(config().profiles[k.slice(6)]);
      else await refresh();
    } catch(e) { notice(e.message); }
  };
  const pick = e => {
    const row = e.target.closest("tr");
    const s = list?.find(x => identify(x) === row?.dataset.key);
    if (s) details(s);
  };
  $("spots").onclick = pick;
  $("spots").onkeydown = e => { if (["Enter"," "].includes(e.key)) { e.preventDefault(); pick(e); } };
  addEventListener("hashchange", deepLink);
  addEventListener("message", e => {
    if (!prefs.follow || e.origin !== url(prefs.clock)?.origin || !e.source ||
        (e.source !== paired && e.source !== window.opener) || e.data?.type !== "qth-band") return;
    if (e.data.band && !config().bands.includes(e.data.band)) return;
    if (band !== e.data.band) { band = e.data.band; refresh().catch(e => notice(e.message)); }
  });
}
let timer, generation = 0;
export function previewFilters(read, reset) {
  const form = $("filterform");
  function preview() {
    const token = ++generation;
    clearTimeout(timer);
    $("preview").textContent = "Checking…";
    timer = setTimeout(async () => {
      try {
        const r = await api("filters/preview", "POST", read());
        if (token === generation) $("preview").textContent = r.visible + " matches";
      } catch { if (token === generation) $("preview").textContent = "Check fields"; }
    }, 450);
  }
  for (const h of form.querySelectorAll(":scope > h3")) {
    const group = el("details");
    h.before(group); group.open = true;
    group.append(el("summary", h.textContent));
    while (h.nextElementSibling && !h.nextElementSibling.matches("h3,.actions")) {
      group.append(h.nextElementSibling);
    }
    h.remove();
  }
  form.oninput = preview;
  form.onclick = e => { if (e.target.closest(".grouphead")) preview(); };
  if (!form.dataset.preview) {
    form.dataset.preview = "on";
    form.addEventListener("invalid", e => { const section = e.target.closest("details"); if (section) section.open = true; }, true);
  }
  form.onchange = preview;
  $("restore").onclick = () => { reset(config().filters); preview(); };
  preview();
}
