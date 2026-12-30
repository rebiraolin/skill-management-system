/* Per-user boolean flags shared across the app (onboarding progress,
   "tried Spotlight", "skills only" parse mode, ...).

   Storage policy - keep new keys on the right side of this line:

   localStorage  Durable user intent that must survive a new tab OR a new
                 browser session: theme, onboarding-done, onboarding-
                 dismissed, spotlight-used, skills-only. Reading any of
                 these with sessionStorage is a bug - the tour and the
                 checklist would replay on every fresh session.

   sessionStorage One-shot handoffs and unsaved work that should NOT
                 outlive the tab: the Spotlight deep-link keys (dev-tab,
                 skill-open, role-open, quiz-skill, admin-role, lnd-role)
                 and drafts (skill-draft, skill-aspect-draft,
                 plan-selection mirror). Handoffs are consumed-and-deleted
                 by their reader; drafts are deliberately discarded when
                 the tab closes.

   Keys are namespaced with the user id by the caller. An absent key means
   the flag was never set, i.e. the flag is OFF - a brand-new user must get
   the first-visit experience (tour + checklist), never the "already seen"
   state. `fallback` is only used when storage itself is unavailable
   (private mode, quota): reading throws, and callers pass true for
   "already handled" flags so a user in private mode never gets nagged.
   Writes are no-ops in that case. */

const DURABLE = "1";

export function readFlag(key, fallback = false) {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw === null) return false; // never written -> flag is off
    return raw === DURABLE;
  } catch {
    return fallback; // storage unavailable, not "key absent"
  }
}

export function writeFlag(key, value) {
  try {
    if (value) window.localStorage.setItem(key, DURABLE);
    else window.localStorage.removeItem(key);
  } catch {
    /* storage unavailable: the flag lasts this visit only */
  }
}

/* Onboarding flag keys. Declared here (not inline) so every writer and
   reader shares one spelling - a typo'd key silently reopens the tour. */
export const onboardingDoneKey = (userId) => `onboarding-done:${userId}`;
export const onboardingDismissedKey = (userId) =>
  `onboarding-dismissed:${userId}`;
export const spotlightUsedKey = (userId) => `spotlight-used:${userId}`;
/* Stack-picker multi-select mode. Durable like the picks themselves: the
   ticked options live in employee_plan_selections, so restoring them but
   not the mode would show a single chip after every reload. */
export const multiSelectKey = (userId) => `multi-select:${userId}`;

export default readFlag;
