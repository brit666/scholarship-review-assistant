import { api, pollJob } from "./api.js";
import { renderTopbar, report, requireRole } from "./auth.js";
import { $, button, clear, field, guarded, h, renderValue, setStatus, shortId, table } from "./dom.js";
import { documentsPanel } from "./documents.js";

requireRole("committee");
renderTopbar("Committee");

let scholarships = [];
let current = null; // the selected scholarship object

const EXAMPLE_RULES = {
  allocation_policy: "stop_at_first_unfit",
  cap_per_award: "25000.00",
  rules: [
    { id: "gpa_min", type: "min", field: "gpa", value: 3.5, message: "GPA must be at least 3.5" },
    { id: "doc_transcript", type: "required_document", document: "transcript", message: "Transcript required" },
  ],
};
// Descriptions and bands below are EXAMPLE WORDING. A real committee must replace them.
const EXAMPLE_RUBRIC = {
  version: "rubric-placeholder-1",
  disagreement_threshold: 2.0,
  criteria: [
    {
      id: "academic", min: 0, max: 10, weight: 0.4,
      description: "EXAMPLE WORDING, REPLACE: academic record and achievement.",
      bands: [
        { from: 0, to: 3, text: "Weak academic record, below the applicant pool" },
        { from: 4, to: 6, text: "Average academic record, middle of the applicant pool" },
        { from: 7, to: 10, text: "Strong academic record, top of the applicant pool" },
      ],
    },
    {
      id: "need", min: 0, max: 10, weight: 0.4,
      description: "EXAMPLE WORDING, REPLACE: documented financial need.",
      bands: [
        { from: 0, to: 3, text: "Little or no evident financial need" },
        { from: 4, to: 6, text: "Some financial need, partly documented" },
        { from: 7, to: 10, text: "Clear, well-documented financial need" },
      ],
    },
    {
      id: "statement", min: 0, max: 10, weight: 0.2,
      description: "EXAMPLE WORDING, REPLACE: quality of the personal statement.",
      bands: [
        { from: 0, to: 3, text: "Vague, unsupported or off-topic" },
        { from: 4, to: 6, text: "Partly specific, some arguments unsupported" },
        { from: 7, to: 10, text: "Specific, credible, well argued" },
      ],
    },
  ],
};
$("s-rules").value = JSON.stringify(EXAMPLE_RULES, null, 2);
$("s-rubric").value = JSON.stringify(EXAMPLE_RUBRIC, null, 2);

const jobLine = (text) => { $("job-line").textContent = text || ""; };

async function watchJob(jobId, label) {
  const job = await pollJob(jobId, (j) => jobLine(label + ": " + j.state + " (" + j.progress + "%)"));
  if (job.state === "failed") {
    setStatus(label + " failed: " + (job.error_code || "unknown error"), "error");
  } else {
    setStatus(label + " finished.", "ok");
  }
  return job;
}

// ---------- scholarships ----------
async function loadScholarships(selectId) {
  scholarships = await api("GET", "/scholarships");
  const sel = $("scholarship-select");
  clear(sel);
  for (const s of scholarships) sel.append(h("option", { value: s.id, text: s.name + " (" + s.rule_version + ")" }));
  if (scholarships.length === 0) {
    current = null;
    $("scholarship-info").replaceChildren(h("p", { class: "muted", text: "No scholarships yet. Set one up below." }));
    return;
  }
  if (selectId) sel.value = selectId;
  await selectScholarship(sel.value);
}

async function selectScholarship(id) {
  current = scholarships.find((s) => s.id === id) || null;
  if (!current) return;
  current = await api("GET", "/scholarships/" + encodeURIComponent(id)); // fresh status/version
  $("scholarship-info").replaceChildren(h("p", {}, "Budget ", h("strong", { text: current.budget }), " | status ", h("span", { class: "badge", text: current.status }),
    " | allocation policy ", current.rules.allocation_policy || "stop_at_first_unfit", " | ID ", h("code", { text: current.id })));
  await Promise.all([loadApps(), loadComparison(), loadPlans(), loadAppeals()]);
}

$("scholarship-select").addEventListener("change", guarded((e) => selectScholarship(e.target.value), report));

$("scholarship-form").addEventListener("submit", guarded(async (e) => {
  e.preventDefault();
  let rules, rubric;
  try {
    rules = JSON.parse($("s-rules").value);
    rubric = JSON.parse($("s-rubric").value);
  } catch {
    return setStatus("The rules or rubric are not valid JSON.", "error");
  }
  const body = {
    name: $("s-name").value.trim(), rule_version: $("s-version").value.trim(), budget: $("s-budget").value.trim(),
    rules, rubric, mask_fields: $("s-mask").value.split(",").map((x) => x.trim()).filter(Boolean),
  };
  const created = await api("POST", "/scholarships", { body });
  setStatus("Scholarship created.", "ok");
  await loadScholarships(created.id);
}, report));

// ---------- applications ----------
async function loadApps() {
  const apps = await api("GET", "/applications?scholarship_id=" + encodeURIComponent(current.id));
  const box = $("apps");
  clear(box);
  if (apps.length === 0) {
    box.append(h("p", { class: "muted", text: "No applications yet." }));
    return;
  }
  box.append(h("div", { class: "table-wrap" }, table(
    ["Application", "Status", "Version", "Requested", "Actions"],
    apps.map((a) => [shortId(a.id), h("span", { class: "badge", text: a.status }), String(a.version), a.requested_amount, actions(a)]),
  )));
}

function actions(a) {
  const row = h("div", { class: "row" }, button("View", guarded(() => viewApp(a.id), report), "secondary"));
  if (a.status === "submitted") {
    row.append(button("Run eligibility check", guarded(async () => {
      const r = await api("POST", "/p40/eligibility-checks", { body: { application_id: a.id, rule_version: current.rule_version }, headers: { "Idempotency-Key": crypto.randomUUID() } });
      await watchJob(r.check_id, "Eligibility check");
      await loadApps();
    }, report)));
  }
  if (a.status === "eligible") {
    row.append(button("Assign reviewers", guarded(async () => {
      const r = await api("POST", "/applications/" + encodeURIComponent(a.id) + "/assign-reviewers");
      setStatus("Assigned " + r.assignments.length + " reviewers.", "ok");
      await loadApps();
    }, report)));
  }
  return row;
}

async function viewApp(id) {
  const a = await api("GET", "/applications/" + encodeURIComponent(id));
  const box = $("app-detail");
  clear(box);
  const reason = h("input", { id: "decision-reason", maxlength: 2000 });
  const panel = h("section", { class: "panel", "aria-label": "Application detail" },
    h("h3", { text: "Application " + shortId(a.id) + " (version " + a.version + ")" }),
    h("p", {}, "Status ", h("span", { class: "badge", text: a.status })),
    a.eligibility_result ? h("p", { text: "Eligibility: " + (a.eligibility_result.passed ? "passed" : "failed: " + a.eligibility_result.reasons.map((r) => r.message).join("; ")) }) : null,
    h("p", { text: "Assigned reviewers: " + (a.assignments.length ? a.assignments.map((x) => shortId(x.reviewer_id) + " (" + x.status + ")").join(", ") : "none") }),
    a.decision ? h("p", { text: "Decision: " + a.decision.decision + " - " + a.decision.reason }) : null,
    h("h4", { text: "Evidence" }), renderValue(a.evidence));
  panel.append(await documentsPanel(a.id, { appStatus: a.status }));
  if (a.status === "proposed" || a.status === "appealed") {
    panel.append(field("Reason for the decision", reason),
      h("div", { class: "row" },
        button("Approve", guarded(() => decide(a, "approve", reason.value), report)),
        button("Reject", guarded(() => decide(a, "reject", reason.value), report), "danger")));
  }
  const advisory = h("section", { class: "panel advisory", "aria-label": "Advisory suggestions" }, h("h3", { text: "suggestions (never used for any decision)" }));
  panel.append(advisory);
  box.append(panel);
  const sug = await api("GET", "/applications/" + encodeURIComponent(id) + "/suggestions");
  advisory.append(sug.suggestions.length === 0
    ? h("p", { class: "muted", text: "No suggestions available. Review manually." })
    : table(["Category", "Priority", "Confidence", "Status"], sug.suggestions.map((s) => [s.category, s.priority, s.confidence ?? "-", s.status])));
}

async function decide(app, decision, reason) {
  if (!reason.trim()) return setStatus("Please give a reason for the decision.", "error");
  const r = await api("POST", "/reviews", { body: { resource_id: app.id, expected_version: app.version, decision, reason: reason.trim() } });
  setStatus("Decision signed and recorded (version " + r.approved_version + ").", "ok");
  $("app-detail").replaceChildren();
  await Promise.all([loadApps(), loadPlans(), loadAppeals()]);
}

// ---------- comparison ----------
async function loadComparison() {
  const rows = await api("GET", "/scholarships/" + encodeURIComponent(current.id) + "/score-comparison");
  const box = $("comparison");
  clear(box);
  if (rows.length === 0) {
    box.append(h("p", { class: "muted", text: "No scores submitted yet." }));
    return;
  }
  box.append(h("div", { class: "table-wrap" }, table(
    ["Application", "Status", "Reviewer totals", "Mean", "Spread", "Per-criterion spread", "Disagreement"],
    rows.map((r) => [shortId(r.application_id), r.status, r.reviews.map((x) => x.weighted_total).join(" / "), r.mean_weighted_total, r.spread,
      Object.entries(r.per_criterion_spread).map(([k, v]) => k + ": " + v).join(", "),
      r.disagreement_flag ? h("span", { class: "flag", text: "FLAGGED" }) : "within threshold"]),
  )));
}

// ---------- plans ----------
async function loadPlans() {
  const plans = await api("GET", "/scholarships/" + encodeURIComponent(current.id) + "/award-plans");
  const box = $("plans");
  clear(box);
  if (plans.length === 0) {
    box.append(h("p", { class: "muted", text: "No award plan yet." }));
    return;
  }
  for (const p of plans) {
    const panel = h("section", { class: "panel", "aria-label": "Award plan" },
      h("h3", { text: "Plan " + shortId(p.id) + " (" + p.kind + ", version " + p.version + ")" }),
      h("p", {}, "Status ", h("span", { class: "badge", text: p.status }), " | total " + p.total + " of budget " + current.budget + " | rule " + p.rule_version + " | " + p.policy_version),
      h("div", { class: "table-wrap" }, table(
        ["Rank", "Application", "Score", "Amount", "Outcome", "Budget before"],
        p.items.map((i) => [String(i.rank ?? "-"), shortId(i.application_id), String(i.score ?? "-"), i.amount, i.outcome || i.basis || "-", i.remaining_budget_before ?? "-"]),
      )));
    if (p.status === "proposed") {
      panel.append(button("Approve this plan", guarded(async () => {
        const r = await api("POST", "/award-plans/" + encodeURIComponent(p.id) + "/approve", { body: { expected_version: p.version } });
        setStatus("Plan approved; " + r.decision_ids.length + " decisions signed.", "ok");
        await selectScholarship(current.id);
      }, report)));
    }
    box.append(panel);
  }
}

$("make-plan").addEventListener("click", guarded(async () => {
  const snap = await api("POST", "/scholarships/" + encodeURIComponent(current.id) + "/scores-snapshots");
  const plan = await api("POST", "/p40/award-plans", { body: { scholarship_id: current.id, reviewed_scores_snapshot: snap.snapshot_id }, headers: { "Idempotency-Key": crypto.randomUUID() } });
  await watchJob(plan.job_id, "Award plan");
  await selectScholarship(current.id);
}, report));

$("publish").addEventListener("click", guarded(async () => {
  const r = await api("POST", "/scholarships/" + encodeURIComponent(current.id) + "/publish");
  setStatus("Published " + r.published + " award(s). Public list: public.html?s=" + current.id, "ok");
  await loadApps();
}, report));

// ---------- appeals ----------
async function loadAppeals() {
  const list = await api("GET", "/appeals");
  const box = $("appeals");
  clear(box);
  if (list.length === 0) {
    box.append(h("p", { class: "muted", text: "No appeals." }));
    return;
  }
  for (const a of list) {
    const reason = h("input", { maxlength: 2000, "aria-label": "Reason for the appeal decision" });
    const panel = h("section", { class: "panel" },
      h("h3", { text: "Appeal for application " + shortId(a.application_id) }),
      h("p", {}, "Application status ", h("span", { class: "badge", text: a.application_status })),
      renderValue(a.evidence));
    if (a.application_status === "appealed") {
      const app = { id: a.application_id, version: a.application_version };
      panel.append(field("Reason", reason), h("div", { class: "row" },
        button("Uphold appeal (approve)", guarded(() => decide(app, "approve", reason.value), report)),
        button("Deny appeal", guarded(() => decide(app, "reject", reason.value), report), "danger")));
    }
    box.append(panel);
  }
}

try {
  await loadScholarships();
} catch (err) {
  report(err);
}
