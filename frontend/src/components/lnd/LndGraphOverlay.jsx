import { memo, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import GraphView from "../graph/GraphView";
import { apiGet } from "../../api/client";

/* Full-screen skill-graph overlay opened from the L&D dashboard. The D3
   graph now lives ONLY here for L&D users, the employee workspace
   (DevelopmentPage) replaced it for employees. */

const SavedGraphView = memo(GraphView, (previous, next) =>
  previous.graphData === next.graphData &&
  previous.derived === next.derived &&
  Object.keys(next.state).every((key) => previous.state[key] === next.state[key]));

export default function LndGraphOverlay({ spec, onClose }) {
  const [graphData, setGraphData] = useState(null);

  useEffect(() => {
    apiGet("/analysis/graph")
      .then((data) => {
        const nodeById = Object.create(null);
        data.nodes.forEach((n) => (nodeById[n.id] = n));
        setGraphData({ ...data, nodeById });
      })
      .catch((error) =>
        console.error("Unable to load skill graph:", error),
      );
  }, []);

  // Topological adjacency for GraphView's internal helpers (unused in the
  // L&D view, but the component expects the prop shape).
  const derived = useMemo(() => {
    if (!graphData) return null;
    const outAdj = {};
    const inAdj = {};
    graphData.nodes.forEach((n) => {
      outAdj[n.id] = [];
      inAdj[n.id] = [];
    });
    graphData.links.forEach((l) => {
      if (l.kind !== "requires") return;
      outAdj[l.source].push(l.target);
      inAdj[l.target].push(l.source);
    });
    return { outAdj, inAdj, topo: [], topoIndex: {} };
  }, [graphData]);

  if (!spec) return null;

  return (
    <div
      className="fixed inset-0 z-60 flex flex-col bg-background/60 backdrop-blur-sm"
      role="dialog"
      aria-label="Skill graph"
    >
      <div className="relative flex items-center justify-between gap-4 border-b bg-card px-5 pb-3 pt-4">
        <div className="min-w-0">
          <strong className="block truncate text-base font-semibold tracking-tight">
            {spec.title}
          </strong>
          {spec.subtitle && (
            <span className="mt-0.5 block text-xs font-medium text-muted-foreground">
              {spec.subtitle}
            </span>
          )}
        </div>
        <Button type="button" variant="outline" size="sm" onClick={onClose}>
          Close
        </Button>
      </div>
      {(spec.legend?.length > 0 || spec.gradient?.length > 0) && (
        <div className="flex flex-wrap items-center justify-center gap-4 border-b bg-card px-6 py-2">
          {spec.gradient?.length > 0 && (
            <span className="inline-flex items-center gap-2 text-xs font-medium text-muted-foreground">
              <span>{spec.gradient[0][1]}</span>
              <span
                className="h-2.5 w-28 rounded-sm"
                style={{
                  background: `linear-gradient(90deg, ${spec.gradient
                    .map(([color]) => color)
                    .join(", ")})`,
                }}
              />
              <span>{spec.gradient[spec.gradient.length - 1][1]}</span>
            </span>
          )}
          {spec.legend?.map(([cls, label]) => (
            <span
              key={cls}
              className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground"
            >
              <span className={`dot ${cls}`} />
              {label}
            </span>
          ))}
        </div>
      )}
      <div className="relative min-h-0 flex-1" id="app">
        {graphData && (
          <SavedGraphView
            graphData={graphData}
            derived={derived}
            state={{
              currentView: "lnd",
              employees: [],
              lndGraphSpec: spec,
            }}
            setters={{}}
          />
        )}
      </div>
    </div>
  );
}
