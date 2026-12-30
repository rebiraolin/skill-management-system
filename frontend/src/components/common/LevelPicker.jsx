import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

/* Compact one-click level selector built on the project's ToggleGroup
   (shadcn / react-aria). One API is used everywhere:

     value      currently selected level (number)
     onChange   (level: number) => void
     minLevel   lowest selectable level; pass 0 where level 0 means
                "no knowledge / remove this skill" (employee self-assessment)
     maxLevel   highest selectable level (default 5)
     disabled   grey out while a save is in flight

   Rows use it for a single 1-5 requirement level; forms use it inline
   instead of a dropdown because five options never deserve a menu. */
export default function LevelPicker({
  value,
  onChange,
  minLevel = 1,
  maxLevel = 5,
  disabled = false,
  ariaLabel = "Level",
  className = "",
}) {
  const selected = Number(value);
  const levels = [];
  for (let level = minLevel; level <= maxLevel; level += 1) levels.push(level);

  return (
    <ToggleGroup
      aria-label={ariaLabel}
      selectionMode="single"
      selectedKeys={[String(selected)]}
      disallowEmptySelection
      isDisabled={disabled}
      onSelectionChange={(keys) => {
        const [next] = Array.from(keys);
        if (next === undefined || next === null) return;
        onChange?.(Number(next));
      }}
      className={`shrink-0 gap-0.5 ${className}`}
    >
      {levels.map((level) => (
        <ToggleGroupItem
          key={level}
          id={String(level)}
          title={
            level === 0
              ? "No knowledge (removes the skill)"
              : `Level ${level}`
          }
          className="h-6 min-w-6 rounded-[4px] px-1 text-xs font-semibold tabular-nums shadow-none"
        >
          {level}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}
