import {
  ToggleButtonGroup as ToggleGroupPrimitive,
  ToggleButton,
} from "react-aria-components";
import { cn } from "@/lib/utils";

function ToggleGroup({ className, ...props }) {
  return (
    <ToggleGroupPrimitive
      data-slot="toggle-group"
      className={cn("flex items-center gap-0.5", className)}
      {...props}
    />
  );
}

function ToggleGroupItem({ className, ...props }) {
  return (
    <ToggleButton
      data-slot="toggle-group-item"
      className={cn(
        "inline-flex h-8 min-w-8 cursor-pointer items-center justify-center gap-1.5 rounded-md border border-input bg-card px-2.5 text-xs font-medium shadow-sm outline-none transition-colors hover:bg-accent hover:text-accent-foreground data-selected:border-primary data-selected:bg-primary data-selected:text-primary-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export { ToggleGroup, ToggleGroupItem };
