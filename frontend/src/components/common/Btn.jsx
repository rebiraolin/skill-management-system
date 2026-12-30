import { Button as UiButton } from "@/components/ui/button";

/* Compat wrapper: legacy variant names map onto the shadcn Button.
   Call sites migrate to @/components/ui/button as pages are rebuilt. */
const VARIANT_MAP = {
  primary: "default",
  secondary: "secondary",
  danger: "destructive",
  ghost: "ghost",
};

export default function Btn({ variant = "primary", type, ...props }) {
  return (
    <UiButton
      type={type || "button"}
      variant={VARIANT_MAP[variant] || variant}
      {...props}
    />
  );
}
