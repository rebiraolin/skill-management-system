import { memo } from "react";
import LevelDots from "./LevelDots";
import LevelPicker from "./LevelPicker";

const META_TONES = {
  ready: "text-chart-2",
  partial: "text-chart-4",
  locked: "text-muted-foreground",
};

/* Skill row with optional row-level click (opens the detail sheet). The
   level picker stops the click so editing never triggers navigation. */
function SkillRow({
  label,
  metaText,
  metaClass,
  skillId,
  currentLvl,
  onSelect,
  onOpen,
  isPending = false,
  requiredLevel = 0,
}) {
  const clickable = typeof onOpen === "function";
  const rowProps = clickable
    ? {
        role: "button",
        tabIndex: 0,
        onClick: () => onOpen(skillId),
        onKeyDown: (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            onOpen(skillId);
          }
        },
      }
    : {};

  return (
    <div
      {...rowProps}
      className={`flex items-center justify-between gap-2 rounded-md px-1.5 py-2.5 transition-all duration-200 ease-out hover:bg-muted/50 ${clickable ? "cursor-pointer hover:translate-x-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 active:translate-x-0" : ""} ${isPending ? "opacity-70" : ""}`}
    >
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">{label}</div>
        {metaText && (
          <div className={`mt-0.5 text-xs font-semibold ${META_TONES[metaClass] || "text-muted-foreground"}`}>
            {metaText}
          </div>
        )}
      </div>
      <div className="flex shrink-0 items-center gap-2.5">
        {requiredLevel > 0 && (
          <LevelDots current={Number(currentLvl) || 0} required={requiredLevel} />
        )}
        <span
          onClick={clickable ? (event) => event.stopPropagation() : undefined}
          role="presentation"
        >
          <LevelPicker
            value={currentLvl}
            minLevel={0}
            disabled={isPending}
            ariaLabel={`Level for ${label}`}
            onChange={(next) => onSelect?.(skillId, next)}
          />
        </span>
      </div>
    </div>
  );
}

export default memo(SkillRow);
