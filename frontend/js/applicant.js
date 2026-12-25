import { api } from "./api.js";
import { renderTopbar, report, requireRole } from "./auth.js";
import { $, button, clear, guarded, h, renderValue, setStatus, shortId, table } from "./dom.js";
import { documentsPanel } from "./documents.js";

requireRole("applicant");
renderTopbar("Applicant");

const num = (v) => (v.trim() === "" ? undefined : Number(v));

async function loadScholarships() {
  const list = await api("GET", "/scholarships");
  const sel = $("scholarship");
  clear(sel);
  for (const s of list) sel.append(h("option", { value: s.id, text: s.name + " (" + s.rule_version + ")" }));
  if (list.length === 0) sel.append(h("option", { value: "", text: "No scholarships are open" }));
}

async function loadMine() {
  const apps = await api("GET", "/applications");
  const box = $("mine");
  clear(box);
  if (apps.length === 0) {
    box.append(h("p", { class: "muted", text: "You have not applied yet." }));
    return;
  }
  box.append(
    h("div", { class: "table-wrap" }, table(
      ["Application", "Status", "Requested", ""],
      apps.map((a) => [shortId(a.id), h("span", { class: "badge", text: a.status }), a.requested_amount,
        button("Open", guarded(() => openApplication(a.id), report), "secondary")]),
    )),
  );
}

async function openApplication(id) {
  const a = await api("GET", "/applications/" + encodeURIComponent(id));
  const box = $("detail");
  clear(box);
  const panel = h("section", { class: "panel", "aria-label": "Application detail" },
    h("h2", { text: "Application " + shortId(a.id) }),
    h("p", {}, "Status: ", h("span", { class: "badge", text: a.status })));
  if (a.eligibility_result) {
    panel.append(h("h3", { text: "Eligibility check" }),
      h("p", { text: a.eligibility_result.passed ? "Passed" : "Did not pass" }),
      h("ul", {}, a.eligibility_result.reasons.map((r) => h("li", { text: r.message }))));
  }
  if (a.decision) {
    panel.append(h("h3", { text: "Decision" }), h("p", { text: a.decision.decision === "approve" ? "Approved" : "Not approved" }),
      h("p", {}, "Reason: ", a.decision.reason));
  }
  panel.append(h("h3", { text: "What you submitted" }), renderValue(a.evidence));
  panel.append(await documentsPanel(a.id, { canUpload: true, appStatus: a.status }));
  if (a.status === "rejected") {
    const note = h("textarea", { id: "appeal-note", maxlength: 3000 });
    panel.append(
      h("h3", { text: "Appeal this decision" }),
      h("p", { class: "muted", text: "You may open one appeal. Describe why the decision should be reviewed." }),
      h("div", { class: "field" }, h("label", { for: "appeal-note", text: "Your appeal" }), note),
      button("Open appeal", guarded(async () => {
        if (!note.value.trim()) return setStatus("Please write your appeal first.", "error");
        await api("POST", "/applications/" + encodeURIComponent(a.id) + "/appeals", { body: { expected_version: a.version, evidence: { note: note.value.trim() } } });
        setStatus("Appeal opened.", "ok");
        await loadMine();
        await openApplication(a.id);
      }, report)),
    );
  }
  if (a.appeal_status) panel.append(h("p", { text: "Appeal: " + a.appeal_status }));
  box.append(panel);
}

$("apply-form").addEventListener("submit", guarded(async (e) => {
  e.preventDefault();
  const evidence = {};
  const set = (k, v) => { if (v !== undefined && v !== "") evidence[k] = v; };
  set("name", $("ev-name").value.trim());
  set("email", $("ev-email").value.trim());
  set("phone", $("ev-phone").value.trim());
  set("national_id", $("ev-nid").value.trim());
  set("institution", $("ev-institution").value.trim());
  set("program", $("ev-program").value.trim());
  set("district", $("ev-district").value.trim());
  set("gpa", num($("ev-gpa").value));
  set("family_income", num($("ev-income").value));
  set("submitted_on", $("ev-date").value);
  set("statement", $("ev-statement").value.trim());
  evidence.documents = [...document.querySelectorAll("input[name=doc]:checked")].map((c) => c.value);
  const res = await api("POST", "/applications", { body: { scholarship_id: $("scholarship").value, requested_amount: $("requested").value, evidence } });
  setStatus("Application submitted.", "ok");
  e.target.reset();
  await loadMine();
  await openApplication(res.id);
}, report));

try {
  await Promise.all([loadScholarships(), loadMine()]);
} catch (err) {
  report(err);
}
