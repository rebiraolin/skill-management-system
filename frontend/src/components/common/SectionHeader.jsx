import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { CircleHelp } from "lucide-react";
import { Button } from "@/components/ui/button";
import Icon from "./Icon";

function SectionHelp({ children }) {
  const triggerRef = useRef(null);
  const [pos, setPos] = useState(null); // { top, left } or null = closed

  const open = () => {
    const rect = triggerRef.current?.getBoundingClientRect();
    if (!rect) return;
    // Card is w-80 (320px): clamp horizontally, prefer below the icon,
    // flip above when there is no room underneath.
    const width = 320;
    const left = Math.min(Math.max(rect.left, 8), window.innerWidth - width - 8);
    const below = rect.bottom + 8;
    const above = rect.top - 8;
    const heightGuess = 120;
    const showAbove =
      below + heightGuess > window.innerHeight && above > heightGuess;
    setPos({ left, top: showAbove ? undefined : below, bottom: showAbove ? window.innerHeight - above : undefined });
  };
  const close = () => setPos(null);

  return (
    <span
      ref={triggerRef}
      className="inline-flex shrink-0"
      onMouseEnter={open}
      onMouseLeave={close}
      onFocus={open}
      onBlur={close}
    >
      <Button
        variant="ghost"
        size="icon"
        className="size-6 shrink-0 text-muted-foreground"
        aria-label="What does this data mean?"
        onKeyDown={(event) => {
          if (event.key === "Escape") event.currentTarget.blur();
        }}
      >
        <CircleHelp size={14} />
      </Button>
      {pos &&
        createPortal(
          <div
            role="tooltip"
            className="pointer-events-none fixed z-[70] w-80 rounded-md border bg-popover p-4 text-sm leading-relaxed text-muted-foreground shadow-md"
            style={{ top: pos.top, bottom: pos.bottom, left: pos.left }}
          >
            {children}
          </div>,
          document.body,
        )}
    </span>
  );
}

/**
 * Unified section header, merges LndDashboard's SectionHead (title + help + view-graph)
 * with common/SectionHead (title + meta + action) so every page uses one component.
 *
 * Props
 *  - title: string | node
 *  - help: node (popover content)
 *  - onView: () => void, shows "View in skill graph" button when present
 *  - meta: string | node, secondary text under title
 *  - action: node, trailing action (e.g. button), mutually exclusive with onView
 *  - className: extra wrapper classes
 */
export default function SectionHeader({ title, help, onView, meta, action, className = "" }) {
  // L&D style header (has help/onView) uses no border-b + tighter spacing
  const isLndStyle = Boolean(help || onView);

  if (isLndStyle) {
    return (
      <div className={`mb-3 flex items-center justify-between gap-3 pb-2 ${className}`}>
        <div className="flex min-w-0 items-center gap-1">
          <h2 className="text-base font-semibold tracking-tight">{title}</h2>
          {help && <SectionHelp>{help}</SectionHelp>}
        </div>
        {onView ? (
          <Button
            variant="outline"
            size="sm"
            className="shrink-0"
            onClick={onView}
            title="Open the skill graph showing this statistic"
          >
            <Icon name="graph" size={11} /> View in skill graph
          </Button>
        ) : (
          action && <div className="shrink-0">{action}</div>
        )}
      </div>
    );
  }

  // Generic card section header (with border-b), matches original common/SectionHead
  return (
    <div className={`flex items-center justify-between gap-3 border-b px-4 py-3 ${className}`}>
      <div className="min-w-0">
        <h2 className="flex flex-wrap items-center gap-2 text-base font-semibold tracking-tight">
          {title}
        </h2>
        {meta && <p className="mt-0.5 text-sm text-muted-foreground">{meta}</p>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </div>
  );
}

/* The question-mark help popover, exported so labels outside SectionHeader
   (e.g. the login password field) can reuse the exact L&D affordance. */
export { SectionHelp };
