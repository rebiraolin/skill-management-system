import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  computeDerivedLevels,
  effectiveAspectLevel,
  mergeEffectiveLevels,
  sharedAspectWarnings,
  validateAspectList,
} from "./aspects.js";

const grouped = {
  python: [
    { parent: "python", aspect: "oop", weight: 0.6 },
    { parent: "python", aspect: "err", weight: 0.4 },
  ],
  go: [{ parent: "go", aspect: "err", weight: 1 }],
};

describe("aspects", () => {
  it("derives the weighted average on the 0..5 float scale", () => {
    const derived = computeDerivedLevels({ oop: 3, err: 5 }, {}, grouped);
    assert.equal(derived.python, 3.8);
  });

  it("keeps contextual levels scoped to their parent (no Go leakage)", () => {
    const merged = mergeEffectiveLevels(
      { oop: 3, err: 0 },
      { "python::err": 5 },
      grouped,
    );
    assert.equal(merged.python, 3.8);
    assert.equal(merged.go ?? 0, 0);
  });

  it("falls back to the global level before any contextual edit", () => {
    assert.equal(effectiveAspectLevel("err", "python", { err: 4 }, {}, {}), 4);
  });

  it("flags shared aspects so admins can clone them", () => {
    assert.deepEqual(sharedAspectWarnings(grouped), { err: ["go", "python"] });
  });

  it("rejects weights that do not sum to 1", () => {
    assert.match(
      validateAspectList([
        { aspect: "oop", weight: 0.5 },
        { aspect: "err", weight: 0.3 },
      ]),
      /sum to/,
    );
    assert.equal(
      validateAspectList([
        { aspect: "oop", weight: 0.6 },
        { aspect: "err", weight: 0.4 },
      ]),
      "",
    );
  });

  it("omits zero derivations so new users see no skills", () => {
    assert.deepEqual(computeDerivedLevels({}, {}, grouped), {});
    assert.ok(!("python" in mergeEffectiveLevels({}, {}, grouped)));
  });
});
