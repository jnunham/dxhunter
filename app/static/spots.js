import { bandColor } from "./colors.js";
import { el } from "./ui.js";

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

// Key by the same identity as the server's winner selection. A new report
// can replace a winner without destroying its row or all the other cells.
const previous = new WeakMap();

export function renderSpots(body, spots, labels) {
  const old = new Map(Array.from(body.rows, row => [row.dataset.key, row]));
  let next = body.firstChild;
  for (const s of spots) {
    const key = JSON.stringify([s.call, s.band, s.mode]);
    const row = old.get(key) || el("tr");
    old.delete(key);
    row.tabIndex = 0;
    row.classList.toggle("watched", !!s.watched);
    row.classList.toggle("local", s.source === "WSJT-X");
    row.setAttribute("aria-label", "Details for " + s.call + " " + s.band + " " + s.mode);
    row.style.setProperty("--band", bandColor(s.band));
    const values = [
      JSON.stringify(s.dxped), JSON.stringify(s.chance), s.entity,
      s.khz.toFixed(2), s.band, s.mode_est ? s.mode + "?" : s.mode,
      s.spotter, s.location, s.snr == null ? "—" : s.snr + " dB",
      s.distance == null ? "—" : s.distance + " km", s.age + "s",
      (s.sources || [s.source]).map(x => labels[x] || x).join(" + "),
    ];
    const before = previous.get(row);
    if (!before) row.dataset.key = key;
    values.forEach((value, i) => {
      if (before && before[i] === value) return;
      const cell = row.cells[i] || row.insertCell();
      if (i === 0) cell.replaceChildren(callCell(s));
      else if (i === 1) cell.replaceChildren(chancePill(s.chance));
      else cell.textContent = value ?? "—";
    });
    previous.set(row, values);
    row.dataset.age = s.age;
    row.dataset.observed = performance.now();
    if (row !== next) body.insertBefore(row, next);
    next = row.nextSibling;
  }
  for (const row of old.values()) row.remove();
}

// Advance displayed ages between network polls without rebuilding rows.
export function tickAges(body) {
  const now = performance.now();
  for (const row of body.rows) {
    const age = Number(row.dataset.age) + Math.floor((now - Number(row.dataset.observed)) / 1000);
    const value = age + "s";
    if (row.cells[10].textContent !== value) row.cells[10].textContent = value;
    previous.get(row)[10] = value;
  }
}
