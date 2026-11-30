"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, text) => {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  return n;
};
const MODES = ["FT8", "FT4", "CW", "SSB", "RTTY", "JT65", "Q65", "MSK144", "PSK31", "Unknown"];
const HUNT_HELP = {
  ATNO: "Entities you have never worked on any band or mode.",
  "All-time unconfirmed": "Entities with no confirmation on any band or mode (includes never worked).",
  "Digital DXCC needed": "Digital spots for entities without a confirmed digital QSO.",
  "Band-specific DXCC needed": "Entities not yet confirmed on the spot's band.",
  "All spots": "No logbook filtering — every spot that passes your radio and receiver filters.",
};
const CALL = /^(?=[A-Z0-9/]*[A-Z])(?=[A-Z0-9/]*\d)[A-Z0-9/]{3,18}$/;
const GRID = /^[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?$/i;
const IPV4 = /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/;

let state,
  steps = [],
  index = 0,
  wavelog = null, // {url, stations}
  picked = new Set(),
  nodes = [];

function notice(message) {
  if (!$("notice")) return;
  $("notice").textContent = message || "";
  $("notice").hidden = !message;
}
async function api(path, method = "GET", body) {
  const r = await fetch("/api/" + path, {
    method,
    headers: { "Content-Type": "application/json", "X-DX-Hunter": "1" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try {
    data = await r.json();
  } catch {}
  if (!r.ok) throw Error((data && data.detail) || "Request failed (" + r.status + ")");
  return data;
}
function chips(root, name, values, selected) {
  const field = el("fieldset"),
    group = el("div");
  group.className = "choices";
  field.append(el("legend", name[0].toUpperCase() + name.slice(1)), group);
  for (const v of values) {
    const label = el("label"),
      input = el("input");
    input.type = "checkbox";
    input.name = name;
    input.value = v;
    input.checked = selected.includes(v);
    label.append(input, document.createTextNode(v));
    group.append(label);
  }
  $(root).append(field);
}
const checked = (name) =>
  Array.from(document.querySelectorAll('input[name="' + name + '"]:checked'), (i) => i.value);
const radio = (name) => document.querySelector('input[name="' + name + '"]:checked').value;
const call = () => $("call").value.trim().toUpperCase();

function toGrid(lat, lon) {
  lon += 180;
  lat += 90;
  const A = (n) => String.fromCharCode(65 + n),
    a = (n) => String.fromCharCode(97 + n);
  return (
    A(Math.floor(lon / 20)) +
    A(Math.floor(lat / 10)) +
    Math.floor((lon % 20) / 2) +
    Math.floor(lat % 10) +
    a(Math.floor((lon % 2) * 12)) +
    a(Math.floor((lat % 1) * 24))
  );
}

/* ---------- navigation ---------- */
function show(i) {
  index = i;
  steps.forEach((s, n) => (s.hidden = n !== i));
  Array.from($("steps").children).forEach((li, n) => {
    li.className = n < i ? "done" : n === i ? "current" : "";
  });
  $("back").hidden = i === 0;
  $("next").textContent = i === steps.length - 1 ? "Finish setup" : "Next";
  notice("");
  const name = steps[i].dataset.step;
  if (name === "nearby" && !nodes.length) loadNodes();
  if (name === "sources") refreshSenders();
  if (name === "review") review();
  window.scrollTo(0, 0);
}

function validate(name) {
  if (name === "account") {
    const needed = state.needs_account || $("changepwbox").checked;
    if (!needed) return;
    if (!/^[A-Za-z0-9._-]{1,32}$/.test($("username").value.trim()))
      throw Error("Username may use letters, digits, dot, dash and underscore.");
    if ($("password").value.length < 10) throw Error("Use at least 10 characters for the password.");
    if ($("password").value !== $("password2").value) throw Error("The passwords do not match.");
  }
  if (name === "station") {
    if (!CALL.test(call())) throw Error("Enter a valid callsign.");
    if (!GRID.test($("grid").value.trim())) throw Error("Enter a valid grid square, e.g. FN31 or FN31pr.");
    const login = $("cluster_login").value.trim().toUpperCase();
    if (login && !/^[A-Z0-9/]{3,18}(-[0-9]{1,2})?$/.test(login))
      throw Error("Cluster login should be a callsign with optional -SSID.");
  }
  if (name === "wavelog" && !$("skipwl").checked) {
    if (!wavelog) throw Error("Press “Test connection” first, or tick “Skip for now”.");
  }
  if (name === "sources") {
    if ($("feed_cluster").checked && !$("cluster_host").value.trim())
      throw Error("Enter a cluster host, or untick the DX cluster.");
    const ip = $("wsjt_ip").value.trim();
    if ($("feed_wsjt").checked && ip && !IPV4.test(ip)) throw Error("Enter the WSJT-X computer's IPv4 address.");
    if (!$("feed_rbn").checked && !$("feed_cluster").checked && !$("feed_wsjt").checked)
      throw Error("Enable at least one spot source.");
  }
  if (name === "nearby") {
    const mode = radio("geomode");
    if (mode === "radius" && !(Number($("radius").value) > 0)) throw Error("Enter a distance in km.");
    if (mode === "pick" && !picked.size) throw Error("Tick at least one skimmer, or choose another option.");
  }
  if (name === "hunt") {
    if (!checked("bands").length) throw Error("Pick at least one band.");
    if (!checked("modes").length) throw Error("Pick at least one mode.");
  }
}

$("back").onclick = () => show(Math.max(0, index - 1));
$("next").onclick = async () => {
  try {
    validate(steps[index].dataset.step);
    if (index < steps.length - 1) return show(index + 1);
    await finish();
  } catch (e) {
    notice(e.message);
  }
};

/* ---------- station ---------- */
if (window.isSecureContext && navigator.geolocation) $("locate").hidden = false;
$("locate").onclick = () => {
  notice("");
  navigator.geolocation.getCurrentPosition(
    (p) => {
      $("grid").value = toGrid(p.coords.latitude, p.coords.longitude);
      nodes = [];
    },
    () => notice("Location unavailable. Type your grid square instead."),
    { timeout: 10000 },
  );
};
$("grid").addEventListener("change", () => (nodes = []));
$("call").addEventListener("change", () => {
  const login = $("cluster_login");
  if (!login.dataset.edited && CALL.test(call())) login.value = call() + "-9";
});
$("cluster_login").addEventListener("input", (e) => (e.target.dataset.edited = "1"));

/* ---------- wavelog ---------- */
$("url").addEventListener("input", () => (wavelog = null));
$("key").addEventListener("input", () => (wavelog = null));
$("testwl").onclick = async () => {
  $("wlstatus").textContent = "Testing…";
  $("wlstations").replaceChildren();
  wavelog = null;
  try {
    const r = await api("setup/wavelog", "POST", { url: $("url").value.trim(), key: $("key").value.trim() });
    wavelog = r;
    $("url").value = r.url;
    $("wlstatus").textContent = "Connected · " + r.stations.length + " station location(s) found";
    const excluded = new Set(state.station.excluded || []);
    const box = el("fieldset"),
      group = el("div");
    group.className = "choices";
    box.append(el("legend", "Station locations that count toward your DXCC (untick other operators' locations)"), group);
    for (const s of r.stations) {
      const label = el("label"),
        input = el("input");
      input.type = "checkbox";
      input.name = "wlstation";
      input.value = s.id;
      input.checked = !excluded.has(s.id);
      label.append(input, document.createTextNode(s.name + " (#" + s.id + ")"));
      group.append(label);
    }
    $("wlstations").append(box);
    $("skipwl").checked = false;
  } catch (e) {
    $("wlstatus").textContent = e.message;
  }
};

/* ---------- sources ---------- */
$("clusterpreset").onchange = () => {
  const p = state.clusters[Number($("clusterpreset").value)];
  if (p) {
    $("cluster_host").value = p.host;
    $("cluster_port").value = p.port;
  }
};
async function refreshSenders() {
  $("wsjthelp").textContent =
    "In WSJT-X open Settings → Reporting and set UDP Server to " +
    location.hostname +
    ", port 2237 (unless you changed the UDP port at install). " +
    "Packets are accepted only from the address above, and only when WSJT-X reports your callsign. " +
    "Leave the address blank for now if you don't know it: once WSJT-X is sending, come back to this step and its address appears here as a button.";
  try {
    const s = await api("setup/state");
    $("senders").replaceChildren();
    if (s.wsjt_senders.length) {
      const p = el("p", "WSJT-X packets were received from: ");
      p.className = "hint";
      for (const ip of s.wsjt_senders) {
        const b = el("button", ip);
        b.type = "button";
        b.onclick = () => ($("wsjt_ip").value = ip);
        p.append(b, document.createTextNode(" "));
      }
      $("senders").append(p);
    }
  } catch {}
}

/* ---------- nearby receivers ---------- */
function geoHint() {
  const mode = radio("geomode");
  $("radiusbox").hidden = mode !== "radius";
  $("geohint").textContent = {
    any: "All spots are considered no matter who heard them.",
    radius:
      "Only receivers with a known location inside this distance count. RBN skimmers report their grid; traditional cluster spotters usually don't, so most of those will be hidden (you can add known spotters later in Station settings).",
    pick: "Only the skimmers you tick below (plus your own WSJT-X) count. Traditional cluster spots from other spotters will be hidden.",
  }[mode];
}
document.querySelectorAll('input[name="geomode"]').forEach((r) => (r.onchange = geoHint));
$("loadnodes").onclick = () => loadNodes();
async function loadNodes() {
  const grid = $("grid").value.trim();
  $("nodestatus").textContent = "Loading…";
  try {
    const r = await api("setup/nodes?limit=40&grid=" + encodeURIComponent(grid));
    nodes = r.nodes;
    $("nodestatus").textContent = r.total
      ? r.total + " skimmers active in the last 24 h · RBN directory " + r.status
      : "RBN directory not loaded yet (" + r.status + "). It downloads at startup — try Refresh in a minute.";
    $("nodes").replaceChildren(
      ...nodes.map((n) => {
        const row = el("tr"),
          box = el("input"),
          td = el("td");
        box.type = "checkbox";
        box.checked = picked.has(n.call);
        box.onchange = () => {
          box.checked ? picked.add(n.call) : picked.delete(n.call);
          if (box.checked) document.querySelector('input[name="geomode"][value="pick"]').checked = true;
          geoHint();
        };
        td.append(box);
        row.append(td, el("td", n.call), el("td", n.grid), el("td", Math.round(n.km) + " km"), el("td", n.zone || "—"));
        return row;
      }),
    );
    if (nodes.length >= 5 && !$("radius").dataset.edited) {
      // Suggest a radius that captures your nearest handful of skimmers.
      $("radius").value = Math.max(300, Math.ceil(nodes[Math.min(7, nodes.length - 1)].km / 100) * 100);
    }
  } catch (e) {
    $("nodestatus").textContent = e.message;
  }
}
$("radius").addEventListener("input", (e) => (e.target.dataset.edited = "1"));

/* ---------- hunting ---------- */
$("profile").onchange = () => ($("profilehint").textContent = HUNT_HELP[$("profile").value] || "");

/* ---------- review & save ---------- */
function payload() {
  const f = { ...state.filters };
  const feeds = [];
  if ($("feed_rbn").checked) feeds.push("RBN");
  if ($("feed_cluster").checked) feeds.push("Cluster");
  if ($("feed_wsjt").checked) feeds.push("WSJT-X");
  const skip = $("skipwl").checked;
  const station = {
    ...state.station,
    call: call(),
    grid: $("grid").value.trim().toUpperCase(),
    cluster_login: $("cluster_login").value.trim().toUpperCase(),
    cluster_host: $("cluster_host").value.trim(),
    cluster_port: Number($("cluster_port").value) || 8000,
    wsjt_ip: $("wsjt_ip").value.trim(),
    feeds,
  };
  if (!skip && wavelog) station.url = wavelog.url;
  if (!skip && wavelog && wavelog.stations.length) {
    station.excluded = wavelog.stations
      .map((s) => s.id)
      .filter((id) => !checked("wlstation").includes(String(id)));
  }
  const mode = radio("geomode");
  f.radius = mode === "radius" ? Number($("radius").value) : null;
  if (mode === "pick") f.allow = [...picked, station.call];
  else f.allow = [];
  f.profile = $("profile").value;
  f.bands = checked("bands");
  f.modes = checked("modes");
  f.sources = feeds.length ? feeds : state.sources;
  if (!station.url) f.profile = "All spots";
  const body = { station, key: skip ? "" : $("key").value.trim(), filters: f };
  if (state.needs_account || $("changepwbox").checked)
    body.account = { username: $("username").value.trim(), password: $("password").value };
  return body;
}
function review() {
  const p = payload(),
    s = p.station,
    f = p.filters,
    rows = [
      ["Callsign", s.call + "  ·  grid " + s.grid],
      ["Cluster login", s.cluster_login || s.call],
      [
        "Wavelog",
        $("skipwl").checked || !wavelog
          ? "Not connected (All spots only)"
          : s.url +
            (wavelog.stations.length
              ? " · " + (wavelog.stations.length - s.excluded.length) + " location(s) counted"
              : ""),
      ],
      [
        "Sources",
        s.feeds
          .map((x) =>
            x === "Cluster" ? "DX cluster " + s.cluster_host + ":" + s.cluster_port : x === "WSJT-X" ? "WSJT-X " + (s.wsjt_ip || "(IP not set yet)") : x,
          )
          .join(", "),
      ],
      [
        "Receivers",
        f.allow.length ? "Only " + f.allow.join(", ") : f.radius ? "Within " + f.radius + " km of " + s.grid : "Anywhere",
      ],
      ["Hunting", f.profile + " · " + f.bands.join(" ") + " · " + f.modes.join(" ")],
    ];
  if (p.account) rows.unshift(["Login", p.account.username + " / ••••••"]);
  $("review").replaceChildren(...rows.flatMap(([k, v]) => [el("dt", k), el("dd", v)]));
}
async function finish() {
  $("next").disabled = true;
  try {
    const body = payload();
    await api("setup", "POST", body);
    const done = el("section");
    done.append(
      el("small", "ALL SET"),
      el("h1", "Setup complete"),
      el(
        "p",
        body.account
          ? "Opening the dashboard. Your browser will ask you to sign in as “" + body.account.username + "”."
          : "Opening the dashboard…",
      ),
    );
    document.querySelector("main").replaceChildren(done);
    setTimeout(() => (location.href = "/"), 1800);
  } catch (e) {
    notice(e.message);
    $("next").disabled = false;
  }
}

/* ---------- start ---------- */
(async () => {
  try {
    state = await api("setup/state");
  } catch (e) {
    return notice(e.message);
  }
  const s = state.station;
  steps = Array.from(document.querySelectorAll("main > section[data-step]"));
  if (!state.needs_account) {
    $("changepw").hidden = false;
    $("username").value = state.username;
    const toggle = () =>
      ["username", "password", "password2"].forEach((id) => ($(id).disabled = !$("changepwbox").checked));
    $("changepwbox").onchange = toggle;
    toggle();
  }
  $("steps").replaceChildren(...steps.map((x) => el("li", x.dataset.title)));
  $("call").value = s.call || "";
  $("grid").value = s.grid || "";
  $("cluster_login").value = s.cluster_login || "";
  if (s.cluster_login) $("cluster_login").dataset.edited = "1";
  $("url").value = s.url || "";
  $("key").placeholder = state.has_key ? "Stored · leave blank to keep" : "Paste your read-only key";
  $("feed_rbn").checked = s.feeds.includes("RBN");
  $("feed_cluster").checked = s.feeds.includes("Cluster");
  $("feed_wsjt").checked = s.feeds.includes("WSJT-X");
  $("clusterpreset").replaceChildren(
    new Option("Custom", ""),
    ...state.clusters.map((c, i) => new Option(c.name + " · " + c.host + ":" + c.port, i)),
  );
  $("cluster_host").value = s.cluster_host || (state.clusters[0] || {}).host || "";
  $("cluster_port").value = s.cluster_host ? s.cluster_port : (state.clusters[0] || {}).port || 8000;
  const preset = state.clusters.findIndex((c) => c.host === $("cluster_host").value);
  $("clusterpreset").value = preset >= 0 ? String(preset) : "";
  $("wsjt_ip").value = s.wsjt_ip || "";
  for (const call of state.filters.allow || []) if (call !== s.call) picked.add(call);
  if (state.configured) {
    const mode = picked.size ? "pick" : state.filters.radius ? "radius" : "any";
    document.querySelector('input[name="geomode"][value="' + mode + '"]').checked = true;
    if (state.filters.radius) {
      $("radius").value = state.filters.radius;
      $("radius").dataset.edited = "1";
    }
  }
  geoHint();
  $("profile").replaceChildren(...state.hunts.map((h) => new Option(h, h)));
  $("profile").value = state.filters.profile;
  $("profile").onchange();
  chips("huntchips", "bands", state.bands, state.filters.bands);
  chips("huntchips", "modes", MODES, state.filters.modes);
  if (state.configured && s.url && state.has_key) {
    // Re-running setup: the saved Wavelog connection is fine as-is.
    wavelog = { url: s.url, stations: [] };
    $("wlstatus").textContent = "Saved connection · press Test to re-check locations";
  }
  show(0);
})();
