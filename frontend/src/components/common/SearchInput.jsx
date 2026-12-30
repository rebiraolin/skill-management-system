import { Search, X } from "lucide-react";
import { cn } from "@/lib/utils";

/**
 * Unified search field, single source for every search bar in the app.
 * Replaces the 4 divergent inline implementations (EmployeePanel, AdminPage
 * ListToolbar, SkillManagement, LndDashboard PagedList).
 *
 * Props
 *  - value: controlled string
 *  - onChange: (nextValue: string) => void
 *  - placeholder: string
 *  - ariaLabel: string (defaults to placeholder)
 *  - wrapperClassName: classes on the outer relative wrapper (width constraints)
 *  - inputClassName: extra classes on the <input>
 *  - autoFocus, disabled, id ...
 */
export default function SearchInput({
  value,
  onChange,
  placeholder = "Search...",
  ariaLabel,
  wrapperClassName = "",
  inputClassName = "",
  autoFocus,
  disabled,
  id,
}) {
  const hasValue = Boolean(value);

  return (
    <div className={cn("relative w-full max-w-[280px]", wrapperClassName)}>
      <Search
        size={14}
        className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-muted-foreground"
        aria-hidden="true"
      />
      <input
        id={id}
        type="text"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        aria-label={ariaLabel || placeholder}
        autoFocus={autoFocus}
        disabled={disabled}
        className={cn(
          "h-8 w-full rounded-md bg-muted/60 pl-8 pr-8 text-sm outline-none placeholder:text-muted-foreground focus-visible:ring-2 focus-visible:ring-ring/50 disabled:opacity-50",
          inputClassName,
        )}
      />
      {hasValue && (
        <button
          type="button"
          aria-label="Clear search"
          onClick={() => onChange("")}
          className="absolute right-1.5 top-1/2 -translate-y-1/2 cursor-pointer rounded p-1 text-muted-foreground hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
        >
          <X size={13} />
        </button>
      )}
    </div>
  );
}
