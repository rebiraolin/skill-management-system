import { useContext, useMemo, useId, createContext } from "react";
import { ResponsiveContainer, Tooltip, Legend } from "recharts";
import { cn } from "@/lib/utils";

/* Lean implementation of the shadcn chart primitives for recharts:
   ChartContainer wires a config ({ key: { label, color } }) into CSS
   variables (--color-{key}) and a consistent sizing container;
   ChartTooltipContent / ChartLegendContent render themed overlays. */

const ChartContext = createContext(null);
const ChartStyleContext = createContext({ config: {} });

export function useChart() {
  const ctx = useContext(ChartContext);
  if (!ctx) throw new Error("useChart must be used within a <ChartContainer />");
  return ctx;
}

function ChartStyle({ id, config }) {
  const colorConfig = Object.entries(config).filter(([, v]) => v?.color);
  if (!colorConfig.length) return null;
  const css = `[data-chart=${id}] {\n${colorConfig
    .map(([key, item]) => `  --color-${key}: ${item.color};`)
    .join("\n")}\n}`;
  return <style dangerouslySetInnerHTML={{ __html: css }} />;
}

function ChartContainer({
  id,
  className,
  children,
  config = {},
  ...props
}) {
  const uniqueId = useId();
  const chartId = `chart-${id || uniqueId.replace(/[:]/g, "")}`;

  const contextValue = useMemo(
    () => ({ id: chartId, config }),
    [chartId, config],
  );

  return (
    <ChartContext.Provider value={contextValue}>
      <div
        data-chart={chartId}
        data-slot="chart"
        className={cn(
          "flex aspect-video justify-center text-xs [&_.recharts-cartesian-axis-tick_text]:fill-muted-foreground [&_.recharts-cartesian-grid_line[stroke='#ccc']]:stroke-border/60 [&_.recharts-curve.recharts-tooltip-cursor]:stroke-border [&_.recharts-surface]:outline-none",
          className,
        )}
        {...props}
      >
        <ChartStyle id={chartId} config={config} />
        <ResponsiveContainer>{children}</ResponsiveContainer>
      </div>
    </ChartContext.Provider>
  );
}

function ChartTooltip({ ...props }) {
  return (
    <Tooltip
      cursor={{ stroke: "var(--border)", strokeWidth: 1 }}
      wrapperClassName="!outline-none"
      {...props}
    />
  );
}

function ChartTooltipContent({
  active,
  payload,
  className,
  label,
  labelFormatter,
  formatter,
  nameKey,
  labelKey,
  hideLabel = false,
  hideIndicator = false,
  indicator = "dot",
}) {
  const { config } = useChart();
  const tooltipLabel = useMemo(() => {
    if (labelKey && config[labelKey]?.label !== undefined) {
      return config[labelKey].label || "";
    }
    return label;
  }, [label, labelKey, config]);

  if (!active || !payload?.length) return null;

  return (
    <div
      className={cn(
        "grid min-w-[8rem] items-start gap-1.5 rounded-lg border bg-popover px-2.5 py-1.5 text-xs shadow-xl",
        className,
      )}
    >
      {!hideLabel && tooltipLabel !== undefined && tooltipLabel !== null && (
        <div className="font-medium text-foreground">
          {labelFormatter ? labelFormatter(tooltipLabel, payload) : tooltipLabel}
        </div>
      )}
      <div className="grid gap-1.5">
        {payload.map((item, index) => {
          const key = nameKey || item.name || item.dataKey || "value";
          const itemConfig = config[item.dataKey || nameKey];
          const indicatorColor = itemConfig?.color || item.color || item.fill;
          return (
            <div
              key={item.dataKey ?? index}
              className={cn(
                "flex w-full items-center justify-between gap-4 leading-none",
                indicator === "dot" && "items-center",
              )}
            >
              <div className="flex items-center gap-1.5">
                {!hideIndicator && (
                  <span
                    className="size-2.5 shrink-0 rounded-[2px]"
                    style={{ background: indicatorColor }}
                  />
                )}
                <span className="text-muted-foreground">
                  {itemConfig?.label || key}
                </span>
              </div>
              {item.value !== undefined && item.value !== null && (
                <span className="font-mono font-medium text-foreground tabular-nums">
                  {formatter ? formatter(item.value, item) : item.value}
                </span>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function ChartLegend({ ...props }) {
  return <Legend {...props} />;
}

function ChartLegendContent({ className, payload, verticalAlign = "bottom", hideIcon = false }) {
  const { config } = useChart();
  if (!payload?.length) return null;

  return (
    <div
      className={cn(
        "flex flex-wrap items-center justify-center gap-4",
        verticalAlign === "top" ? "pb-3" : "pt-3",
        className,
      )}
    >
      {payload.map((item) => {
        const key = item.dataKey || item.value;
        const itemConfig = config[key];
        return (
          <div
            key={item.value ?? key}
            className="flex items-center gap-1.5 text-muted-foreground [&>svg]:h-3 [&>svg]:w-3"
          >
            {itemConfig?.color && !hideIcon && (
              <span
                className="size-2.5 shrink-0 rounded-[2px]"
                style={{ background: itemConfig.color }}
              />
            )}
            {itemConfig?.label || item.value}
          </div>
        );
      })}
    </div>
  );
}

export {
  ChartContainer,
  ChartStyleContext,
  ChartTooltip,
  ChartTooltipContent,
  ChartLegend,
  ChartLegendContent,
};
