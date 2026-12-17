export const $ = (id) => document.getElementById(id);
export const el = (tag, text) => {
  const n = document.createElement(tag);
  if (text != null) n.textContent = text;
  return n;
};

export async function api(path, method = "GET", body) {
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
