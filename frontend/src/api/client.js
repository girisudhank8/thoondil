// Fetch wrappers for the backend. Paths are relative, so Vite's dev proxy
// (vite.config.js) sends them to the backend on port 8765.

async function request(path, method = "GET", body = undefined) {
  const resp = await fetch(path, body === undefined ? { method } : {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  if (!resp.ok) {
    const { detail } = await resp.json().catch(() => ({}));
    const message = typeof detail === "string" ? detail : `the server answered ${resp.status}`;
    throw Object.assign(new Error(message), { status: resp.status });
  }
  return resp.status === 204 ? null : resp.json();
}

export const getMeta = () => request("/api/meta");
export const getSession = () => request("/api/dashboard/session");
export const signIn = (officer_id, access_code) =>
  request("/api/dashboard/session", "POST", { officer_id, access_code });
export const signOut = () => request("/api/dashboard/session", "DELETE");
export const getDashboard = () => request("/api/dashboard");
export const decideMatch = (hitId, decision) =>
  request(`/api/dashboard/matches/${encodeURIComponent(hitId)}/decision`, "POST", { decision });
export const controlEngagement = (id, body) =>
  request(`/api/engagements/${encodeURIComponent(id)}/control`, "POST", body);
