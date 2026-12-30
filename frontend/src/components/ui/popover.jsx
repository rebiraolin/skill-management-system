import { Popover as PopoverPrimitive, Dialog } from "react-aria-components";
import { cn } from "@/lib/utils";

function PopoverContent({ className, children, ...props }) {
  return (
    <PopoverPrimitive
      data-slot="popover-content"
      unmountOnExit
      className={cn(
        "origin-(--trigger-anchor-point) rounded-md border bg-popover p-4 text-popover-foreground shadow-md outline-none entering:animate-in entering:fade-in-0 entering:zoom-in-95 exiting:animate-out exiting:fade-out-0 exiting:zoom-out-95",
        className,
      )}
      {...props}
    >
      <Dialog className="outline-none">{children}</Dialog>
    </PopoverPrimitive>
  );
}

export { PopoverContent };
