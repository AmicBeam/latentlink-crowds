import { test } from "node:test";
import assert from "node:assert/strict";
import { planLayout } from "../src/layout.ts";

const base = {
  version: "1",
  defaults: {
    "web.start": "discover",
    "web.density": "normal",
    "discover.image": "visible",
  },
  features: [{ id: "discover", description: "发现" }],
};
const profile = {
  base: "1",
  overrides: { "web.start": "conversation", "web.density": "compact" },
  introduced: ["discover"],
};
const next = {
  version: "2",
  defaults: {
    ...base.defaults,
    "discover.goals": "afterResults",
    "discover.image": "hidden",
  },
  features: [
    ...base.features,
    { id: "goals", description: "在发现页查看近期关注" },
  ],
};

test("new components and untouched changes arrive without losing the user's layout", () => {
  const { candidate, conflicts, introductions } = planLayout(
    base,
    profile,
    next,
  );
  assert.deepEqual(conflicts, []);
  assert.deepEqual(
    { ...next.defaults, ...candidate.overrides },
    {
      "web.start": "conversation",
      "web.density": "compact",
      "discover.goals": "afterResults",
      "discover.image": "hidden",
    },
  );
  assert.deepEqual(
    introductions.map((x) => x.id),
    ["goals"],
  );
  assert.equal(planLayout(next, candidate, next).introductions.length, 1);
  assert.deepEqual(
    planLayout(next, { ...candidate, introduced: ["discover", "goals"] }, next)
      .introductions,
    [],
  );
});
test("conflicting edits require a decision and leave the previous profile intact", () => {
  const changed = {
    ...next,
    defaults: { ...next.defaults, "web.start": "goals" },
  };
  const pending = planLayout(base, profile, changed);
  assert.equal(pending.candidate, null);
  assert.deepEqual(
    pending.conflicts.map((c) => c.field),
    ["web.start"],
  );
  assert.deepEqual(
    planLayout(base, profile, changed, { "web.start": "keep" }).candidate
      .overrides,
    profile.overrides,
  );
  assert.deepEqual(
    planLayout(base, profile, changed, { "web.start": "follow" }).candidate
      .overrides,
    { "web.density": "compact" },
  );
  assert.equal(profile.overrides["web.start"], "conversation");
});
test("equal changes preserve an explicit choice without asking", () => {
  const aligned = {
    ...next,
    defaults: { ...next.defaults, "web.density": "compact" },
  };
  assert.deepEqual(
    planLayout(base, profile, aligned).candidate.overrides,
    profile.overrides,
  );
});
test("removed settings cannot be silently re-enabled", () => {
  const removed = structuredClone(next);
  delete removed.defaults["web.start"];
  assert.equal(
    planLayout(base, profile, removed, { "web.start": "keep" }).candidate,
    null,
  );
  assert.deepEqual(
    planLayout(base, profile, removed, { "web.start": "follow" }).candidate
      .overrides,
    { "web.density": "compact" },
  );
});
test("reject unrecognised settings, arbitrary styles and mismatched baselines", () => {
  for (const overrides of [
    { "web.start": "<script>" },
    { "tools.allow": "yes" },
    { css: "color:red" },
  ])
    assert.throws(
      () => planLayout(base, { ...profile, overrides }, next),
      /Unsupported/,
    );
  assert.throws(() => planLayout(next, profile, next), /base/);
});
