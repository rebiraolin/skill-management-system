import { Checkbox as CheckboxPrimitive } from "react-aria-components";
import { Check } from "lucide-react";
import { cn } from "@/lib/utils";

function Checkbox({ className, children, ...props }) {
  return (
    <CheckboxPrimitive
      data-slot="checkbox"
      className={cn(
        "group flex cursor-pointer items-center gap-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    >
      <span
        className={cn(
          "flex size-4 shrink-0 items-center justify-center rounded-[4px] border border-input bg-card shadow-sm transition-colors group-data-[selected]:border-primary group-data-[selected]:bg-primary group-data-[selected]:text-primary-foreground group-focus-visible:ring-2 group-focus-visible:ring-ring/50",
        )}
      >
        <Check size={12} className="hidden group-data-[selected]:block" />
      </span>
      {children}
    </CheckboxPrimitive>
  );
}

export { Checkbox };
