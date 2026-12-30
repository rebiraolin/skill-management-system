import { supabase } from "../lib/supabaseClient";

const API_BASE = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/+$/, "");

/* Refreshes are deduped: a burst of admin requests racing one expiring
   token must trigger a single refresh, not ten. */
let inflightRefresh = null;

function refreshAccessToken() {
  if (!supabase) return Promise.resolve(null);
  if (!inflightRefresh) {
    inflightRefresh = supabase.auth
      .refreshSession()
      .then(({ data }) => data?.session?.access_token || null)
      .catch(() => null)
      .finally(() => {
        inflightRefresh = null;
      });
  }
  return inflightRefresh;
}

/* Access tokens last an hour and callers hand us a token captured at render
   time - a long-lived tab would keep sending the stale one. Read the session
   here (and refresh it while it is still valid but about to expire) so every
   request goes out with a token that will actually be accepted. The caller's
   token is only a fallback: signed out, or supabase not configured. */
async function resolveToken(explicit) {
  if (!supabase) return explicit;
  try {
    const { data } = await supabase.auth.getSession();
    const session = data?.session;
    if (!session?.access_token) return explicit;
    const expiresAt = (session.expires_at || 0) * 1000;
    if (expiresAt && expiresAt - Date.now() < 60_000) {
      return (await refreshAccessToken()) || session.access_token;
    }
    return session.access_token;
  } catch {
    return explicit;
  }
}

function withAuth(init, token) {
  const headers = { ...(init.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  return { ...init, headers };
}

/* One request, plus exactly one forced-refresh retry on 401: a token that
   expired between resolve and send (or a rotated one from another tab) gets
   one chance before the error reaches the caller. */
async function request(url, init, accessToken) {
  const token = await resolveToken(accessToken);
  let res = await fetch(url, withAuth(init, token));
  if (res.status === 401 && supabase) {
    const refreshed = await refreshAccessToken();
    if (refreshed && refreshed !== token) {
      res = await fetch(url, withAuth(init, refreshed));
    }
  }
  return res;
}

/** A 403 from an admin endpoint means the session on the wire is not an
    admin (stale React state vs the stored session, or a second account in
    another tab). Tell the app to re-sync instead of failing silently.
    Both wordings exist in the backend (require_admin and the inline
    checks), and matching only the first one made this never fire. */
function isRoleMismatch(res, detail) {
  return (
    res.status === 403 &&
    (detail === "Checking administrator access..." ||
      detail === "Administrator access required")
  );
}

function emitRoleMismatch(detail) {
  if (typeof window === "undefined") return;
  window.dispatchEvent(
    new CustomEvent("skillgraph:role-mismatch", { detail: { message: detail } }),
  );
}

/* Extract a human-readable message from any FastAPI error shape: string
   detail, validation arrays, or arbitrary bodies. Never "[object Object]". */
async function toErrorMessage(res) {
  const data = await res.json().catch(() => null);
  if (data) {
    if (typeof data.detail === "string") {
      if (isRoleMismatch(res, data.detail)) emitRoleMismatch(data.detail);
      return data.detail;
    }
    if (Array.isArray(data.detail)) {
      const parts = data.detail.map((item) => {
        const where = (item.loc || []).slice(1).join(".");
        return where ? `${where}: ${item.msg}` : item.msg;
      });
      if (parts.length) return parts.join("; ");
    }
    if (typeof data.message === "string") return data.message;
  }
  return `Request failed (${res.status} ${res.statusText})`;
}

export async function apiGet(endpoint, { accessToken, signal } = {}) {
  const res = await request(`${API_BASE}${endpoint}`, { signal }, accessToken);
  if (!res.ok) throw new Error(await toErrorMessage(res));
  return res.json();
}

/* Binary GET (auth'd): used to open role JD PDFs in a new tab. */
export async function apiGetBlob(endpoint, { accessToken, signal } = {}) {
  const res = await request(`${API_BASE}${endpoint}`, { signal }, accessToken);
  if (!res.ok) throw new Error(await toErrorMessage(res));
  return res.blob();
}

export async function apiPost(endpoint, body, { accessToken, signal } = {}) {
  const res = await request(
    `${API_BASE}${endpoint}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    },
    accessToken,
  );
  if (!res.ok) throw new Error(await toErrorMessage(res));
  return res.json();
}

export async function apiDelete(endpoint, { accessToken, signal } = {}) {
  const res = await request(
    `${API_BASE}${endpoint}`,
    { method: "DELETE", signal },
    accessToken,
  );
  if (!res.ok) throw new Error(await toErrorMessage(res));
  return res.json();
}

/* Multipart POST. The token is resolved the same way as every other call;
   callers may still pass one explicitly, but the current session is what
   actually goes on the wire. */
export async function apiPostForm(
  endpoint,
  formData,
  { accessToken, signal } = {},
) {
  const res = await request(
    `${API_BASE}${endpoint}`,
    { method: "POST", body: formData, signal }, // browser sets Content-Type
    accessToken,
  );
  if (!res.ok) throw new Error(await toErrorMessage(res));
  return res.json();
}
