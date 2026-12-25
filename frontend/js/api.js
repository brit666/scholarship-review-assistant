// All backend calls go through here. The only place the API address is read is config.js (window.APP_CONFIG).
const BASE = String((window.APP_CONFIG || {}).API_BASE_URL || "").replace(/\/+$/, "") + "/api/v1";
const SESSION_KEY = "sra_session";

export function getSession() {
  try {
    return JSON.parse(sessionStorage.getItem(SESSION_KEY));
  } catch {
    return null;
  }
}
export function setSession(session) {
  sessionStorage.setItem(SESSION_KEY, JSON.stringify(session));
}
export function clearSession() {
  sessionStorage.removeItem(SESSION_KEY);
}

export class ApiError extends Error {
  constructor(status, body) {
    super((body && body.message) || "Request failed");
    this.status = status;
    this.body = body || {};
  }
}

// Turn any error into one plain sentence for the status line. Never HTML.
export function describe(err) {
  if (!(err instanceof ApiError)) return "Something went wrong: " + (err && err.message ? err.message : String(err));
  const b = err.body;
  if (err.status === 0) return b.message;
  if (err.status === 409 && b.current_version !== undefined) {
    return "This record changed since you loaded it. Reload and try again (current version " + b.current_version + ").";
  }
  if (err.status === 409 && Array.isArray(b.blockers)) return "Not possible: " + b.blockers.join("; ");
  if (err.status === 422) {
    if (Array.isArray(b.detail)) return "Invalid input: " + b.detail.map((d) => (d.loc || []).slice(1).join(".") + " " + d.msg).join("; ");
    return "Invalid input: " + (b.message || "check the form");
  }
  if (err.status === 403) return "You are not allowed to do that.";
  if (err.status === 404) return "Not found.";
  return b.message || "Request failed (" + err.status + ").";
}

export async function api(method, path, { body, headers = {}, auth = true } = {}) {
  const h = { ...headers };
  // FormData (file uploads) keeps the browser's own multipart Content-Type; everything else is JSON.
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  if (body !== undefined && !isForm) h["Content-Type"] = "application/json";
  const session = getSession();
  if (auth && session) h["Authorization"] = "Bearer " + session.token;
  let res;
  try {
    let payload;
    if (body !== undefined) payload = isForm ? body : JSON.stringify(body);
    res = await fetch(BASE + path, { method, headers: h, body: payload });
  } catch {
    throw new ApiError(0, { message: "Cannot reach the server. Check your connection and the API address in config.js." });
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    data = null;
  }
  if (res.status === 401 && auth) {
    clearSession();
    location.href = "index.html";
    throw new ApiError(401, data || {});
  }
  if (!res.ok) throw new ApiError(res.status, data || {});
  return data;
}

// Long-running actions answer 202 + a job id; poll GET /jobs/{id} until it ends.
export async function pollJob(jobId, onUpdate, { intervalMs = 1000, maxTries = 120 } = {}) {
  for (let i = 0; i < maxTries; i++) {
    const job = await api("GET", "/jobs/" + encodeURIComponent(jobId));
    if (onUpdate) onUpdate(job);
    if (job.state === "succeeded" || job.state === "failed") return job;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  throw new Error("The job is still running. Check again later.");
}

// Downloads need the Authorization header, so a plain link cannot be used: fetch, make a blob, click an object URL.
export async function downloadJson(path, filename) {
  const data = await api("GET", path);
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}
