import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { motion } from "motion/react";

/* Hover/focus tooltip with zero layout footprint. Renders through a portal
   with fixed positioning so scroll containers (e.g. sheets) can never clip
   it, and clamps horizontally so it stays on screen next to edge chips. */
export default function HoverTip({ label, children }) {
  const triggerRef = useRef(null);
  const [pos, setPos] = useState(null); // { top, left }

  const open = () => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    // Half of the widest possible tip (max-w-96 = 384px), plus margin.
    const half = 196;
    const center = rect.left + rect.width / 2;
    const left = Math.min(
      Math.max(center, half),
      Math.max(window.innerWidth - half, half),
    );
    setPos({ top: rect.top - 8, left });
  };
  const close = () => setPos(null);

  return (
    <span
      ref={triggerRef}
      className="relative inline-flex"
      onMouseEnter={open}
      onMouseLeave={close}
      onFocus={open}
      onBlur={close}
    >
      {children}
      {pos &&
        createPortal(
          <motion.span
            role="tooltip"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ duration: 0.12 }}
            className="pointer-events-none fixed z-[70] w-max max-w-96 -translate-x-1/2 -translate-y-full rounded-md bg-primary px-2.5 py-1.5 text-center text-xs font-medium text-primary-foreground shadow-md"
            style={{ top: pos.top, left: pos.left }}
          >
            {label}
          </motion.span>,
          document.body,
        )}
    </span>
  );
}
