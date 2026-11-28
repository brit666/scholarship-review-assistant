import { api, getSession } from "./api.js";
import { HOME, login, report } from "./auth.js";
import { $, setStatus } from "./dom.js";

const existing = getSession();
if (existing && HOME[existing.role]) location.href = HOME[existing.role];

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  setStatus("Signing in...");
  try {
    await login($("login-email").value.trim(), $("login-password").value);
  } catch (err) {
    report(err);
  }
});

$("register-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const email = $("reg-email").value.trim();
  const password = $("reg-password").value;
  setStatus("Creating account...");
  try {
    await api("POST", "/auth/register", { body: { email, password }, auth: false });
    await login(email, password);
  } catch (err) {
    report(err);
  }
});
