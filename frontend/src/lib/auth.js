/* Shared auth helpers: friendly error text, email-verification checks,
   and the email-link landing URL. Pure functions so they stay unit
   testable under node --test (see auth.test.js). */

/* Matches Supabase's per-email resend throttle, e.g. "For security
   purposes, you can only request this after 59 seconds." The original email
   WAS sent, so the UI treats this as a cooldown notice, not an error. */
export const RATE_LIMIT_WAIT_RE =
  /only request this after (?:\d+|[\d,]+) seconds?/i;

/* Seconds remaining in Supabase's resend throttle, parsed from its error
   message. 0 when the message doesn't carry a number. */
export function parseResendWaitSeconds(message) {
  const match = /only request this after ([\d,]+) seconds?/i.exec(
    String(message || ""),
  );
  if (!match) return 0;
  const value = Number.parseInt(match[1].replace(/,/g, ""), 10);
  return Number.isFinite(value) && value > 0 ? value : 0;
}

const MODE_PREFIX = {
  login: "Unable to log in: ",
  signup: "Unable to sign up: ",
  forgot: "Unable to send reset link: ",
  reset: "Unable to update password: ",
  resend: "Unable to resend verification email: ",
  verify: "Unable to verify your email: ",
};

export function friendlyAuthError(error, mode) {
  const message = error?.message || "Authentication failed. Please try again.";
  const normalized = message.toLowerCase();

  if (normalized.includes("invalid login credentials")) {
    return "Invalid email or password.";
  }
  if (
    normalized.includes("user already registered") ||
    normalized.includes("already been registered")
  ) {
    return "An account with this email already exists. Try logging in instead.";
  }
  if (
    normalized.includes("email not confirmed") ||
    normalized.includes("email_not_confirmed")
  ) {
    return "Please verify your email before logging in. Check your inbox for the verification link.";
  }
  if (
    normalized.includes("already confirmed") ||
    normalized.includes("already been confirmed")
  ) {
    return "This email is already verified. You can log in.";
  }
  if (
    normalized.includes("expired") ||
    normalized.includes("invalid") ||
    normalized.includes("token")
  ) {
    return "This link is invalid or has expired. Request a new one and try again.";
  }
  // Supabase's per-email resend throttle. The FIRST email was still sent
  // and is valid, so this must read as guidance, not as a failure.
  if (RATE_LIMIT_WAIT_RE.test(message)) {
    const seconds = parseResendWaitSeconds(message);
    return seconds
      ? `A verification email was already sent and is still valid. You can request another in ${seconds}s.`
      : "A verification email was already sent and is still valid. Wait a minute before requesting another.";
  }
  if (
    normalized.includes("rate limit") ||
    normalized.includes("too many requests") ||
    normalized.includes("only request this once") ||
    normalized.includes("try again later") ||
    normalized.includes("after a minute") ||
    normalized.includes("email rate limit exceeded")
  ) {
    return "Too many attempts. Please wait a minute and try again.";
  }
  if (normalized.includes("password") && normalized.includes("characters")) {
    return "Your password does not meet the minimum length requirement.";
  }
  if (
    normalized.includes("weak password") ||
    normalized.includes("password is too weak") ||
    normalized.includes("password should be")
  ) {
    return "Please choose a stronger password (at least 6 characters).";
  }
  return `${MODE_PREFIX[mode] || "Authentication failed: "}${message}`;
}

/* True when a Supabase error means "this account exists but its email
   address has not been verified yet". */
export function isUnconfirmedError(error) {
  const normalized = (error?.message || "").toLowerCase();
  return (
    normalized.includes("email not confirmed") ||
    normalized.includes("email_not_confirmed")
  );
}

/* True when the user object shows an unverified email. Fail-open: when
   the confirmation fields are absent entirely (unknown shape), treat the
   account as confirmed so a SDK change can never lock everybody out. */
export function isEmailUnconfirmed(user) {
  if (!user) return true;
  // NB: explicit key check, `??` would mistake a null timestamp
  // (the standard "not confirmed" shape) for a missing field.
  const stamp =
    user.email_confirmed_at !== undefined
      ? user.email_confirmed_at
      : user.confirmed_at;
  if (stamp === undefined) return false;
  return !stamp;
}

/* Landing URL for Supabase email links (signup confirmation + password
   recovery). Must be allowlisted in Supabase Auth -> URL Configuration ->
   Redirect URLs, otherwise the links are rejected. */
export function authConfirmRedirect(origin) {
  const base =
    origin || (typeof window !== "undefined" ? window.location.origin : "");
  return `${base}/auth/confirm`;
}

const STRENGTH_LABELS = [
  "Too weak",
  "Weak",
  "Fair",
  "Good",
  "Strong",
  "Very strong",
];

/* Password policy for signup + password reset: at least 8 characters with
   a lowercase letter, an uppercase letter, a number, and a symbol.
   Returns { checks, score (0-5), label, valid }. */
export function passwordStrength(password) {
  const value = password || "";
  const checks = [
    {
      id: "length",
      label: "At least 8 characters",
      passed: value.length >= 8,
    },
    {
      id: "lower",
      label: "A lowercase letter (a–z)",
      passed: /[a-z]/.test(value),
    },
    {
      id: "upper",
      label: "An uppercase letter (A–Z)",
      passed: /[A-Z]/.test(value),
    },
    { id: "digit", label: "A number (0–9)", passed: /[0-9]/.test(value) },
    {
      id: "symbol",
      label: "A symbol (e.g. !@#$%)",
      passed: /[^A-Za-z0-9]/.test(value),
    },
  ];
  const score = checks.filter((check) => check.passed).length;
  return {
    checks,
    score,
    label: STRENGTH_LABELS[score],
    valid: score === checks.length,
  };
}

/* Submit gate for signup + reset forms. */
export function isPasswordStrong(password) {
  return passwordStrength(password).valid;
}

const PENDING_KEY = "skillgraph:pending-verification";
const VERIFIED_KEY = "skillgraph:verified-emails";
const SERVER_FLAG_KEY = "skillgraph:server-verification";

/* Pending email verification ({ email, codeSent, context }) kept in
   sessionStorage so the verify screen survives AuthPage remounts: a fresh
   signup briefly creates an app session (auto-confirm projects), which
   flips routing and remounts this page, in-memory state alone would lose
   the verify screen and drop the user on a bare login form. */
export function savePendingVerification(pending) {
  try {
    if (typeof window === "undefined") return;
    if (!pending) window.sessionStorage.removeItem(PENDING_KEY);
    else window.sessionStorage.setItem(PENDING_KEY, JSON.stringify(pending));
  } catch {
    // Storage unavailable (private mode, SSR): verification still works,
    // it just won't survive a remount.
  }
}

export function loadPendingVerification() {
  try {
    if (typeof window === "undefined") return null;
    const parsed = JSON.parse(window.sessionStorage.getItem(PENDING_KEY));
    if (!parsed || typeof parsed.email !== "string" || !parsed.email) {
      return null;
    }
    return {
      email: parsed.email,
      codeSent: parsed.codeSent !== false,
      context: parsed.context === "login" ? "login" : "signup",
    };
  } catch {
    return null;
  }
}

export function clearPendingVerification() {
  savePendingVerification(null);
}

/* Best-effort "verified on this browser" marker. When the project
   auto-confirms emails, accounts are born confirmed, so a user could skip
   the signup code step by logging in directly instead. The marker forces a
   one-time code check on login for emails never verified through this app.
   It is UX enforcement, not a security boundary, true server-side
   enforcement needs Supabase "Confirm email" enabled. */
export function isEmailMarkedVerified(email) {
  try {
    if (typeof window === "undefined" || !email) return false;
    const list = JSON.parse(window.localStorage.getItem(VERIFIED_KEY));
    return (
      Array.isArray(list) &&
      list.includes(email.trim().toLowerCase())
    );
  } catch {
    return false;
  }
}

/* Whether this browser has OBSERVED Supabase enforcing email
   confirmation itself (accounts born unconfirmed: signup without a session,
   or an "email not confirmed" login rejection). When true, the server is
   the source of truth and the one-time browser code check is redundant, so
   login skips it. Unknown (never observed) defaults to enforcing the
   browser check, the safe direction. Note this only flips one way per
   observation; a signup that returns an already-confirmed session resets it
   to false (auto-confirm observed). */
export function setServerEnforcesVerification(value) {
  try {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(SERVER_FLAG_KEY, value ? "1" : "0");
  } catch {
    // Ignore: worst case the browser check stays on.
  }
}

export function serverEnforcesVerification() {
  try {
    if (typeof window === "undefined") return false;
    return window.localStorage.getItem(SERVER_FLAG_KEY) === "1";
  } catch {
    return false;
  }
}

export function markEmailVerified(email) {
  try {
    if (typeof window === "undefined" || !email) return;
    const key = email.trim().toLowerCase();
    let list = [];
    try {
      const parsed = JSON.parse(window.localStorage.getItem(VERIFIED_KEY));
      if (Array.isArray(parsed)) list = parsed;
    } catch {
      list = [];
    }
    if (!list.includes(key)) {
      list.push(key);
      window.localStorage.setItem(VERIFIED_KEY, JSON.stringify(list));
    }
  } catch {
    // Ignore: verification succeeded regardless of the marker.
  }
}
