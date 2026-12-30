import { useState } from "react";
import { motion } from "motion/react";
import SectionTitle from "../common/SectionTitle";

/* Collapsible section wrapper used inside detail sheets: a SectionTitle
   row that toggles its children, collapsed by default. Keeps the sheet
   scannable — only the sections the user opens are rendered. */
export default function CollapsibleSection({
  title,
  badge = null,
  children,
  defaultOpen = false,
}) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="group flex w-full cursor-pointer items-center justify-between gap-2 text-left"
      >
        <span className="flex min-w-0 items-center align-center gap-1.5">
          <SectionTitle>{title}</SectionTitle>
          <span
            aria-hidden="true"
            className={`mb-2 mt-4 flex items-center gap-2 border-b pb-1.5 inline-block w-3 text-muted-foreground transition-transform ${
              open ? "rotate-90" : ""
            }`}
          >
            ▸
          </span>
        </span>
        {badge !== null && badge !== false && (
          <span className="shrink-0 text-xs font-semibold tabular-nums text-muted-foreground">
            {badge}
          </span>
        )}
      </button>
      {open && (
        <motion.div
          initial={{ opacity: 0, height: 0 }}
          animate={{ opacity: 1, height: "auto" }}
          transition={{ duration: 0.18, ease: "easeOut" }}
          className="overflow-hidden"
        >
          {children}
        </motion.div>
      )}
    </div>
  );
}
