import { useEffect, useState } from "react";

/* One-shot countdown used by the verification resend buttons. The first
   request starts a cooldown (Supabase throttles resends per email to one
   per minute); the button shows "Resend available in Ns" until it hits
   zero, then re-enables. start(0) cancels any running countdown. */
export default function useCountdown(initialSeconds = 0) {
  const [secondsLeft, setSecondsLeft] = useState(initialSeconds);

  useEffect(() => {
    if (secondsLeft <= 0) return undefined;
    const timer = setInterval(() => {
      setSecondsLeft((current) => (current <= 1 ? 0 : current - 1));
    }, 1000);
    return () => clearInterval(timer);
  }, [secondsLeft]);

  const start = (seconds) => {
    setSecondsLeft(Math.max(0, Math.floor(Number(seconds) || 0)));
  };

  return { secondsLeft, start, running: secondsLeft > 0 };
}
