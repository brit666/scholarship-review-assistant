import { api } from "./api.js";
import { renderTopbar, report, requireRole } from "./auth.js";
import { $, clear, guarded, h, setStatus, shortId, table } from "./dom.js";

requireRole("admin");
renderTopbar("Admin");

async function loadUsers() {
  const users = await api("GET", "/users");
  const box = $("users");
  clear(box);
  box.append(h("div", { class: "table-wrap" }, table(["Email", "Role", "Active"], users.map((u) => [u.email, u.role, u.active ? "yes" : "no"]))));
  const sel = $("c-reviewer");
  clear(sel);
  for (const u of users.filter((x) => x.role === "reviewer")) sel.append(h("option", { value: u.id, text: u.email }));
}

async function loadConflicts() {
  const list = await api("GET", "/conflicts");
  const box = $("conflicts");
  clear(box);
  if (list.length === 0) {
    box.append(h("p", { class: "muted", text: "No conflicts declared." }));
    return;
  }
  box.append(h("div", { class: "table-wrap" }, table(
    ["Reviewer", "Application", "Applicant ref", "Reason"],
    list.map((c) => [shortId(c.reviewer_id), c.application_id ? shortId(c.application_id) : "-", c.applicant_ref || "-", c.reason]),
  )));
}

$("user-form").addEventListener("submit", guarded(async (e) => {
  e.preventDefault();
  await api("POST", "/users", { body: { email: $("u-email").value.trim(), password: $("u-password").value, role: $("u-role").value } });
  setStatus("User created.", "ok");
  e.target.reset();
  await loadUsers();
}, report));

$("conflict-form").addEventListener("submit", guarded(async (e) => {
  e.preventDefault();
  const body = { reviewer_id: $("c-reviewer").value, reason: $("c-reason").value.trim() };
  if ($("c-app").value.trim()) body.application_id = $("c-app").value.trim();
  if ($("c-ref").value.trim()) body.applicant_ref = $("c-ref").value.trim();
  await api("POST", "/conflicts", { body });
  setStatus("Conflict declared.", "ok");
  e.target.reset();
  await loadConflicts();
}, report));

try {
  await Promise.all([loadUsers(), loadConflicts()]);
} catch (err) {
  report(err);
}
