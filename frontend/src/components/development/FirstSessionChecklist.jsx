import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import Icon from "../common/Icon";
import { isPublicDemo } from "@/lib/publicDemo";

/* New-employee onboarding checklist: mirrors the tour's three steps and
   tick marks them from live workspace data, so progress reflects reality
   rather than clicks. "Open" actions hand off to their pages (profile is
   its own route; roles/spotlight stay in DevelopmentPage). */
export default function FirstSessionChecklist({
  skillCount = 0,
  hasTargetRole = false,
  spotlightUsed = false,
  onGoProfile,
  onGoRoles,
  onOpenSpotlight,
  onDismiss,
}) {
  const steps = [
    {
      id: "profile",
      done: skillCount > 0,
      icon: "profile",
      title: "Fill your profile",
      desc:
        skillCount > 0
          ? `${skillCount} skill${skillCount === 1 ? "" : "s"} recorded so far.`
          : "Upload your resume or add skills manually.",
      action: { label: "Open", onClick: onGoProfile },
    },
    {
      id: "role",
      done: hasTargetRole,
      icon: "target",
      title: "Set a target role",
      desc: hasTargetRole
        ? "View your plan and the gaps to close."
        : "Browse roles and pick where you're heading.",
      action: { label: hasTargetRole ? "View plan" : "Browse", onClick: onGoRoles },
    },
    {
      id: "spotlight",
      done: spotlightUsed,
      icon: "sparkles",
      title: "Try Spotlight",
      desc: isPublicDemo
        ? "Press / anywhere to find a skill or role."
        : "Press / anywhere and ask anything.",
      action: { label: "Open", onClick: onOpenSpotlight },
    },
  ];

  const remaining = steps.filter((step) => !step.done).length;

  return (
    <Card className="gap-3 py-4">
      <CardHeader className="flex flex-row items-start justify-between gap-2 px-6">
        <div>
          <CardTitle className="text-base">Getting started</CardTitle>
          <p className="mt-1 text-xs text-muted-foreground">
            {remaining === 0
              ? "All set — you know the platform."
              : `${remaining} step${remaining === 1 ? "" : "s"} to knowing the platform.`}
          </p>
        </div>
        <Button
          size="sm"
          variant="ghost"
          onClick={onDismiss}
          className="h-7 px-2 text-xs text-muted-foreground"
        >
          Dismiss
        </Button>
      </CardHeader>
      <CardContent className="space-y-2 px-6">
        {steps.map((step) => {
          const done = step.done;
          return (
            <div
              key={step.id}
              className={`flex items-center gap-3 rounded-lg border px-3 py-2.5 transition-colors ${
                done
                  ? "border-transparent bg-muted/60"
                  : "hover:border-primary/40"
              }`}
            >
              <span
                aria-hidden="true"
                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${
                  done ? "bg-primary text-primary-foreground" : "bg-muted"
                }`}
              >
                {done ? (
                  <Icon name="check" size={13} />
                ) : (
                  <Icon name={step.icon} size={13} />
                )}
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span
                    className={`truncate text-sm font-medium ${
                      done ? "text-muted-foreground line-through" : ""
                    }`}
                  >
                    {step.title}
                  </span>
                  {done && (
                    <Badge variant="secondary" className="shrink-0 text-[10px]">
                      Done
                    </Badge>
                  )}
                </div>
                <p className="truncate text-xs text-muted-foreground">
                  {step.desc}
                </p>
              </div>
              {!done && step.action && (
                <Button size="sm" variant="outline" onClick={step.action.onClick}>
                  {step.action.label}
                </Button>
              )}
            </div>
          );
        })}
      </CardContent>
    </Card>
  );
}
