import { useContext } from "react";
import { motion } from "motion/react";
import {
  Dialog as SheetPrimitive,
  DialogTrigger,
  Modal,
  Heading,
  Button,
  OverlayTriggerStateContext,
} from "react-aria-components";
import { ArrowLeft, X } from "lucide-react";
import { cn } from "@/lib/utils";

function Sheet(props) {
  return <DialogTrigger {...props} />;
}

/* Sheet driven by motion springs so open AND close animations play
   regardless of CSS animation settings. The panel is a motion element;
   closing works like this:
   1. The caller sets its `exiting` flag -> the panel springs off-screen.
   2. After the animation (~300ms) the caller unmounts the sheet.
   All close paths (backdrop click, close button, Escape) route through the
   caller's onClose so the exit animation is never skipped. */
function SheetContent({
  className,
  children,
  side = "right",
  showCloseButton = true,
  isOpen = true,
  exiting = false,
  onClose,
  onBack,
  ...props
}) {
  const triggerState = useContext(OverlayTriggerStateContext);
  const stateProps = triggerState ? {} : { isOpen, onOpenChange: undefined };

  const axis = side === "top" || side === "bottom" ? "y" : "x";
  const off =
    side === "right" || side === "bottom"
      ? "100%"
      : "-100%";

  const hidden = { opacity: 0 };
  hidden[axis] = off;
  const shown = { opacity: 1 };
  shown[axis] = "0%";

  return (
    <Modal
      {...stateProps}
      isDismissable={false}
      isKeyboardDismissDisabled
      unmountOnExit
      data-slot="sheet-overlay"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose?.();
      }}
      className="fixed inset-0 z-50 animate-in fade-in-0 duration-300 bg-black/60"
    >
      <SheetPrimitive
        data-slot="sheet-content"
        className="fixed inset-0 z-50 outline-none"
        onClick={(event) => {
          // The dialog wrapper covers the whole viewport; only a direct
          // click on it (i.e. the dark area around the panel) closes.
          if (event.target === event.currentTarget) onClose?.();
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.stopPropagation();
            event.preventDefault();
            onClose?.();
          }
        }}
        {...props}
      >
        <motion.div
          initial={hidden}
          animate={exiting ? hidden : shown}
          transition={{
            type: "spring",
            stiffness: 520,
            damping: 44,
            opacity: { duration: 0.2 },
          }}
          className={cn(
            "fixed z-50 flex flex-col gap-4 overflow-y-auto bg-card p-6 shadow-lg",
            side === "right" &&
              "inset-y-0 right-0 h-full w-full border-l sm:max-w-md",
            side === "left" &&
              "inset-y-0 left-0 h-full w-full border-r sm:max-w-md",
            side === "top" && "inset-x-0 top-0 max-h-full border-b",
            side === "bottom" && "inset-x-0 bottom-0 max-h-full border-t",
            className,
          )}
        >
          {onBack && (
            <button
              type="button"
              onClick={onBack}
              className="mr-auto inline-flex cursor-pointer items-center gap-1 rounded-md px-1.5 py-1 text-xs font-semibold text-muted-foreground transition-colors hover:text-foreground"
            >
              <ArrowLeft size={12} /> Back
            </button>
          )}
          {children}
          {showCloseButton && (
            <Button
              aria-label="Close"
              onPress={() => onClose?.()}
              className="absolute right-6 top-6 flex h-7 w-7 items-center justify-center rounded-md opacity-70 transition-opacity hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring/50"
            >
              <X size={16} />
            </Button>
          )}
        </motion.div>
      </SheetPrimitive>
    </Modal>
  );
}

function SheetHeader({ className, ...props }) {
  return (
    <div
      data-slot="sheet-header"
      className={cn("flex flex-col gap-1.5 pr-14", className)}
      {...props}
    />
  );
}

function SheetFooter({ className, ...props }) {
  return (
    <div
      data-slot="sheet-footer"
      className={cn("mt-auto flex flex-col-reverse gap-2 sm:flex-row sm:justify-end", className)}
      {...props}
    />
  );
}

function SheetTitle({ className, ...props }) {
  return (
    <Heading
      slot="title"
      data-slot="sheet-title"
      className={cn("font-semibold text-foreground", className)}
      {...props}
    />
  );
}

function SheetDescription({ className, ...props }) {
  return (
    <p
      slot="description"
      data-slot="sheet-description"
      className={cn("text-sm text-muted-foreground", className)}
      {...props}
    />
  );
}

export {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetFooter,
  SheetTitle,
  SheetDescription,
};
