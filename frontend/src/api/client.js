// Fetch wrappers for the backend. Paths are relative, so Vite's dev proxy
// (vite.config.js) sends them to the backend on port 8765.

async function send(path, options) {
  const resp = await fetch(path, options);
  if (!resp.ok) {
    const { detail } = await resp.json().catch(() => ({}));
    const message = typeof detail === "string" ? detail : `the server answered ${resp.status}`;
    throw Object.assign(new Error(message), { status: resp.status });
  }
  return resp;
}

async function request(path, method = "GET", body = undefined) {
  const resp = await send(path, body === undefined ? { method } : {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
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
export const getPacks = () => request("/api/dashboard/evidence");
export async function createPack(conversationId) {
  const resp = await send(`/api/dashboard/evidence/conversations/${encodeURIComponent(conversationId)}`, { method: "POST" });
  const [, name] = /filename="([^"]+)"/.exec(resp.headers.get("Content-Disposition") || "") || [];
  return { blob: await resp.blob(), name: name || "evidence.zip" };
}
export const checkPack = async (file) =>
  (await send("/api/dashboard/evidence/check", { method: "POST", headers: { "Content-Type": "application/zip" }, body: file })).json();
export const getWarnings = () => request("/api/dashboard/warnings");
export const approveWarning = (warning) => request("/api/dashboard/warnings", "POST", warning);
export const voiceUrl = (conversationId, sha) => `/api/conversations/${encodeURIComponent(conversationId)}/voice/${sha}`;
export const getRoles = () => request("/api/dashboard/roles");
export const getTraining = () => request("/api/dashboard/training");
export const sendTraining = (chat) => request("/api/dashboard/training", "POST", chat);
export const controlEngagement = (id, body) =>
  request(`/api/engagements/${encodeURIComponent(id)}/control`, "POST", body);
