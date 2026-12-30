import { cn } from "@/lib/utils";

/**
 * Generic list toolbar, search + filters + trailing meta.
 * Replaces AdminPage ListToolbar and similar inline toolbars.
 *
 * Props
 *  - children: filter controls (e.g. <Select>)
 *  - meta: trailing string / node (e.g. "12 of 40")
 *  - className: extra wrapper classes
 */
export function Toolbar({ children, meta, className }) {
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-2 border-b px-6 py-3 md:flex-nowrap",
        className,
      )}
    >
      <div className="flex flex-1 flex-wrap items-center gap-2 md:flex-nowrap">
        {children}
      </div>
      {meta && (
        <span className="ml-auto shrink-0 text-xs font-medium text-muted-foreground">
          {meta}
        </span>
      )}
    </div>
  );
}

/**
 * Page-level container, consistent outer padding + muted surface.
 * Use for Admin, Profile, L&D page bodies so they share one metric.
 * Solid muted wash + flat bg-card Cards matches the workspace system.
 */
export function PageShell({ children, className }) {
  return (
    <main
      className={cn(
        // `relative` matters: without it, absolutely-positioned descendants
        // with no positioned ancestor (e.g. react-aria's visually-hidden
        // switch/checkbox inputs) resolve against the DOCUMENT. Every time
        // this container scrolls, those elements drift below the viewport,
        // growing the document so a focus click could scroll the whole
        // (normally locked) window and expose white body below the app.
        "h-full w-full relative overflow-y-auto bg-muted px-5 py-8 pb-16 md:px-10 lg:px-14",
        className,
      )}
    >
      <div className="mx-auto max-w-[1200px]">{children}</div>
    </main>
  );
}

export function PageShellWide({ children, className }) {
  return (
    <main
      className={cn(
        "h-full w-full relative overflow-y-auto bg-muted px-5 py-8 pb-16 md:px-10 lg:px-14",
        className,
      )}
    >
      <div className="mx-auto max-w-[1480px]">{children}</div>
    </main>
  );
}
