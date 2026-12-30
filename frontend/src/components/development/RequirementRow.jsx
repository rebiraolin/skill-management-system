import { memo } from "react";
import { Badge } from "@/components/ui/badge";
import Icon from "../common/Icon";
import LevelDots from "../common/LevelDots";
import LevelPicker from "../common/LevelPicker";

/* One skill row used by Next up and the requirement checklist. The whole
   row opens the skill detail sheet; only the level picker is excluded from
   the click so levels stay one tap away. */

/* memo'd: with stable onSetLevel/onOpen callbacks from the page, editing one
   row re-renders only that row, not the whole checklist. */
export default memo(function RequirementRow({
  node,
  savedLevel = 0,
  draftLevel,
  hasAspects = false,
  onSetLevel,
  onOpen,
}) {
  const level = draftLevel ?? savedLevel;
  const isDraft = draftLevel !== undefined && draftLevel !== savedLevel;
  const fmt = (v) => {
    const n = Math.max(0, Math.min(5, Number(v) || 0));
    return Number.isInteger(n) ? `L${n}` : `L${n.toFixed(1)}`;
  };
  const status = node.met
    ? {
        text: `met · ${fmt(node.required)} required`,
        className: "text-chart-2",
      }
    : {
        text: `you ${fmt(node.current || 0)} · needs ${fmt(node.required)}`,
        className:
          (node.current || 0) > 0 ? "text-chart-4" : "text-muted-foreground",
      };

  const open = () => onOpen(node.id);

  return (
    <div
      role="button"
      tabIndex={0}
      onClick={open}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          open();
        }
      }}
      className="group flex cursor-pointer items-center justify-between gap-3 px-1.5 py-2.5 transition-all duration-200 ease-out hover:translate-x-1 hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50 active:translate-x-0"
    >
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-sm font-medium group-hover:underline">
            {node.label}
          </span>
          {node.met && (
            <Icon name="check" size={13} className="shrink-0 text-chart-2" />
          )}
          {hasAspects && <Badge variant="secondary">derived</Badge>}
          {isDraft && <Badge variant="warning">draft {fmt(level)}</Badge>}
        </div>
        <div className="mt-1 flex items-center gap-2.5">
          <LevelDots current={node.current || 0} required={node.required} />
          <span className={`text-xs font-medium ${status.className}`}>
            {status.text}
          </span>
        </div>
        {node.blockedBy && (
          <div className="mt-0.5 text-xs text-muted-foreground">
            Needs {node.blockedBy.label} at L{node.blockedBy.required} first
          </div>
        )}
      </div>
      <span
        className="shrink-0"
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => event.stopPropagation()}
        role="presentation"
      >
        {hasAspects ? (
          <span className="text-xs font-semibold tabular-nums text-muted-foreground">
            {fmt(level)}
          </span>
        ) : (
          <LevelPicker
            value={level}
            minLevel={0}
            ariaLabel={`Level for ${node.label}`}
            onChange={(next) => onSetLevel(node.id, next)}
          />
        )}
      </span>
    </div>
  );
});
