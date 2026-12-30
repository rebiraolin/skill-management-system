import { useContext } from "react";
import {
  Dialog as AlertDialogPrimitive,
  DialogTrigger,
  Modal,
  Heading,
  Button,
  OverlayTriggerStateContext,
} from "react-aria-components";
import { cn } from "@/lib/utils";
import { buttonVariants } from "@/components/ui/button";

function AlertDialog({ ...props }) {
  return <DialogTrigger {...props} />;
}

/* NOTE: user props/className go ONLY on the content (AlertDialogPrimitive),
   never the Modal backdrop. Mount animations are unconditional (plain
   animate-in classes) so they play without relying on data-entering.
   Bare controlled usage (<AlertDialogContent isOpen onOpenChange>) passes
   state to the Modal; trigger-wrapped usage gets it from context. */
function AlertDialogContent({ className, isOpen, onOpenChange, ...props }) {
  const triggerState = useContext(OverlayTriggerStateContext);
  const stateProps = triggerState ? {} : { isOpen, onOpenChange };
  return (
    <Modal
      {...stateProps}
      isDismissable={false}
      unmountOnExit
      data-slot="alert-dialog-overlay"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4 animate-in fade-in-0 duration-300 entering:animate-in entering:fade-in-0 exiting:animate-out exiting:fade-out-0"
    >
      <AlertDialogPrimitive
        role="alertdialog"
        data-slot="alert-dialog-content"
        className={cn(
          "relative grid w-full max-w-md gap-4 rounded-xl border bg-card p-6 text-card-foreground shadow-lg animate-in fade-in-0 zoom-in-95 slide-in-from-bottom-4 duration-300 entering:animate-in entering:fade-in-0 entering:zoom-in-95 exiting:animate-out exiting:fade-out-0 exiting:zoom-out-95",
          className,
        )}
        {...props}
      />
    </Modal>
  );
}

function AlertDialogHeader({ className, ...props }) {
  return (
    <div
      data-slot="alert-dialog-header"
      className={cn("flex flex-col gap-2", className)}
      {...props}
    />
  );
}

function AlertDialogFooter({ className, ...props }) {
  return (
    <div
      data-slot="alert-dialog-footer"
      className={cn("flex flex-col-reverse gap-2 sm:flex-row sm:justify-end", className)}
      {...props}
    />
  );
}

function AlertDialogTitle({ className, ...props }) {
  return (
    <Heading
      slot="title"
      data-slot="alert-dialog-title"
      className={cn("text-lg font-semibold", className)}
      {...props}
    />
  );
}

function AlertDialogDescription({ className, ...props }) {
  return (
    <p
      slot="description"
      data-slot="alert-dialog-description"
      className={cn("text-sm text-muted-foreground", className)}
      {...props}
    />
  );
}

function AlertDialogAction({ className, ...props }) {
  return (
    <Button
      data-slot="alert-dialog-action"
      className={cn(buttonVariants({ variant: "destructive" }), className)}
      {...props}
    />
  );
}

function AlertDialogCancel({ className, ...props }) {
  return (
    <Button
      slot="close"
      data-slot="alert-dialog-cancel"
      className={cn(buttonVariants({ variant: "outline" }), className)}
      {...props}
    />
  );
}

export {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogAction,
  AlertDialogCancel,
};
