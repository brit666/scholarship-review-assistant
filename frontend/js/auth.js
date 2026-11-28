import { api, clearSession, describe, getSession, setSession } from "./api.js";
import { $, clear, h, setStatus } from "./dom.js";

export const HOME = { applicant: "applicant.html", reviewer: "reviewer.html", committee: "committee.html", admin: "admin.html" };

// Redirect to the login page unless a session with an allowed role exists.
export function requireRole(...roles) {
  const s = getSession();
  if (!s || !roles.includes(s.role)) {
    location.href = "index.html";
    throw new Error("redirecting");
  }
  return s;
}

export async function login(email, password) {
  const res = await api("POST", "/auth/login", { body: { email, password }, auth: false });
  setSession({ token: res.token, role: res.role, expires_at: res.expires_at, email });
  location.href = HOME[res.role] || "index.html";
}

export async function logout() {
  try {
    await api("POST", "/auth/logout");
  } catch {
    // the token may already be invalid; the local session is cleared either way
  }
  clearSession();
  location.href = "index.html";
}

// Shared page header: who is signed in, the language-neutral title, and a logout button.
export function renderTopbar(title) {
  const s = getSession();
  const bar = $("topbar");
  clear(bar);
  bar.append(
    h("strong", { text: title }),
    h("span", { class: "muted", text: s ? s.email + " (" + s.role + ")" : "" }),
    h("a", { href: "public.html", text: "Public award list" }),
    s ? h("button", { type: "button", text: "Log out", onclick: logout }) : null,
  );
}

export function report(err) {
  setStatus(describe(err), "error");
}
