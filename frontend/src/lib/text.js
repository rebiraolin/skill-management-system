/* Model-output text cleanup, client side.

   The backend unwraps `{"text": "..."}` blobs before storing them, but
   roles, drafts and previews written earlier still carry the raw JSON -
   showing it in a role name or an evidence note reads like a bug report. */

const TERMINATED_TEXT = /"text"\s*:\s*"((?:[^"\\]|\\.)*)"/;
const OPEN_TEXT = /"text"\s*:\s*"([\s\S]*)$/;

function unescapeJsonString(raw) {
  try {
    return JSON.parse(`"${raw}"`);
  } catch {
    return raw.replace(/\\n/g, "\n").replace(/\\t/g, "\t").replace(/\\"/g, '"');
  }
}

function fromBlob(trimmed) {
  // Whole object (the common case).
  if (trimmed.startsWith("{") || trimmed.startsWith("[")) {
    try {
      const parsed = JSON.parse(trimmed);
      if (parsed && typeof parsed === "object") {
        if (typeof parsed.text === "string") return parsed.text;
        if (Array.isArray(parsed)) return parsed.map(plainText).join(" ");
      }
    } catch {
      // Truncated or malformed: fall through to the pattern matchers.
    }
  }
  const terminated = TERMINATED_TEXT.exec(trimmed);
  if (terminated) return unescapeJsonString(terminated[1]);
  const opened = OPEN_TEXT.exec(trimmed);
  if (opened) return unescapeJsonString(opened[1]);
  return null;
}

export function plainText(value) {
  if (value == null) return "";
  if (typeof value !== "string") return String(value);
  const trimmed = value.trim();
  if (!trimmed.includes("{")) return value;
  const unwrapped = fromBlob(trimmed);
  if (unwrapped != null && unwrapped.trim()) return unwrapped.trim();
  return value;
}

/** Role rows read from the database may carry a blob name written by an
    old parse; clean it once at the load so every screen shows the title. */
export function cleanRole(role) {
  return role ? { ...role, name: plainText(role.name) } : role;
}
