import { api } from "./api.js";
import { renderTopbar, report, requireRole } from "./auth.js";
import { $, button, clear, field, guarded, h, renderValue, setStatus, shortId, table } from "./dom.js";

requireRole("reviewer");
renderTopbar("Reviewer");

async function loadList() {
  const apps = await api("GET", "/applications");
  const box = $("list");
  clear(box);
  if (apps.length === 0) {
    box.append(h("p", { class: "muted", text: "Nothing is assigned to you right now." }));
    return;
  }
  box.append(h("div", { class: "table-wrap" }, table(
    ["Application", "Status", ""],
    apps.map((a) => [shortId(a.id), h("span", { class: "badge", text: a.status }), button("Open", guarded(() => open(a.id), report), "secondary")]),
  )));
}

async function open(id) {
  const a = await api("GET", "/applications/" + encodeURIComponent(id));
  const box = $("detail");
  clear(box);
  const panel = h("section", { class: "panel", "aria-label": "Masked application" },
    h("h2", { text: "Application " + shortId(a.id) }),
    h("p", {}, "Status: ", h("span", { class: "badge", text: a.status })),
    renderValue(a.masked_view));
  if (a.my_review) {
    panel.append(h("p", { class: "status ok", text: "You submitted this review (weighted total " + a.my_review.weighted_total + ")." }));
    box.append(panel);
    return;
  }
  if (a.status !== "assigned" && a.status !== "under_review") {
    panel.append(h("p", { class: "muted", text: "Scoring is closed for this application." }));
    box.append(panel);
    return;
  }
  const inputs = {};
  const form = h("form", { "aria-label": "Score form" }, h("h3", { text: "Your scores" }));
  for (const c of a.rubric.criteria) {
    const input = h("input", { type: "number", min: c.min, max: c.max, step: "any", required: true, inputmode: "decimal" });
    inputs[c.id] = input;
    form.append(field(c.id + " (" + c.min + " to " + c.max + ", weight " + c.weight + ")", input));
  }
  form.append(h("button", { type: "submit", text: "Sign and submit scores" }));
  form.addEventListener("submit", guarded(async (e) => {
    e.preventDefault();
    const scores = {};
    for (const [k, input] of Object.entries(inputs)) scores[k] = Number(input.value);
    const res = await api("POST", "/applications/" + encodeURIComponent(a.id) + "/scores", { body: { scores } });
    setStatus("Scores signed and submitted. Weighted total " + res.weighted_total + ".", "ok");
    await loadList();
    await open(a.id);
  }, report));
  panel.append(form);
  box.append(panel);
}

try {
  await loadList();
} catch (err) {
  report(err);
}
