import { useEffect, useRef } from "react";
import { toast as sonnerToast } from "sonner";

/* Toast bus: the public API (pushToast / dismissToast /
   useToastMessages) is unchanged, messages forward to sonner,
   whose <Toaster /> host is mounted by Toasts.jsx.

   Toasts must be SEEN, not just raised: sonner keeps counting down in a
   background tab, so anything raised (or still on screen) while the user is
   elsewhere would vanish before they looked. So:
     - leaving the tab re-issues every live toast as a pinned one (no
       auto-dismiss), and
     - coming back gives the pinned ones a short grace period, then clears
       them - they were raised to be read, not to pile up forever. */

const PERSISTENT_DURATION = 2147483647; // max 32-bit timeout (~24.8 days)
const VIEW_GRACE_MS = 6000;

/** Toasts this module raised that sonner has not ended yet. */
const liveToasts = new Map(); // id -> { kind, message, pinned }

function documentIsHidden() {
  return (
    typeof document !== "undefined" && document.visibilityState === "hidden"
  );
}

function issue(kind, message, { pinned }) {
  const options = {
    duration: pinned ? PERSISTENT_DURATION : undefined,
    onDismiss: () => liveToasts.delete(id),
  };
  let id;
  if (kind === "success") id = sonnerToast.success(message, options);
  else if (kind === "loading") id = sonnerToast.loading(message, options);
  else id = sonnerToast.error(message, options);
  liveToasts.set(id, { kind, message, pinned });
  return id;
}

export function pushToast(kind, message) {
  if (!message) return null;
  return issue(kind, message, { pinned: documentIsHidden() });
}

/* Leaving the tab: anything still on screen would expire unseen, so pin it. */
function pinLiveToasts() {
  for (const [id, entry] of [...liveToasts]) {
    if (entry.pinned) continue;
    liveToasts.delete(id);
    sonnerToast.dismiss(id);
    issue(entry.kind, entry.message, { pinned: true });
  }
}

/* Coming back: the pinned ones had their chance to be read - clear them. */
function releasePinnedToasts() {
  const pinned = [...liveToasts.entries()].filter(([, e]) => e.pinned);
  pinned.forEach(([id]) => liveToasts.delete(id));
  pinned.forEach(([id]) => {
    setTimeout(() => sonnerToast.dismiss(id), VIEW_GRACE_MS);
  });
}

if (typeof document !== "undefined") {
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") pinLiveToasts();
    else releasePinnedToasts();
  });
}

export function dismissToast(id) {
  liveToasts.delete(id);
  sonnerToast.dismiss(id);
}

/* Kept for API compatibility; sonner manages its own stack. */
export function subscribeToasts(listener) {
  listener([]);
  return () => {};
}

/* Mirrors setError/setSuccess-style state into the bus, pushes
   whenever a message becomes non-empty and changed. */
export function useToastMessages(entries) {
  const seen = useRef([]);
  useEffect(() => {
    entries.forEach(([kind, message], index) => {
      if (message) {
        if (seen.current[index] !== message) {
          seen.current[index] = message;
          pushToast(kind, message);
        }
      } else {
        seen.current[index] = "";
      }
    });
  });
}
