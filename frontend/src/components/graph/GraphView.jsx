import { useCallback, useEffect, useRef } from "react";
import * as d3 from "d3";
import { contrastText, shade } from "@/lib/chartTheme";

const groupBy = (arr, fn) =>
  arr.reduce((acc, item) => {
    const key = fn(item);
    if (!acc[key]) acc[key] = [];
    acc[key].push(item);
    return acc;
  }, {});

const wrapText = (text, maxChars) => {
  if (!text) return [""];
  const words = String(text).split(/\s+/);
  const lines = [];
  let line = "";
  for (const word of words) {
    if (line && (line + " " + word).length > maxChars) {
      lines.push(line);
      line = word;
    } else {
      line = line ? line + " " + word : word;
    }
  }
  if (line) lines.push(line);
  return lines.length ? lines : [""];
};

const applyNodeText = (selection, accessor) => {
  const nodeH = 44;
  selection.each(function (d) {
    const lines = wrapText(accessor(d), 24);
    const sel = d3.select(this);
    sel.attr("y", nodeH / 2 + 4 - (lines.length - 1) * 7);
    sel
      .selectAll("tspan")
      .data(lines)
      .join("tspan")
      .attr("x", 8)
      .attr("dy", (_, i) => (i === 0 ? 0 : 14))
      .text((d) => d);
  });
};

/* Discrete level fills read the --graph-level-* ramps declared in
   styles/graph.css (single source of truth, theme-reactive). */
const levelFill = (lvl) =>
  `var(--graph-level-${Math.min(Math.max(Number(lvl) || 0, 0), 5)})`;

const isEdgeInTrack = (d, track, targetId) =>
  (d.source.id === targetId || track.ancestors.has(d.source.id)) &&
  (d.target.id === targetId || track.ancestors.has(d.target.id));

export default function GraphView({ graphData, derived, state, setters }) {
  const svgRef = useRef(null);
  const fittedSpecRef = useRef(null);
  const d3State = useRef({
    svg: null,
    zoomLayer: null,
    zoom: null,
    nodeSel: null,
    edgeSel: null,
    textSel: null,
    valueSel: null,
  });

  const handleBackgroundClick = (event) => {
    if (
      event.target.tagName === "svg" ||
      event.target.classList.contains("zoom-bg")
    ) {
      if (state.currentView === "employee") {
        if (state.inspectTargetId !== null) {
          setters.setInspectTargetId(null);
          setters.setSelectedNodeId(null);
        } else if (state.selectedNodeId !== null) {
          setters.setSelectedNodeId(null);
        }
      }
    }
  };

  // Helper to calculate full prerequisite chain for a set of requirements
  const cascadeRequirements = useCallback((baseReqs) => {
    if (!derived || !baseReqs) return baseReqs || {};
    const reqs = { ...baseReqs };
    const queue = Object.keys(reqs);
    const visited = new Set(queue);

    while (queue.length) {
      const curr = queue.shift();
      const preds = derived.inAdj[curr] || [];
      preds.forEach((pred) => {
        if (!visited.has(pred)) {
          visited.add(pred);
          const link = graphData.links.find(
            (l) => l.source === pred && l.target === curr,
          );
          const reqLvl = link ? link.required_level : 1;
          if (!reqs[pred] || reqLvl > reqs[pred]) reqs[pred] = reqLvl;
          queue.push(pred);
        }
      });
    }
    return reqs;
  }, [derived, graphData.links]);

  useEffect(() => {
    if (!graphData || !svgRef.current || d3State.current.svg) return;

    const app = document.getElementById("app");
    const svg = d3.select(svgRef.current);
    svg.attr("width", app.clientWidth).attr("height", app.clientHeight);

    const zoomLayer = svg.append("g");
    const zoom = d3
      .zoom()
      .scaleExtent([0.05, 2.5])
      .on("zoom", (ev) => zoomLayer.attr("transform", ev.transform));
    svg.call(zoom);
    d3State.current = { svg, zoomLayer, zoom };

    zoomLayer
      .append("rect")
      .attr("class", "zoom-bg")
      .attr("width", 20000)
      .attr("height", 20000)
      .attr("x", -10000)
      .attr("y", -10000)
      .attr("fill", "transparent");

    const colWidth = 280,
      rowHeight = 56,
      marginLeft = 40,
      marginTop = 40;
    const maxTier = Math.max(...graphData.nodes.map((n) => n.tier || 0), 0);
    const totalWidth = marginLeft * 2 + (maxTier + 1) * colWidth;
    const maxNodesInTier = Math.max(
      ...Object.values(groupBy(graphData.nodes, (n) => n.tier)).map(
        (g) => g.length,
      ),
      1,
    );
    const totalHeight = marginTop * 2 + maxNodesInTier * rowHeight;

    const initScale =
      Math.min(
        (app.clientWidth - 20) / totalWidth,
        (app.clientHeight - 20) / totalHeight,
      ) * 0.85;
    const initX = (app.clientWidth - totalWidth * initScale) / 2;
    const initY = Math.max(
      10,
      (app.clientHeight - totalHeight * initScale) / 2,
    );
    svg.call(
      zoom.transform,
      d3.zoomIdentity.translate(initX, initY).scale(Math.max(initScale, 0.05)),
    );

    const handleResize = () =>
      svg.attr("width", app.clientWidth).attr("height", app.clientHeight);
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, [graphData]);

  const getLevelFor = useCallback(
    (empId, nodeId) =>
      state.employees.find((e) => e.id === empId)?.skills[nodeId] || 0,
    [state.employees],
  );
  const getReadinessFor = useCallback((emp, nodeId) => {
    if (!derived) return { status: "locked", text: "" };
    const employeeSkills = emp?.skills || {};
    const incoming = graphData.links.filter(
      (l) => l.target === nodeId && l.kind === "requires",
    );
    if (!incoming.length) return { status: "unlocked", text: "" };
    let acquired = 0;
    incoming.forEach((l) => {
      if ((employeeSkills[l.source] || 0) >= l.required_level) acquired++;
    });
    if (acquired === incoming.length) return { status: "unlocked", text: "" };
    if (acquired > 0)
      return {
        status: "partially-ready",
        text: ` [${acquired}/${incoming.length}]`,
      };
    return { status: "locked", text: "" };
  }, [derived, graphData.links]);

  const getGapEffReq = useCallback(() => {
    const role = state.roles.find((r) => r.id === state.gapRoleId);
    if (!role) return {};

    let baseReqs = {};
    if (
      state.selectedPlanIndices.size > 0 &&
      state.currentRolePlans.length > 0 &&
      !state.previewAll
    ) {
      state.selectedPlanIndices.forEach((idx) => {
        state.currentRolePlans[idx]?.requirements?.forEach((req) => {
          if (!baseReqs[req.skill] || req.required_level > baseReqs[req.skill])
            baseReqs[req.skill] = req.required_level;
        });
      });
    } else {
      baseReqs = { ...role.mandatory };
    }

    // Cascade the requirements to include all prerequisites
    return cascadeRequirements(baseReqs);
  }, [state, cascadeRequirements]);

  useEffect(() => {
    if (!graphData || !derived || !d3State.current.zoomLayer) return;
    const { zoomLayer } = d3State.current;
    const nodeW = 220,
      nodeH = 44;

    graphData.nodes.forEach((n) => {
      n.x = 40 + n.tier * 280;
      n.y = 40;
    });

    const edgeData = graphData.links.map((l) => ({
      source: graphData.nodeById[l.source],
      target: graphData.nodeById[l.target],
      kind: l.kind,
      required_level: l.required_level,
    }));
    const edgeSel = zoomLayer.select("g.edges").size()
      ? zoomLayer.select("g.edges")
      : zoomLayer.append("g").attr("class", "edges");
    edgeSel
      .selectAll("path")
      .data(edgeData)
      .join("path")
      .attr("class", (d) => `edge ${d.kind === "related" ? "related" : ""}`);

    const nodeSel = zoomLayer.select("g.nodes").size()
      ? zoomLayer.select("g.nodes")
      : zoomLayer.append("g").attr("class", "nodes");
    const nodeGroups = nodeSel
      .selectAll("g.node")
      .data(graphData.nodes)
      .join("g")
      .attr("class", "node locked");
    nodeGroups.selectAll("*").remove();

    nodeGroups.append("g").attr("class", "node-fills-dynamic");
    nodeGroups
      .append("rect")
      .attr("class", "node-fill-left")
      .attr("width", nodeW / 2)
      .attr("height", nodeH);
    nodeGroups
      .append("rect")
      .attr("class", "node-fill-right")
      .attr("x", nodeW / 2)
      .attr("width", nodeW / 2)
      .attr("height", nodeH);
    nodeGroups
      .append("rect")
      .attr("class", "node-border")
      .attr("width", nodeW)
      .attr("height", nodeH);
    const textSel = nodeGroups
      .append("text")
      .attr("class", "node-text")
      .attr("x", 8);
    const valueSel = nodeGroups
      .append("text")
      .attr("class", "node-value")
      .attr("x", 8);

    d3State.current.nodeSel = nodeGroups;
    d3State.current.edgeSel = edgeSel.selectAll("path");
    d3State.current.textSel = textSel;
    d3State.current.valueSel = valueSel;

    nodeGroups.on("click", (ev, d) => {
      ev.stopPropagation();
      if (state.currentView === "employee") setters.setSelectedNodeId(d.id);
    });
    nodeGroups.on("contextmenu", (ev, d) => {
      ev.preventDefault();
      ev.stopPropagation();
      if (state.currentView === "employee")
        state.inspectTargetId === d.id
          ? setters.setInspectTargetId(null)
          : setters.openInspect(d.id);
    });

    const updateGraph = () => {
      if (!d3State.current.nodeSel) return;
      const ns = d3State.current.nodeSel,
        es = d3State.current.edgeSel,
        ts = d3State.current.textSel;
      const hasSelectedPlans =
        state.gapInspectMode &&
        state.selectedPlanIndices.size > 0 &&
        !state.previewAll;
      const gapEffReq = state.currentView === "gap" ? getGapEffReq() : null;

      // Calculate cascaded requirements for Job View
      const jobRole =
        state.currentView === "job"
          ? state.roles.find((r) => r.id === state.selectedRoleId)
          : null;
      const jobEffReq = jobRole ? cascadeRequirements(jobRole.mandatory) : null;

      /* Fixed slot order anchored on the theme ramp; slot identity is
         compared by string equality for edge intersections. */
      const previewColors = [
        "var(--primary)",
        "var(--chart-1)",
        "var(--chart-2)",
        "var(--chart-3)",
        "var(--chart-4)",
        "var(--chart-5)",
        "color-mix(in oklab, var(--chart-1) 60%, black)",
        "color-mix(in oklab, var(--chart-5) 65%, var(--card))",
      ];
      let previewSkillMap = {};
      if (
        state.currentView === "gap" &&
        state.previewAll &&
        state.currentRolePlans.length > 0
      ) {
        state.currentRolePlans.forEach((plan, idx) => {
          const color = previewColors[idx % previewColors.length];
          const pathNodes = new Set();

          if (plan.requirements) {
            plan.requirements.forEach((req) => pathNodes.add(req.skill));
          }
          if (plan.per_requirement) {
            plan.per_requirement.forEach((pr) => {
              if (pr.track && pr.track.ancestors) {
                pr.track.ancestors.forEach((a) => pathNodes.add(a));
              }
            });
          }

          pathNodes.forEach((skillId) => {
            if (!previewSkillMap[skillId]) previewSkillMap[skillId] = new Set();
            previewSkillMap[skillId].add(color);
          });
        });
      }

      graphData.nodes.forEach((n) => {
        let displayText;
        if (state.currentView === "employee") {
          const lvl = getLevelFor(state.selectedEmployeeId, n.id);
          const readiness = getReadinessFor(
            state.employees.find((e) => e.id === state.selectedEmployeeId),
            n.id,
          );
          n.status = lvl > 0 ? `level-${lvl}` : readiness.status;
          displayText = lvl > 0 ? n.label : n.label + readiness.text;
        } else if (state.currentView === "job") {
          const req = jobEffReq?.[n.id];
          n.status = req
            ? `level-${req}`
            : jobRole.alternative_groups?.some((g) =>
                  g.options.some((o) => o.skills[n.id] !== undefined),
                )
              ? "alternative"
              : "locked";
          displayText = n.label;
        } else if (state.currentView === "gap") {
          const gapReq = gapEffReq[n.id];
          if (gapReq) {
            n.status = `level-${gapReq}`;
            n.gap = (getLevelFor(state.gapEmployeeId, n.id) || 0) < gapReq;
          } else {
            const isAlt = state.roles
              .find((r) => r.id === state.gapRoleId)
              ?.alternative_groups?.some((g) =>
                g.options.some((o) => o.skills[n.id] !== undefined),
              );
            n.status = isAlt ? "alternative" : "locked";
            n.gap = false;
          }
          displayText = n.label;
        } else if (state.currentView === "lnd") {
          // L&D overlay: every stat section ships its own visualization spec
          // (per-skill color class + optional gap marking + edge highlight).
          const spec = state.lndGraphSpec;
          if (spec) {
            // Continuous specs carry colors, not classes, colored nodes
            // must escape the dim state or the inline fill renders at 15%.
            n.status =
              spec.levels?.[n.id] ||
              (spec.colors?.[n.id]
                ? "locked"
                : spec.dimOthers
                  ? "dim"
                  : "locked");
            n.gap = spec.gap ? spec.gap.has(n.id) : false;
          } else {
            n.status = "locked";
            n.gap = false;
          }
          displayText = n.label;
        }
        n.displayText = displayText;
      });
      applyNodeText(ts, (d) => d.displayText);

      // L&D overlay value line: the per-skill number behind the stat
      // (e.g. "5/12 employees meet this requirement", "23 pts", "3 roles").
      const lndValues =
        state.currentView === "lnd" ? state.lndGraphSpec?.values : null;
      d3State.current.valueSel?.each(function (d) {
        const value = lndValues?.[d.id] || "";
        const sel = d3.select(this);
        if (!value) {
          sel.text("").attr("y", null);
          return;
        }
        const labelLines = wrapText(d.displayText, 24).length;
        sel
          .text(value)
          .attr("y", 26 + (labelLines - 1) * 7 + 11);
      });

      const planMissingSet = new Set(),
        planTargetSet = new Set();
      if (state.currentView === "gap" && hasSelectedPlans) {
        state.selectedPlanIndices.forEach((idx) => {
          const plan = state.currentRolePlans[idx];
          if (plan) {
            plan.missingIds.forEach((tid) => planMissingSet.add(tid));
            plan.unmetTargets.forEach((tid) => planTargetSet.add(tid));
          }
        });
      }
      const trackAncestors = new Set();
      let currentTrack = null;
      if (
        state.currentView === "employee" &&
        state.inspectTargetId &&
        state.currentTracks.length
      ) {
        currentTrack = state.currentTracks[0];
        currentTrack?.ancestors.forEach((tid) => trackAncestors.add(tid));
      }

      const groupedByTier = groupBy(graphData.nodes, (n) => n.tier);
      Object.values(groupedByTier).forEach((tierList) => {
        tierList.sort((a, b) => {
          const score = (tid) => {
            const lndSpec = state.lndGraphSpec;
            if (
              state.currentView === "lnd" &&
              (lndSpec?.levels || lndSpec?.colors)
            ) {
              // Highlighted skills gather at the top of their tier.
              return lndSpec.levels?.[tid] || lndSpec.colors?.[tid] ? -1 : 5;
            }
            if (state.currentView === "employee" && state.inspectTargetId) {
              if (tid === state.inspectTargetId) return -1;
              if (trackAncestors.has(tid)) return 0;
            }

            // Search no longer reorders tiers (was major lag source, sorting + y transitions on every keystroke).
            // Matching nodes are highlighted via panel list only; graph stays stable.

            if (state.currentView === "gap" && hasSelectedPlans) {
              if (planTargetSet.has(tid)) return -1;
              if (planMissingSet.has(tid)) return 0;
            }
            if (
              state.currentView === "gap" &&
              state.previewAll &&
              previewSkillMap[tid]
            )
              return -1;
            const st = graphData.nodeById[tid].status;
            if (st.startsWith("level-")) return 1;
            if (st === "alternative") return 2;
            if (st === "unlocked") return 3;
            if (st === "partially-ready") return 4;
            return 5;
          };
          return score(a.id) - score(b.id);
        });
        tierList.forEach((n, index) => {
          n.y = 40 + index * 56;
        });
      });

      ns.attr("class", (d) => {
        let cls = "node";
        if (state.currentView === "employee") {
          const lvl = getLevelFor(state.selectedEmployeeId, d.id);
          if (state.inspectTargetId) {
            if (d.id === state.inspectTargetId) cls += " inspect-target";
            else if (trackAncestors.has(d.id))
              cls +=
                lvl > 0 ? ` level-${Math.min(lvl, 5)}` : " inspect-missing";
            else cls += " dim";
          } else {
            cls += lvl > 0 ? ` level-${Math.min(lvl, 5)}` : ` ${d.status}`;
          }
        } else if (state.currentView === "gap" && hasSelectedPlans) {
          if (planTargetSet.has(d.id)) cls += " inspect-target";
          else if (planMissingSet.has(d.id)) cls += " inspect-missing";
          else cls += " dim";
        } else if (state.currentView === "gap" && state.previewAll) {
          cls += previewSkillMap[d.id] ? " level-1" : " dim";
        } else if (state.currentView === "gap") {
          cls += ` ${d.status}`;
          if (d.gap) cls += " gap";
        } else if (state.currentView === "lnd") {
          cls += ` ${d.status}`;
          if (d.gap) cls += " gap";
        } else {
          cls += ` ${d.status}`;
        }
        if (state.currentView === "employee" && state.debouncedSearch.trim()) {
          const q = state.debouncedSearch.trim().toLowerCase();
          if (d.label.toLowerCase().includes(q)) cls += " search-hit";
        }
        return cls;
      })
        .transition()
        .duration(450)
        .ease(d3.easeCubicOut)
        .attr("transform", (d) => `translate(${d.x},${d.y})`);

      ns.each(function (d) {
        const dynFills = d3.select(this).select(".node-fills-dynamic");
        const leftRect = d3.select(this).select(".node-fill-left");
        const rightRect = d3.select(this).select(".node-fill-right");
        const border = d3.select(this).select(".node-border");
        const text = d3.select(this).select(".node-text");

        dynFills.selectAll("rect").remove();

        if (state.currentView === "gap" && state.previewAll) {
          if (previewSkillMap[d.id]) {
            const colors = Array.from(previewSkillMap[d.id]);
            const sliceWidth = nodeW / colors.length;

            leftRect.style("display", "none");
            rightRect.style("display", "none");

            colors.forEach((color, i) => {
              dynFills
                .append("rect")
                .attr("x", i * sliceWidth)
                .attr("width", sliceWidth)
                .attr("height", nodeH)
                .attr("fill", color);
            });

            border.style("stroke", "var(--foreground)").style("stroke-width", "2px");
            text.style("fill", "var(--foreground)");
          } else {
            leftRect.style("display", null).style("fill", "var(--secondary)");
            rightRect.style("display", null).style("fill", "var(--secondary)");
            border.style("stroke", null).style("stroke-width", null);
            text.style("fill", "var(--muted-foreground)");
          }
        } else {
          leftRect.style("display", null);
          rightRect.style("display", null);

          if (
            state.currentView === "gap" &&
            !hasSelectedPlans &&
            !state.previewAll &&
            gapEffReq[d.id]
          ) {
            const empLvl = getLevelFor(state.gapEmployeeId, d.id);
            leftRect.style("fill", levelFill(empLvl));
            rightRect.style("fill", levelFill(gapEffReq[d.id]));
            border.style("stroke", null).style("stroke-width", null);
            text.style(
              "fill",
              empLvl <= 3 || gapEffReq[d.id] <= 3
                ? "var(--foreground)"
                : "#ffffff",
            );
          } else {
            leftRect.style("fill", null);
            rightRect.style("fill", null);
            border.style("stroke", null).style("stroke-width", null);
            text.style("fill", null);
          }
        }

        // L&D continuous coloring: an interpolated inline fill overrides the
        // discrete ramp class; text/ border derive from the fill's contrast.
        if (state.currentView === "lnd") {
          const color = state.lndGraphSpec?.colors?.[d.id];
          const valueText = d3.select(this).select(".node-value");
          if (color) {
            leftRect.style("display", null).style("fill", color);
            rightRect.style("display", null).style("fill", color);
            border.style("stroke", shade(color, -0.3)).style("stroke-width", "2px");
            text.style("fill", contrastText(color));
            valueText.style("fill", contrastText(color));
          } else {
            leftRect.style("fill", null);
            rightRect.style("fill", null);
            border.style("stroke", null).style("stroke-width", null);
            text.style("fill", null);
            valueText.style("fill", null);
          }
        }
      });

      es.each(function (d) {
        const edge = d3.select(this);
        edge.style("stroke", null).style("stroke-width", null);

        if (state.currentView === "gap" && state.previewAll) {
          const srcColors = previewSkillMap[d.source.id];
          const tgtColors = previewSkillMap[d.target.id];
          if (srcColors && tgtColors) {
            const intersection = Array.from(srcColors).filter((c) =>
              tgtColors.has(c),
            );
            if (intersection.length === 1) {
              edge
                .style("stroke", intersection[0])
                .style("stroke-width", "2.5px");
            } else if (intersection.length > 1) {
              edge
                .style("stroke", "var(--foreground)")
                .style("stroke-width", "2.5px");
            }
          }
        }
      });

      es.attr("class", (d) => {
        if (state.currentView === "employee" && state.inspectTargetId) {
          if (d.kind === "related") return "edge dim related";
          return currentTrack &&
            isEdgeInTrack(d, currentTrack, state.inspectTargetId)
            ? "edge inspect-edge"
            : "edge dim";
        }
        if (state.currentView === "gap" && hasSelectedPlans) {
          return planMissingSet.has(d.source.id) &&
            (planMissingSet.has(d.target.id) || planTargetSet.has(d.target.id))
            ? "edge inspect-edge"
            : "edge dim";
        }
        if (state.currentView === "gap" && state.previewAll) {
          const srcColors = previewSkillMap[d.source.id];
          const tgtColors = previewSkillMap[d.target.id];
          if (
            srcColors &&
            tgtColors &&
            Array.from(srcColors).filter((c) => tgtColors.has(c)).length > 0
          ) {
            return "edge";
          }
          return "edge dim";
        }
        if (state.currentView === "lnd") {
          const highlight = state.lndGraphSpec?.highlight;
          if (highlight) {
            return highlight.has(d.source.id) && highlight.has(d.target.id)
              ? "edge inspect-edge"
              : "edge dim";
          }
          return "edge dim";
        }
        if (state.currentView !== "employee") return "edge dim";
        return `edge ${d.kind === "related" ? "related" : ""}`;
      })
        .classed(
          "active",
          (d) =>
            state.currentView === "employee" &&
            !state.inspectTargetId &&
            d.kind !== "related" &&
            getLevelFor(state.selectedEmployeeId, d.source.id) > 0 &&
            getLevelFor(state.selectedEmployeeId, d.target.id) > 0,
        )
        .classed(
          "ready",
          (d) =>
            state.currentView === "employee" &&
            !state.inspectTargetId &&
            d.kind !== "related" &&
            getLevelFor(state.selectedEmployeeId, d.source.id) >=
              d.required_level &&
            graphData.nodeById[d.target.id].status === "unlocked",
        )
        .classed(
          "dim",
          (d) =>
            state.currentView === "employee" &&
            !state.inspectTargetId &&
            d.kind !== "related" &&
            getLevelFor(state.selectedEmployeeId, d.source.id) <
              d.required_level,
        )
        .transition()
        .duration(450)
        .ease(d3.easeCubicOut)
        .attr("d", (d) => {
          const x1 = d.source.x + 220,
            y1 = d.source.y + 22,
            x2 = d.target.x,
            y2 = d.target.y + 22,
            mx = (x1 + x2) / 2;
          return `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
        });
    };

    updateGraph();

    // L&D overlay: zoom in so the highlighted skills fill the viewport with
    // as little outside context as possible. Runs once per spec (not on
    // every re-render, which would fight the user's panning).
    const spec = state.lndGraphSpec;
    if (
      state.currentView === "lnd" &&
      (spec?.levels || spec?.colors) &&
      fittedSpecRef.current !== spec
    ) {
      fittedSpecRef.current = spec;
      const highlighted = graphData.nodes.filter(
        (n) => spec.levels?.[n.id] || spec.colors?.[n.id],
      );
      if (highlighted.length) {
        const pad = 70;
        const minX = d3.min(highlighted, (n) => n.x) - pad;
        const maxX = d3.max(highlighted, (n) => n.x + 220) + pad;
        const minY = d3.min(highlighted, (n) => n.y) - pad;
        const maxY = d3.max(highlighted, (n) => n.y + 44) + pad;
        const app = document.getElementById("app");
        const scale = Math.min(
          app.clientWidth / Math.max(maxX - minX, 1),
          app.clientHeight / Math.max(maxY - minY, 1),
          1.2,
        );
        const clamped = Math.max(scale, 0.15);
        const tx = (app.clientWidth - (maxX - minX) * clamped) / 2 - minX * clamped;
        const ty = (app.clientHeight - (maxY - minY) * clamped) / 2 - minY * clamped;
        d3State.current.svg
          .transition()
          .duration(550)
          .ease(d3.easeCubicOut)
          .call(
            d3State.current.zoom.transform,
            d3.zoomIdentity.translate(tx, ty).scale(clamped),
          );
      }
    }
  }, [
    graphData,
    derived,
    state,
    setters,
    cascadeRequirements,
    getGapEffReq,
    getLevelFor,
    getReadinessFor,
  ]);

  return <svg ref={svgRef} onClick={handleBackgroundClick}></svg>;
}
