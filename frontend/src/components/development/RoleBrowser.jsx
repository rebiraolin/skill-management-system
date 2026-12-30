import { motion } from "motion/react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import EmptyState from "../common/EmptyState";
import Icon from "../common/Icon";
import PagedList from "../common/PagedList";
import { summarizeRole } from "../../lib/plan";

/* Browse-and-compare view for every active role. Replaces the old Job and
   Gap tabs: each card shows this employee's readiness against the role's
   best (fewest-to-learn) plan, so comparing roles is the default layout.
   Clicking a card opens the full role detail sheet. */
export default function RoleBrowser({
  roles,
  rolePlansByRole,
  loading,
  graphData,
  levels,
  currentTargetId,
  onOpenRole,
}) {
  return (
    <Card className="gap-2 py-4">
      <CardHeader>
        <CardTitle className="text-base">Roles ({roles.length})</CardTitle>
      </CardHeader>
      <CardContent>
        {loading && (
          <p role="status" className="py-4 text-sm text-muted-foreground">
            <span className="mr-2 inline-block h-2 w-2 animate-pulse rounded-full bg-primary align-middle" />
            Comparing roles against your skills…
          </p>
        )}
        {!loading && !roles.length && (
          <EmptyState>
            <strong>No active roles yet</strong>
            <span>An administrator can add roles by uploading a job description.</span>
          </EmptyState>
        )}
        {!loading && roles.length > 0 && (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            <PagedList
              items={roles}
              searchKeys={(role) => role.name}
              searchPlaceholder="Search roles..."
              initial={9}
              step={9}
              renderItem={(role, index) => {
                const summary = summarizeRole(
                  rolePlansByRole[role.id],
                  graphData,
                  levels,
                );
                const percent = summary?.total
                  ? Math.round((summary.met / summary.total) * 100)
                  : 0;
                const isTarget = role.id === currentTargetId;
                return (
                  <motion.button
                    key={role.id}
                    type="button"
                    onClick={() => onOpenRole(role.id)}
                    initial={{ opacity: 0, y: 16 }}
                    animate={{ opacity: 1, y: 0 }}
                    whileHover={{
                      y: -3,
                      transition: { type: "spring", stiffness: 500, damping: 25 },
                    }}
                    whileTap={{
                      scale: 0.98,
                      transition: { duration: 0.08 },
                    }}
                    transition={{
                      type: "spring",
                      stiffness: 420,
                      damping: 34,
                      delay: index * 0.06,
                    }}
                    className={`cursor-pointer rounded-lg border bg-card p-3 text-left transition-colors duration-200 hover:border-foreground/40 ${
                      isTarget ? "border-primary ring-1 ring-primary" : "border-border"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-semibold" title={role.name}>
                        {role.name}
                      </span>
                      {isTarget ? (
                        <Badge>Current</Badge>
                      ) : summary?.ready ? (
                        <span className="inline-flex shrink-0 items-center gap-1 text-xs font-semibold text-chart-2">
                          <Icon name="check" size={12} /> Ready
                        </span>
                      ) : null}
                    </div>

                    {summary && summary.total > 0 ? (
                      <>
                        <div className="mt-2.5 flex items-center gap-2.5">
                          <Progress
                            aria-label={`Readiness for ${role.name}`}
                            value={summary.met}
                            maxValue={summary.total}
                            className="flex-1"
                          />
                          <span className="shrink-0 text-xs font-semibold tabular-nums">
                            {percent}%
                          </span>
                        </div>
                        <div className="mt-1.5 text-xs text-muted-foreground">
                          {summary.met}/{summary.total} requirements
                          {!summary.ready && (
                            <span className="font-semibold text-chart-4">
                              {" "}
                              · {summary.missingCount} to learn
                            </span>
                          )}
                          {role.alternative_groups?.length > 0 && (
                            <span>
                              {" "}
                              ·{" "}
                              {role.alternative_groups.length} stack
                              {role.alternative_groups.length === 1 ? "" : "s"}
                            </span>
                          )}
                        </div>
                      </>
                    ) : (
                      <p className="mt-2.5 text-xs text-muted-foreground">
                        No requirements defined yet.
                      </p>
                    )}
                  </motion.button>
                );
              }}
            />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
