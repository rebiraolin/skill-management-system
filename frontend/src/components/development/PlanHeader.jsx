import { motion } from "motion/react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
} from "@/components/ui/dropdown-menu";
import { Progress } from "@/components/ui/progress";
import Badge from "../common/Badge";

/* Workspace header: the target role name is the title, with a plain
   "Change" menu button beside it (no always-visible dropdown). The percent
   medallion re-springs whenever readiness changes. */
export default function PlanHeader({
  roles,
  targetId,
  savingTarget,
  onTargetChange,
  readiness,
  planIsSuggested,
}) {
  const met = readiness?.met ?? 0;
  const total = readiness?.total ?? 0;
  const percent = total ? Math.round((met / total) * 100) : 0;
  const targetRole = roles.find((role) => role.id === targetId);

  return (
    <Card className="gap-3 py-5">
      <CardHeader className="flex flex-col items-start gap-1.5">
        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          My Target
        </p>
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <motion.div
            key={targetRole?.id || "none"}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ type: "spring", stiffness: 420, damping: 30 }}
            className="min-w-0"
          >
            <CardTitle className="truncate text-xl font-semibold tracking-tight">
              {targetRole ? targetRole.name : "No target role set"}
            </CardTitle>
          </motion.div>
          <DropdownMenu>
            <Button
              variant="outline"
              size="sm"
              className="h-7 rounded-lg px-2.5 text-xs font-semibold"
              isDisabled={savingTarget || !roles.length}
            >
              Change
            </Button>
            <DropdownMenuContent
              aria-label="Choose target role"
              className="max-h-72"
              onAction={(key) => onTargetChange(String(key))}
            >
              <DropdownMenuItem id="none">No target role</DropdownMenuItem>
              {roles.map((role) => (
                <DropdownMenuItem key={role.id} id={role.id}>
                  {targetRole?.id === role.id
                    ? `${role.name} (current)`
                    : role.name}
                </DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </CardHeader>
      {total > 0 && (
        <CardContent className="w-full">
          <div className="flex items-center gap-4">
            <motion.div
              key={percent}
              initial={{ scale: 0.7, opacity: 0 }}
              animate={{ scale: 1, opacity: 1 }}
              transition={{ type: "spring", stiffness: 500, damping: 24 }}
              className="flex h-14 w-14 shrink-0 flex-col items-center justify-center rounded-lg bg-primary/10"
              aria-label={`${percent} percent ready`}
            >
              <strong className="text-lg leading-none tabular-nums">
                {percent}%
              </strong>
              <span className="mt-0.5 text-[10px] font-medium uppercase tracking-wide text-muted-foreground">
                ready
              </span>
            </motion.div>
            <div className="min-w-0 flex-1 space-y-1.5">
              <Progress
                aria-label="Plan readiness"
                value={met}
                maxValue={total}
              />
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <Badge variant={percent === 100 ? "success" : "secondary"}>
                  {met} / {total} requirements
                </Badge>
                {readiness?.planLabel && (
                  <span className="whitespace-nowrap text-muted-foreground">
                    via {readiness.planLabel}
                    {planIsSuggested ? " (suggested)" : ""}
                  </span>
                )}
              </div>
            </div>
          </div>
        </CardContent>
      )}
    </Card>
  );
}
