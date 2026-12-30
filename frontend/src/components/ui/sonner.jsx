import { Toaster as Sonner } from "sonner";

/* Light-only: the app ships a light theme today. Strip next-themes
   (the registry wrapper's dependency), we don't use it. */
function Toaster(props) {
  return (
    <Sonner
      theme="light"
      // Toasts can be pinned until viewed (see components/common/toast.js),
      // so they always ship with an explicit way to dismiss them.
      closeButton
      className="toaster group"
      position="bottom-right"
      toastOptions={{
        classNames: {
          toast:
            "group toast group-[.toaster]:bg-card group-[.toaster]:text-card-foreground group-[.toaster]:border group-[.toaster]:border-border group-[.toaster]:shadow-lg",
          description: "group-[.toast]:text-muted-foreground",
          actionButton:
            "group-[.toast]:bg-primary group-[.toast]:text-primary-foreground",
          cancelButton:
            "group-[.toast]:bg-muted group-[.toast]:text-muted-foreground",
        },
      }}
      {...props}
    />
  );
}

export { Toaster };
