// Safe DOM builders. API data is only ever placed with textContent / text nodes, never as markup.
export function h(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2), v);
    else if (k === "value") node.value = v;
    else node.setAttribute(k, v === true ? "" : String(v));
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return node;
}

export const $ = (id) => document.getElementById(id);
export const clear = (node) => node.replaceChildren();

export function setStatus(message, kind = "info") {
  const s = $("status");
  s.textContent = message || "";
  s.className = "status " + kind;
}

// Render any JSON value as nested definition lists (text only).
export function renderValue(value) {
  if (value === null || value === undefined) return h("span", { class: "muted", text: "-" });
  if (Array.isArray(value)) {
    if (value.every((v) => typeof v !== "object" || v === null)) return h("span", { text: value.join(", ") || "-" });
    return h("ul", {}, value.map((v) => h("li", {}, renderValue(v))));
  }
  if (typeof value === "object") {
    const dl = h("dl", { class: "kv" });
    for (const [k, v] of Object.entries(value)) dl.append(h("dt", { text: k }), h("dd", {}, renderValue(v)));
    return dl;
  }
  return h("span", { text: String(value) });
}

export function table(headers, rows) {
  return h(
    "table",
    {},
    h("thead", {}, h("tr", {}, headers.map((x) => h("th", { scope: "col", text: x })))),
    h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, c))))),
  );
}

export function field(label, input, hint) {
  const id = input.id || "f" + Math.random().toString(36).slice(2, 9);
  input.id = id;
  return h("div", { class: "field" }, h("label", { for: id, text: label }), input, hint ? h("small", { class: "muted", text: hint }) : null);
}

export const shortId = (id) => String(id).slice(0, 8);

export function button(label, onclick, cls = "") {
  return h("button", { type: "button", class: cls, text: label, onclick });
}

// Run an async action, disabling the clicked control and reporting errors in the status line.
export function guarded(fn, describeErr) {
  return async (event) => {
    const btn = event && event.currentTarget instanceof HTMLButtonElement ? event.currentTarget : null;
    if (btn) btn.disabled = true;
    try {
      await fn(event);
    } catch (err) {
      setStatus(describeErr(err), "error");
    } finally {
      if (btn) btn.disabled = false;
    }
  };
}
