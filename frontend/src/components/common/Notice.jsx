import { CircleAlert, CircleCheck, Info } from "lucide-react";
import { Alert, AlertTitle, AlertDescription } from "@/components/ui/alert";

/* Compat wrapper over the shadcn Alert, preserving the legacy
    { kind, className, children } API and role semantics.
    Loading now uses the platform's pulse dot (same as JD upload) instead of a spinner. */
const KINDS = {
  error: {
    variant: "destructive",
    icon: CircleAlert,
    label: "Error",
  },
  success: {
    variant: "success",
    icon: CircleCheck,
    label: "Success",
  },
  info: {
    variant: "info",
    icon: Info,
    label: "Good to know",
  },
  loading: {
    variant: "info",
    icon: null,
    label: "Loading",
  },
};

export default function Notice({ kind = "error", className = "", children, ...props }) {
  const config = KINDS[kind] || KINDS.error;
  const IconCmp = config.icon;

  if (kind === "loading") {
    return (
      <div
        role="status"
        aria-live="polite"
        className={`flex items-center gap-2.5 rounded-lg border bg-muted/40 px-3 py-2.5 text-sm font-medium ${className}`}
        {...props}
      >
        <span className="h-2.5 w-2.5 shrink-0 animate-pulse rounded-full bg-primary" aria-hidden="true" />
        <span>{children}</span>
      </div>
    );
  }

  return (
    <Alert
      variant={config.variant}
      role={kind === "error" ? "alert" : "status"}
      className={className}
      {...props}
    >
      {IconCmp && <IconCmp size={16} />}
      <AlertTitle>{config.label}</AlertTitle>
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}
