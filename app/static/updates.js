import { $, el, api } from "./ui.js";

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
export function updates() {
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
