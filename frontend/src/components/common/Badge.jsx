import { Badge as UiBadge } from "@/components/ui/badge";

/* Compat wrapper: legacy variant names map onto the shadcn Badge. */
const VARIANT_MAP = {
  blue: "secondary",
  purple: "default",
  red: "destructive",
  neutral: "secondary",
  live: "default",
  run: "success",
  oxide: "warning",
  alarm: "destructive",
};

export default function Badge({ children, variant = "blue", className = "", ...props }) {
  return (
    <UiBadge variant={VARIANT_MAP[variant] || variant} className={className} {...props}>
      {children}
    </UiBadge>
  );
}
