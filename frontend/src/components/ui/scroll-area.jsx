import { cn } from "@/lib/utils";

/* Simple overflow container styled like the shadcn ScrollArea. The
   app already ships slim themed scrollbars globally (scrollbar-width:
   thin), so a plain scroller matches the Radix/aria look without an
   extra dependency. */
function ScrollArea({ className, children, ...props }) {
  return (
    <div
      data-slot="scroll-area"
      className={cn("relative overflow-y-auto", className)}
      {...props}
    >
      {children}
    </div>
  );
}

function ScrollBar({ className, orientation = "vertical", ...props }) {
  return (
    <div
      data-slot="scroll-bar"
      aria-hidden="true"
      className={cn(
        "flex touch-none select-none bg-border/40",
        orientation === "vertical" ? "h-full w-2" : "h-2 w-full",
        className,
      )}
      {...props}
    />
  );
}

export { ScrollArea, ScrollBar };
