import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/* Shared control styling kept for un-migrated call sites; new code
   uses the <Input /> / <Textarea /> components directly. */
export const controlClass =
  "flex h-9 w-full rounded-md border border-input bg-card px-3 py-1 text-sm shadow-sm outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50";

export default function Field({ label, wide, className = "", children }) {
  return (
    <label className={cn("block", wide && "sm:col-span-2", className)}>
      <Label className="mb-1.5">{label}</Label>
      {children}
    </label>
  );
}
