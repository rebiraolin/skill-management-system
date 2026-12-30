import { useState } from "react";
import { motion } from "motion/react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import Icon from "../common/Icon";
import { isPublicDemo } from "@/lib/publicDemo";

/* First-run tour: four quick slides, one idea each. Copy is intentionally
   short — a headline, one line, and a small visual. Details live in the
   Getting-started checklist, not here. */
const STEPS = [
  {
    icon: "sparkles",
    title: "Welcome aboard",
    line: "Take a quick tour.",
    visual: {
      kind: "flow",
      chips: [
        { icon: "profile", label: "Set up your profile" },
        { icon: "target", label: "Get a target Role" },
        { icon: "sparkles", label: isPublicDemo ? "Search with Spotlight" : "Ask Spotlight" },
      ],
    },
  },
  {
    icon: "resume",
    title: "Your profile builds your skills",
    line: isPublicDemo
      ? "This demo profile is already filled in for you."
      : "Upload a resume, then skills get filled automatically.",
    visual: {
      kind: "chips",
      chips: [
        { icon: "resume", label: "Resume" },
        { icon: "edit", label: "Or add skills manually" },
      ],
    },
  },
  {
    icon: "target",
    title: "Pick a target role",
    line: "Your plan will show exactly what's missing.",
    visual: { kind: "bar" },
  },
  {
    icon: "search",
    title: isPublicDemo ? "Find it with Spotlight" : "Ask Spotlight anything",
    line: isPublicDemo
      ? "Press / and type a skill or role."
      : "Press / and type a question.",
    visual: { kind: "kbd" },
  },
];

function StepVisual({ visual }) {
  if (visual.kind === "flow") {
    return (
      <div className="flex items-center justify-center gap-2">
        {visual.chips.map((chip, i) => (
          <span key={chip.label} className="flex items-center gap-2">
            {i > 0 && (
              <span
                aria-hidden="true"
                className="text-xs text-muted-foreground"
              >
                →
              </span>
            )}
            <span className="inline-flex items-center gap-1.5 rounded-full bg-muted px-3 py-1 text-xs font-medium">
              <Icon name={chip.icon} size={12} /> {chip.label}
            </span>
          </span>
        ))}
      </div>
    );
  }
  if (visual.kind === "chips") {
    return (
      <div className="flex flex-wrap items-center justify-center gap-2">
        {visual.chips.map((chip) => (
          <span
            key={chip.label}
            className="inline-flex items-center gap-1.5 rounded-full bg-muted px-3 py-1 text-xs font-medium"
          >
            <Icon name={chip.icon} size={12} /> {chip.label}
          </span>
        ))}
      </div>
    );
  }
  if (visual.kind === "bar") {
    return (
      <div className="mx-auto w-44" aria-hidden="true">
        <div className="h-1.5 overflow-hidden rounded-full bg-muted">
          <div className="h-full w-2/3 rounded-full bg-primary" />
        </div>
        <p className="mt-1.5 text-center text-[10px] text-muted-foreground">
          16 of 24 met, keep going.
        </p>
      </div>
    );
  }
  if (visual.kind === "kbd") {
    return (
      <div className="flex items-center justify-center gap-2 text-xs text-muted-foreground">
        <kbd className="rounded border bg-muted px-2 py-0.5 font-sans text-xs font-bold">
          /
        </kbd>
        <span>or</span>
        <kbd className="rounded border bg-muted px-2 py-0.5 font-sans text-xs font-bold">
          ⌘K
        </kbd>
      </div>
    );
  }
  return null;
}

export default function OnboardingTour({ isOpen, onOpenChange, onComplete }) {
  const [step, setStep] = useState(0);
  const total = STEPS.length;
  const current = STEPS[step];
  const last = step === total - 1;

  const finish = () => {
    onOpenChange(false);
    onComplete?.();
  };

  const close = (next) => {
    // X, Escape, and backdrop all count as done: never nag the user with
    // an interrupted tour on the next visit.
    if (!next) finish();
  };

  return (
    <Dialog isOpen={isOpen} onOpenChange={close}>
      <DialogContent
        className="max-w-lg"
        showCloseButton={false}
        onClose={() => finish()}
      >
        {/* Keyed by step so each slide re-runs its entrance. */}
        <motion.div
          key={step}
          initial={{ opacity: 0, x: 24 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ type: "spring", stiffness: 380, damping: 30 }}
          className="grid gap-4"
        >
          <DialogHeader>
            <div
              aria-hidden="true"
              className="mx-auto mb-1 flex h-12 w-12 items-center justify-center rounded-2xl bg-primary/10"
            >
              <Icon name={current.icon} size={22} className="text-primary" />
            </div>
            <DialogTitle className="text-center text-lg">
              {current.title}
            </DialogTitle>
            <DialogDescription className="text-center">
              {current.line}
            </DialogDescription>
          </DialogHeader>
          <StepVisual visual={current.visual} />
        </motion.div>
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-1.5" aria-hidden="true">
            {STEPS.map((s, i) => (
              <span
                key={s.title}
                className={`h-1.5 rounded-full transition-all ${
                  i === step ? "w-5 bg-primary" : "w-1.5 bg-muted-foreground/30"
                }`}
              />
            ))}
          </div>
          <div className="flex items-center gap-2">
            {step > 0 && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setStep((s) => s - 1)}
              >
                Back
              </Button>
            )}
            {last ? (
              <Button size="sm" onClick={finish}>
                Get started
              </Button>
            ) : (
              <Button size="sm" onClick={() => setStep((s) => s + 1)}>
                Next
              </Button>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
