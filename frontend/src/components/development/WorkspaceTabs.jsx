import { Tab, TabList } from "react-aria-components";
import { motion } from "motion/react";
import { cn } from "@/lib/utils";
import Icon from "../common/Icon";

/* Workspace tabs with a sliding "physical" indicator: the active pill is a
   motion spring between equal-width slots, so it accelerates, overshoots,
   and settles like a real switch. Content panels animate in via the caller.

   `rac` renders react-aria's TabList/Tab instead of plain elements. Required
   when the caller wraps this in react-aria's <Tabs> + <TabsContent> (the
   admin page): react-aria derives tab/panel ids from useTabList, which only
   runs when a real TabList renders. Without it every panel render logged
   "There is no tab id..." and shipped dangling aria-labelledby references.
   Callers without a react-aria <Tabs> ancestor (Development, Auth) keep the
   plain markup - react-aria's TabList would have no context there. */
export default function WorkspaceTabs({
  tabs,
  active,
  onChange,
  className,
  label = "Workspace sections",
  rac = false,
}) {
  const activeIndex = Math.max(
    0,
    tabs.findIndex((tab) => tab.id === active),
  );
  const count = Math.max(tabs.length, 1);

  /* The sliding pill: one slot wide, translated by its own width per
     tab, driven by a spring instead of a timed easing curve. */
  const pill = (
    <motion.span
      aria-hidden="true"
      className="pointer-events-none absolute inset-y-1 left-1 rounded-lg bg-card shadow-md ring-1 ring-foreground/10"
      initial={false}
      animate={{ x: `${activeIndex * 100}%` }}
      transition={{ type: "spring", stiffness: 500, damping: 32, mass: 0.9 }}
      style={{
        width: `calc((100% - 0.5rem) / ${count})`,
      }}
    />
  );

  const items = tabs.map((tab) => {
    const selected = tab.id === active;
    const classes = cn(
      "relative z-10 flex flex-1 cursor-pointer items-center justify-center gap-1.5 rounded-lg px-2 py-2 text-sm font-medium transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
      selected ? "text-foreground" : "text-muted-foreground hover:text-foreground",
    );
    const content = (
      <>
        {tab.icon && <Icon name={tab.icon} size={13} />}
        {tab.label}
        {tab.count !== undefined && (
          <span
            className={cn(
              "rounded-full px-1.5 py-0.5 text-[10px] font-bold tabular-nums transition-colors",
              selected
                ? "bg-primary/10 text-primary"
                : "bg-background text-muted-foreground",
            )}
          >
            {tab.count}
          </span>
        )}
      </>
    );
    if (rac) {
      return (
        <Tab key={tab.id} id={tab.id} className={classes}>
          {content}
        </Tab>
      );
    }
    return (
      <button
        key={tab.id}
        type="button"
        role="tab"
        aria-selected={selected}
        onClick={() => onChange(tab.id)}
        className={classes}
      >
        {content}
      </button>
    );
  });

  const shellClass = cn(
    "relative flex w-full items-stretch rounded-xl border border-border/60 bg-muted-foreground/10 p-1 shadow-inner",
    className,
  );

  if (rac) {
    return (
      <div className={shellClass}>
        {pill}
        <TabList aria-label={label} className="flex w-full items-stretch">
          {items}
        </TabList>
      </div>
    );
  }

  return (
    <div role="tablist" aria-label={label} className={shellClass}>
      {pill}
      {items}
    </div>
  );
}
