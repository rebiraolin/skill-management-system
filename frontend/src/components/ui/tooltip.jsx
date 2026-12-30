import {
  Tooltip as TooltipPrimitive,
  TooltipTrigger,
} from "react-aria-components";
import { cn } from "@/lib/utils";

function TooltipProvider(props) {
  return <>{props.children}</>;
}

function Tooltip(props) {
  return <TooltipTrigger delay={200} {...props} />;
}

function TooltipContent({ className, children, ...props }) {
  return (
    <TooltipPrimitive
      data-slot="tooltip-content"
      offset={6}
      unmountOnExit
      className={cn(
        "z-50 origin-(--trigger-anchor-point) overflow-hidden rounded-md bg-primary px-3 py-1.5 text-xs text-primary-foreground shadow-md entering:animate-in entering:fade-in-0 entering:zoom-in-95 exiting:animate-out exiting:fade-out-0",
        className,
      )}
      {...props}
    >
      {children}
    </TooltipPrimitive>
  );
}

export { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider };
