import { $, el } from "./ui.js";

export function options(select, values) {
  select.replaceChildren(...values.map((v) => new Option(v, v)));
}
export function chips(root, name, values, labels = {}, help = "", legend = "") {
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
export function modeChips(root, groups, selected, modeFrom) {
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
      (modeFrom?.[group] || "any source") + ".";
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
export function mark(form, name, values) {
  form
    .querySelectorAll('input[name="' + name + '"]')
    .forEach((i) => (i.checked = values.includes(i.value)));
}
export function checked(form, name) {
  return Array.from(
    form.querySelectorAll('input[name="' + name + '"]:checked'),
    (i) => i.value,
  );
}
