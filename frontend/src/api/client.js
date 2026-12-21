// Fetch wrappers for the backend. Paths are relative, so Vite's dev proxy
// (vite.config.js) sends them to the backend on port 8765.

async function getJson(path) {
  const resp = await fetch(path);
  if (!resp.ok) throw new Error(`${path} failed (${resp.status})`);
  return resp.json();
}

export const listEngagements = () => getJson("/api/engagements");
export const listConversations = () => getJson("/api/conversations");
export const getTranscript = (conversationId) =>
  getJson(`/api/conversations/${encodeURIComponent(conversationId)}/transcript`);
export const getCaseNotes = (conversationId) =>
  getJson(`/api/conversations/${encodeURIComponent(conversationId)}/context`);
