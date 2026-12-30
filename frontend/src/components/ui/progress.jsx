import { ProgressBar } from "react-aria-components";
import { cn } from "@/lib/utils";

function Progress({ className, value, maxValue = 100, ...props }) {
  return (
    <ProgressBar
      data-slot="progress"
      value={value}
      maxValue={maxValue}
      className={cn("flex w-full flex-col gap-1.5", className)}
      {...props}
    >
      {({ percentage }) => (
        <div className="h-2 w-full overflow-hidden rounded-full bg-primary/20">
          <div
            className="h-full w-full flex-1 bg-primary transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)]"
            style={{ transform: `translateX(-${100 - (percentage || 0)}%)` }}
          />
        </div>
      )}
    </ProgressBar>
  );
}

export { Progress };
