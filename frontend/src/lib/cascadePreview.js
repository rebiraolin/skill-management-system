/* Client-side mirror of backend cascade.py#apply_cascade, PREVIEW ONLY.
   The /analysis/cascade-batch endpoint stays the authority for persistence;
   this exists so employees see "Also sets: Python → 3" before saving.

   Same policy as the backend:
   - Setting a skill to N > 0: bump every requires-predecessor below the
     edge's required level (transitively). Lowering also drops successors
     that no longer have their prerequisites met.
   - Setting to 0 removes the skill and cascades the same way downstream.
   Only 'requires' edges participate, matching the backend exactly. */

const requiredLevel = (link) => Number(link.required_level) || 1;

function recordChange(changes, skill, nextLevel, oldLevel, isDirect, reason) {
  const existing = changes.find((change) => change.skill === skill);
  if (existing) {
    // Mirror the backend: cascade-up only raises a previously recorded
    // change, cascade-down only zeroes it. Never both on one skill.
    if (nextLevel === 0) {
      existing.newLevel = 0;
      existing.reason = reason;
    } else if (nextLevel > existing.newLevel) {
      existing.newLevel = nextLevel;
      existing.reason = reason;
    }
    return;
  }
  changes.push({
    skill,
    newLevel: nextLevel,
    oldLevel,
    isDirect,
    reason,
  });
}

export function previewCascade(links, levels, skill, newLevel) {
  const finalLevels = { ...levels };
  const changes = [];
  const oldLevel = finalLevels[skill] || 0;

  const predsOf = (id) =>
    links
      .filter((l) => l.kind === "requires" && l.target === id)
      .map((l) => [l.source, requiredLevel(l)]);
  const succsOf = (id) =>
    links
      .filter((l) => l.kind === "requires" && l.source === id)
      .map((l) => [l.target, requiredLevel(l)]);

  const cascadeUp = (node) => {
    for (const [pred, required] of predsOf(node)) {
      const current = finalLevels[pred] || 0;
      if (current < required) {
        finalLevels[pred] = required;
        recordChange(
          changes,
          pred,
          required,
          current,
          false,
          `auto-bumped as prerequisite of "${node}" (requires level ${required})`,
        );
        cascadeUp(pred);
      }
    }
  };

  const cascadeDown = (node) => {
    const nodeLevel = finalLevels[node] || 0;
    for (const [succ, required] of succsOf(node)) {
      const succLevel = finalLevels[succ] || 0;
      if (succLevel === 0) continue;
      if (nodeLevel < required) {
        delete finalLevels[succ];
        recordChange(
          changes,
          succ,
          0,
          succLevel,
          false,
          `removed because prerequisite "${node}" fell below required level ${required}`,
        );
        cascadeDown(succ);
      }
    }
  };

  if (newLevel <= 0) {
    if (oldLevel > 0) {
      delete finalLevels[skill];
      recordChange(changes, skill, 0, oldLevel, true, "skill removed");
    }
    cascadeDown(skill);
  } else {
    if (newLevel !== oldLevel) {
      finalLevels[skill] = newLevel;
      recordChange(changes, skill, newLevel, oldLevel, true, "level set");
    }
    if (newLevel < oldLevel) cascadeDown(skill);
    cascadeUp(skill);
  }

  return { changes, finalLevels };
}

/* Fold a whole draft like the backend's apply_batch_cascade: edits applied
   one at a time in prerequisite order (callers pass a topo index when they
   have one; insertion order is a fine fallback). Returns only the cascade
   (non-direct) changes plus the combined final levels, the direct edits
   are the draft itself. */
export function previewBatchCascade(links, levels, edits, orderIndex = null) {
  const orderedKeys = Object.keys(edits).sort((a, b) => {
    if (!orderIndex) return 0;
    return (orderIndex[a] ?? 0) - (orderIndex[b] ?? 0);
  });

  let finalLevels = { ...levels };
  const cascadeChanges = new Map();
  for (const skill of orderedKeys) {
    const result = previewCascade(links, finalLevels, skill, edits[skill]);
    finalLevels = result.finalLevels;
    for (const change of result.changes) {
      if (change.isDirect) continue;
      const existing = cascadeChanges.get(change.skill);
      if (!existing || change.newLevel > existing.newLevel) {
        cascadeChanges.set(change.skill, change);
      }
    }
  }

  /* Mirror the backend's apply_batch_cascade rejection rule: an edit whose
     final level no longer matches what was requested conflicts with another
     edited skill's prerequisites. Surfaced BEFORE saving so the draft can be
     fixed without a round trip. */
  const conflicts = orderedKeys
    .filter((skill) => (finalLevels[skill] || 0) !== edits[skill])
    .map((skill) => ({
      skill,
      requested: edits[skill],
      final: finalLevels[skill] || 0,
    }));

  return { changes: [...cascadeChanges.values()], finalLevels, conflicts };
}
