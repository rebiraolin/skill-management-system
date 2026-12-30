import { Switch as SwitchPrimitive } from "react-aria-components";
import { cn } from "@/lib/utils";

function Switch({ className, children, ...props }) {
  return (
    <SwitchPrimitive
      data-slot="switch"
      className={cn(
        "group flex cursor-pointer items-center gap-2 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    >
      <span
        className={cn(
          "relative flex h-5 w-9 shrink-0 items-center rounded-full border border-transparent shadow-sm transition-colors bg-input group-data-[selected]:bg-primary",
        )}
      >
        <span className="pointer-events-none block size-4 translate-x-0.5 rounded-full bg-white shadow-lg ring-0 transition-transform group-data-[selected]:translate-x-[18px]" />
      </span>
      {children}
    </SwitchPrimitive>
  );
}

export { Switch };
