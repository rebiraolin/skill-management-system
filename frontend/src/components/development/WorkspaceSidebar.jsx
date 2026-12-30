import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import Icon from "../common/Icon";

/* Persistent workspace sidebar: ALWAYS rendered (never mounts/unmounts).
   Default view is the overview below. Skill/role detail sheets overlay on
   top of it when opened; closing them returns here, the sidebar itself
   never disappears. */
export default function WorkspaceSidebar({
  role,
  readiness,
  skillCount = 0,
  derivedCount = 0,
  suggestions = [],
  draftCount = 0,
  onOpenSkill,
  onAddSkill,
  onBrowseRoles,
}) {
  const met = readiness?.met ?? 0;
  const total = readiness?.total ?? 0;
  const pct = total ? Math.round((met / total) * 100) : 0;

  return (
    <aside
      aria-label="Workspace overview"
      className="order-first flex w-full shrink-0 flex-col gap-4 self-start rounded-xl bg-card p-5 lg:order-last lg:sticky lg:top-4 lg:max-h-[calc(100vh-7rem)] lg:w-[340px] lg:overflow-y-auto"
    >
      <section aria-label="Target role">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Target role
        </h3>
        {role ? (
          <div className="mt-1.5">
            <div className="truncate text-sm font-semibold">{role.name}</div>
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-muted">
              <div
                className="h-full rounded-full bg-primary transition-all"
                style={{ width: `${pct}%` }}
              />
            </div>
            <div className="mt-1 text-xs tabular-nums text-muted-foreground">
              {met}/{total} requirements met
              {readiness?.planLabel ? ` · ${readiness.planLabel}` : ""}
            </div>
          </div>
        ) : (
          <p className="mt-1.5 text-sm text-muted-foreground">
            No target role yet.{" "}
            <button
              type="button"
              onClick={onBrowseRoles}
              className="cursor-pointer font-semibold text-primary hover:underline"
            >
              Browse roles
            </button>
          </p>
        )}
      </section>

      <section aria-label="Skills">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          Skills
        </h3>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          <Badge variant="secondary">{skillCount} held</Badge>
          {derivedCount > 0 && (
            <Badge variant="secondary">{derivedCount} derived</Badge>
          )}
          {draftCount > 0 && (
            <Badge variant="warning">{draftCount} unsaved</Badge>
          )}
        </div>
      </section>

      {suggestions.length > 0 && (
        <section aria-label="Suggested next skills">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Suggested next
          </h3>
          <ul className="mt-1.5 space-y-1">
            {suggestions.slice(0, 5).map((node) => (
              <li key={node.id}>
                <button
                  type="button"
                  onClick={() => onOpenSkill?.(node.id)}
                  className="flex w-full cursor-pointer items-center justify-between gap-2 rounded-md bg-muted px-2.5 py-1.5 text-left text-xs font-medium transition-colors hover:bg-accent"
                >
                  <span className="min-w-0 flex-1 truncate">{node.label}</span>
                  <span className="shrink-0 tabular-nums text-muted-foreground">
                    unlocks {node.unlockScore || 0}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="mt-auto flex flex-col gap-2 pt-2">
        <Button size="sm" onClick={onAddSkill}>
          <Icon name="plus" size={13} className="mr-0.5" />
          Add a skill
        </Button>
        {onBrowseRoles && (
          <Button size="sm" variant="outline" onClick={onBrowseRoles}>
            Browse roles
          </Button>
        )}
      </div>
    </aside>
  );
}
