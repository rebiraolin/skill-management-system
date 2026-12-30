import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import Icon from "./Icon";

/**
 * Collapsible card: Card + Button composition. The header row (icon + title
 * + optional meta/actions) stays visible; the body collapses so secondary
 * sections don't bury the page. Default-collapsed for the admin secondary
 * sections (role requirements, skill graph editor, uploads, routing).
 *
 * Props
 *  - title: string
 *  - icon: Icon name
 *  - meta: node shown next to the title (e.g. "5 skills")
 *  - actions: node rendered on the right, outside the toggle
 *  - defaultOpen: boolean (default false) - initial state
 *  - open / onOpenChange: optional controlled pair, so a parent can open
 *    the card when its content appears (e.g. a JD draft after a preview)
 *  - overlays: dialogs/modals rendered OUTSIDE the collapsed body, so a
 *    button in the header still opens its dialog while the card is closed
 *  - children: the card body
 */
export default function CollapsibleCard({
  title,
  icon,
  meta,
  actions,
  defaultOpen = false,
  open: controlledOpen,
  onOpenChange,
  overlays,
  children,
  className = "",
}) {
  const [uncontrolled, setUncontrolled] = useState(defaultOpen);
  const open = controlledOpen ?? uncontrolled;
  const toggle = () => {
    const next = !open;
    setUncontrolled(next);
    onOpenChange?.(next);
  };
  return (
    <Card className={cn("gap-0 overflow-hidden py-0", className)}>
      <div className="flex items-center gap-1.5 px-4 py-3.5">
        <Button
          variant="ghost"
          size="sm"
          className="-ml-2 h-7 gap-2 px-2 font-semibold text-foreground"
          aria-expanded={open}
          onClick={toggle}
        >
          <ChevronDown
            size={14}
            className={cn(
              "text-muted-foreground transition-transform",
              open ? "" : "-rotate-90",
            )}
          />
          <Icon name={icon} size={15} />
          {title}
        </Button>
        {meta && (
          <span className="shrink-0 text-xs text-muted-foreground">{meta}</span>
        )}
        {actions && (
          <span className="ml-auto flex shrink-0 items-center gap-2">
            {actions}
          </span>
        )}
      </div>
      {open && <div className="border-t">{children}</div>}
      {/* Always mounted: hiding the body must never hide its dialogs. */}
      {overlays}
    </Card>
  );
}
