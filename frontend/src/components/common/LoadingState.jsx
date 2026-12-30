import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

/**
 * Section loading: shadcn Skeletons shaped like the content that is about
 * to land, so a loading section never reads as a stray spinner.
 *
 * Props:
 *   message: string, shown for the centered layout, announced to readers
 *   className: extra wrapper classes
 *   variant: "inline"  two bars, for a small inline slot (default)
 *            "rows"    a list/table-shaped column of rows
 *            "panes"   master-detail layout (list column + detail pane)
 *   centered: bool, short labeled block (whole card / page)
 */
const BLOCK_WIDTHS = ["w-11/12", "w-8/12", "w-10/12", "w-6/12", "w-9/12"];
const ROW_WIDTHS = [
  "w-[46%]",
  "w-[38%]",
  "w-[54%]",
  "w-[30%]",
  "w-[42%]",
  "w-[36%]",
];
const LIST_WIDTHS = [
  "w-[70%]",
  "w-[55%]",
  "w-[80%]",
  "w-[60%]",
  "w-[75%]",
  "w-[50%]",
  "w-[68%]",
];

function RowsSkeleton() {
  return (
    <div className="flex flex-col gap-3" aria-hidden="true">
      {ROW_WIDTHS.map((width, index) => (
        <div key={width} className="flex items-center gap-3">
          <Skeleton className={`h-3.5 ${width}`} />
          {index % 2 === 0 && <Skeleton className="ml-auto h-4 w-16" />}
        </div>
      ))}
    </div>
  );
}

function PanesSkeleton() {
  return (
    <div
      className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]"
      aria-hidden="true"
    >
      <div className="flex flex-col gap-2.5">
        {LIST_WIDTHS.map((width) => (
          <Skeleton key={width} className={`h-3.5 ${width}`} />
        ))}
      </div>
      <div className="flex flex-col gap-4">
        <Skeleton className="h-4 w-[45%]" />
        <Skeleton className="h-3.5 w-[75%]" />
        <RowsSkeleton />
      </div>
    </div>
  );
}

export default function LoadingState({
  message = "Loading…",
  className = "",
  centered = false,
  variant = "inline",
}) {
  // Page / whole-card: a labeled block.
  if (centered) {
    return (
      <div
        role="status"
        aria-live="polite"
        className={`flex flex-col items-center justify-center gap-4 py-12 ${className}`}
      >
        <span className="text-sm font-medium text-muted-foreground">
          {message}
        </span>
        <div
          className="flex w-full max-w-[360px] flex-col gap-2.5"
          aria-hidden="true"
        >
          {BLOCK_WIDTHS.map((width) => (
            <Skeleton key={width} className={`h-3.5 ${width}`} />
          ))}
        </div>
      </div>
    );
  }

  // Section-shaped skeletons sit in the same card the content will take,
  // so a whole-section load looks like the card arriving, not a stray block
  // floating on the page.
  if (variant === "rows" || variant === "panes") {
    return (
      <Card className={cn("gap-0 py-0", className)} role="status" aria-live="polite">
        <span className="sr-only">{message}</span>
        <div className="border-b px-6 py-4">
          <Skeleton className="h-5 w-44" />
        </div>
        <div className="px-6 py-5">
          {variant === "panes" ? <PanesSkeleton /> : <RowsSkeleton />}
        </div>
      </Card>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className={`flex flex-col gap-2 ${className}`}
    >
      <span className="sr-only">{message}</span>
      <div className="flex flex-col gap-2" aria-hidden="true">
        <Skeleton className="h-3.5 w-1/3" />
        <Skeleton className="h-3.5 w-1/5" />
      </div>
    </div>
  );
}

export function PageLoading({ message = "Loading…" }) {
  return (
    <main className="flex min-h-[60vh] w-full items-center justify-center p-6">
      <LoadingState
        message={message}
        centered
        className="max-w-[420px] rounded-xl bg-card px-8 py-10"
      />
    </main>
  );
}
