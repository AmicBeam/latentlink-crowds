import { test } from "node:test";
import assert from "node:assert/strict";
import {
  appendEntry,
  example,
  empty,
  discover,
  parseTags,
  remove,
} from "../src/model.ts";

test("empty setup does not opt in or inherit examples", () => {
  assert.equal(empty().match, false);
  assert.deepEqual(empty().notes, []);
  assert.deepEqual(discover({ ...example(), match: false }), []);
});
test("all labels must match, including edition", () => {
  assert.deepEqual(
    discover(example()).map((x) => x.key),
    ["buy/a", "sub/b"],
  );
  assert.deepEqual(parseTags(" A， A、B, 系统 3.2"), ["a", "b", "系统 3.2"]);
});
test("withdrawal, pause and feedback suppress the correct proposal", () => {
  const w = example();
  w.hidden.push("buy/a");
  assert.equal(discover(w).length, 1);
  w.goals[1].paused = true;
  assert.equal(discover(w).length, 0);
  assert.deepEqual(remove(w, "a").hidden, []);
  assert.equal(discover(remove(example(), "buy")).length, 1);
  assert.equal(discover(remove(example(), "a")).length, 1);
});
test("one topic can resume, comparison leaves both histories untouched", () => {
  const original = example().entries;
  const work = appendEntry(original, "预算", ["quote", "extra", "quote"], "m4");
  assert.equal(work.at(-1).topic, "quote");
  assert.deepEqual(work.at(-1).refs, ["quote", "extra"]);
  const comparison = appendEntry(work, "一起看看", ["game", "quote"], "m5");
  assert.equal(comparison.at(-1).topic, "m5");
  assert.deepEqual(comparison.slice(0, 3), example().entries);
  assert.equal(
    appendEntry(comparison, "独立问题", [], "m6").at(-1).topic,
    "m6",
  );
  assert.throws(
    () => appendEntry(comparison, "过期", ["gone", "game"], "m7"),
    /失效/,
  );
});
