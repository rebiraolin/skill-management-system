import { useContext } from "react";
import {
  Dialog as DialogPrimitive,
  DialogTrigger,
  Modal,
  Heading,
  Button,
  OverlayTriggerStateContext,
} from "react-aria-components";
import { X } from "lucide-react";
import { cn } from "@/lib/utils";

function Dialog({ ...props }) {
  return <DialogTrigger {...props} />;
}

/* Supports both usages: trigger-wrapped (<Dialog isOpen><DialogContent/>) and
   bare controlled (<DialogContent isOpen={x} onOpenChange={fn}/>, used by the
   profile sections and admin dialogs). In bare mode the state props must
   reach the Modal, otherwise the overlay never opens. */
function DialogContent({
  className,
  children,
  showCloseButton = true,
  isOpen,
  onOpenChange,
  onClose,
  ...props
}) {
  const triggerState = useContext(OverlayTriggerStateContext);
  const stateProps = triggerState ? {} : { isOpen, onOpenChange };
  return (
    <Modal
      {...stateProps}
      isDismissable
      unmountOnExit
      data-slot="dialog-overlay"
      onClick={(event) => {
        if (event.target !== event.currentTarget) return;
        if (onClose) onClose();
        else if (!triggerState && onOpenChange) onOpenChange(false);
      }}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 animate-in fade-in-0 duration-300 entering:animate-in entering:fade-in-0 exiting:animate-out exiting:fade-out-0"
    >
      <DialogPrimitive
        data-slot="dialog-content"
        className={cn(
          "relative grid max-h-[calc(100vh-2rem)] w-full max-w-lg gap-4 overflow-y-auto rounded-xl border bg-card p-6 text-card-foreground shadow-lg animate-in fade-in-0 zoom-in-95 slide-in-from-bottom-4 duration-300 entering:animate-in entering:fade-in-0 entering:zoom-in-95 exiting:animate-out exiting:fade-out-0 exiting:zoom-out-95",
          className,
        )}
        {...props}
      >
        {children}
        {showCloseButton && (
          <Button
            slot="close"
            aria-label="Close"
            className="absolute right-3 top-3 rounded-sm p-1 opacity-70 transition-opacity hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring/50"
          >
            <X size={16} />
          </Button>
        )}
      </DialogPrimitive>
    </Modal>
  );
}

function DialogHeader({ className, ...props }) {
  return (
    <div
      data-slot="dialog-header"
      className={cn("flex flex-col gap-1.5 text-left", className)}
      {...props}
    />
  );
}

function DialogFooter({ className, ...props }) {
  return (
    <div
      data-slot="dialog-footer"
      className={cn("flex flex-col-reverse gap-2 sm:flex-row sm:justify-end", className)}
      {...props}
    />
  );
}

function DialogTitle({ className, ...props }) {
  return (
    <Heading
      slot="title"
      data-slot="dialog-title"
      className={cn("text-lg font-semibold leading-none", className)}
      {...props}
    />
  );
}

function DialogDescription({ className, ...props }) {
  return (
    <p
      slot="description"
      data-slot="dialog-description"
      className={cn("text-sm text-muted-foreground", className)}
      {...props}
    />
  );
}

function DialogClose({ className, ...props }) {
  return <Button slot="close" className={cn("", className)} {...props} />;
}

export {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogFooter,
  DialogTitle,
  DialogDescription,
  DialogClose,
};
