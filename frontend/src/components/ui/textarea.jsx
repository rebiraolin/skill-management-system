import { TextArea as TextAreaPrimitive } from "react-aria-components";
import { cn } from "@/lib/utils";

function Textarea({ className, ...props }) {
  return (
    <TextAreaPrimitive
      data-slot="textarea"
      className={cn(
        "flex min-h-16 w-full rounded-md border-none bg-muted/60 px-3 py-2 text-sm shadow-none transition-colors outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  );
}

export { Textarea };
