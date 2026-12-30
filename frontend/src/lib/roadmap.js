// Presentation only: use existing prerequisite edges and required levels unchanged.
export function buildRoadmap(graph, requirements, levels) {
  const required = new Map(requirements.map(r => [r.skill, r.required_level]));
  const incoming = new Map(graph.nodes.map(n => [n.id, []]));
  graph.links.filter(e => e.kind === "requires").forEach(e => incoming.get(e.target)?.push(e));
  const pending = [...required.keys()];
  const visited = new Set();
  while (pending.length) {
    const id = pending.pop();
    if (visited.has(id)) continue;
    visited.add(id);
    for (const edge of incoming.get(id) || []) {
      required.set(edge.source, Math.max(required.get(edge.source) || 0, edge.required_level));
      pending.push(edge.source);
    }
  }
  const nodes = graph.nodes.filter(n => required.has(n.id)).map(n => ({ ...n,
    required: required.get(n.id), current: levels[n.id] || 0,
    met: (levels[n.id] || 0) >= required.get(n.id),
    unlocked: (incoming.get(n.id) || []).every(e => (levels[e.source] || 0) >= e.required_level),
  })).sort((a, b) => a.tier - b.tier || a.label.localeCompare(b.label));
  return { nodes, links: graph.links.filter(e => e.kind === "requires" && required.has(e.source) && required.has(e.target)) };
}

export function layoutRoadmap(nodes) {
  const groups = Map.groupBy ? Map.groupBy(nodes, n => n.tier) : nodes.reduce((m, n) => m.set(n.tier, [...(m.get(n.tier) || []), n]), new Map());
  const positions = new Map();
  const columns = Math.min(3, Math.max(1, ...[...groups.values()].map(g => g.length)));
  const width = columns * 244 + 24;
  let y = 24;
  for (const [, group] of [...groups].sort(([a], [b]) => a - b)) {
    group.forEach((n, i) => positions.set(n.id, { x: 24 + (i % columns) * 244, y: y + Math.floor(i / columns) * 120 }));
    y += Math.ceil(group.length / columns) * 120 + 32;
  }
  return { positions, width, height: Math.max(160, y) };
}
