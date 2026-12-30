import { passwordStrength } from "@/lib/auth";
import Icon from "./Icon";
import { cn } from "@/lib/utils";

/* Live password feedback: a strength bar plus the per-requirement
   checklist. Hidden until the user starts typing. */
export default function PasswordStrength({ password }) {
  if (!password) return null;

  const { checks, score, label } = passwordStrength(password);
  const barClass =
    score <= 2
      ? "bg-destructive"
      : score === 3
        ? "bg-chart-4"
        : score === 4
          ? "bg-chart-2"
          : "bg-chart-2";

  return (
    <div className="grid gap-1.5" aria-live="polite">
      <div className="flex items-center gap-2">
        <div
          className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted"
          role="presentation"
        >
          <div
            className={cn("h-full rounded-full transition-all", barClass)}
            style={{ width: `${(score / checks.length) * 100}%` }}
          />
        </div>
        <span className="shrink-0 text-xs font-semibold text-muted-foreground">
          {label}
        </span>
      </div>
      <ul className="grid gap-1">
        {checks.map((check) => (
          <li
            key={check.id}
            className={cn(
              "flex items-center gap-1.5 text-xs",
              check.passed ? "text-chart-2" : "text-muted-foreground",
            )}
          >
            <Icon name={check.passed ? "check" : "close"} size={11} />
            {check.label}
          </li>
        ))}
      </ul>
    </div>
  );
}
