import {
  Select as SelectPrimitive,
  SelectValue as SelectValuePrimitive,
  Button,
  Popover,
  ListBox,
  ListBoxItem,
} from "react-aria-components";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

function Select({ className, ...props }) {
  return (
    <SelectPrimitive
      data-slot="select"
      className={cn("flex w-full flex-col gap-1.5", className)}
      {...props}
    />
  );
}

function SelectTrigger({ className, children, ...props }) {
  return (
    <Button
      data-slot="select-trigger"
      className={cn(
        "flex h-9 w-full cursor-pointer items-center justify-between gap-2 rounded-md border-none bg-muted/60 px-3 py-2 text-sm shadow-none outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 [&_svg]:pointer-events-none [&_svg]:shrink-0",
        className,
      )}
      {...props}
    >
      {children}
      <ChevronDown size={16} className="opacity-50" />
    </Button>
  );
}

function SelectValue({ className, ...props }) {
  return (
    <span data-slot="select-value" className={cn("truncate", className)}>
      <SelectValuePrimitive {...props} />
    </span>
  );
}

function SelectContent({ className, children, ...props }) {
  return (
    <Popover
      data-slot="select-content"
      unmountOnExit
      className={cn(
        "min-w-(--trigger-width) origin-(--trigger-anchor-point) overflow-hidden rounded-md border bg-popover text-popover-foreground shadow-md entering:animate-in entering:fade-in-0 entering:zoom-in-95 exiting:animate-out exiting:fade-out-0 exiting:zoom-out-95",
        className,
      )}
      {...props}
    >
      <ListBox
        className={cn(
          "max-h-72 overflow-y-auto overscroll-contain p-1 outline-none",
          className,
        )}
      >
        {children}
      </ListBox>
    </Popover>
  );
}

function SelectItem({ className, children, ...props }) {
  return (
    <ListBoxItem
      data-slot="select-item"
      textValue={typeof children === "string" ? children : undefined}
      className={cn(
        "relative flex w-full cursor-default select-none items-center gap-2 rounded-sm py-1.5 pr-8 pl-2 text-sm outline-none data-[focused]:bg-accent data-[focused]:text-accent-foreground data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    >
      {children}
      <span className="absolute right-2 flex size-3.5 items-center justify-center">
        <Check size={16} className="hidden data-[selected]:block" />
      </span>
    </ListBoxItem>
  );
}

export {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectItem,
};
