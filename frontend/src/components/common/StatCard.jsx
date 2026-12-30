import { useEffect, useRef, useState } from "react";

function useCountUp(value, duration = 900) {
  const [display, setDisplay] = useState(0);
  const previous = useRef(0);

  useEffect(() => {
    const from = previous.current;
    previous.current = value;
    if (value === from) {
      setDisplay(value);
      return undefined;
    }
    let raf;
    const start = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setDisplay(from + (value - from) * eased);
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, duration]);

  return display;
}

export default function StatCard({ value, label, decimals = 0, accent = false, suffix = "" }) {
  const animated = useCountUp(Number(value) || 0);
  return (
    <div className="min-w-0 rounded-lg bg-card p-3">
      <div
        className={`text-xl font-bold tabular-nums leading-none ${
          accent ? "text-primary" : "text-foreground"
        }`}
      >
        {decimals ? animated.toFixed(decimals) : Math.round(animated)}
        {suffix}
      </div>
      <div className="mt-1.5 break-words text-xs font-medium text-muted-foreground">
        {label}
      </div>
    </div>
  );
}
