import { test } from "node:test";
import assert from "node:assert/strict";
import { prerequisitePath } from "../src/utils/prerequisitePath.ts";

const nodes = "ABCDEF".split("").map((id, i) => ({ id, name: id, chapterId: i }));
const edges = ["AB", "AC", "BD", "CD", "DE", "EF", "EB", "DE", "XD", "DD"]
  .map(([source, target]) => ({ source, target, relation: "PREREQ" }));
edges.push({ source: "A", target: "E", relation: "RELATED" });
const weak = { kpId: "A", mastery: 0.3, sampleCount: 5 };

test("逆向三跳跨章节查先修，环、重复边、同长分支均不影响选路", () => {
  for (const order of [edges, [...edges].reverse()]) {
    const path = prerequisitePath("E", nodes, order, [weak, { ...weak, kpId: "D", mastery: 0.5 }]);
    assert.deepEqual(path.ids, ["A", "B", "D", "E"]);
    assert.equal(path.evidence?.kpId, "A");
  }
  assert.deepEqual(prerequisitePath("F", nodes, edges, [weak]).ids, ["E", "F"]);
  assert.equal(prerequisitePath("A", nodes, edges, [weak]), null);
  assert.equal(prerequisitePath("X", nodes, edges, [weak]), null);
});

test("样本少、分数异常或没有画像时只列直接先修，不对学生归因", () => {
  for (const evidence of [[], [{ ...weak, sampleCount: 2 }], [{ ...weak, mastery: NaN }],
    [{ ...weak, mastery: 1.2 }], [{ ...weak, kpId: "E" }]]) {
    const path = prerequisitePath("E", nodes, edges, evidence);
    assert.deepEqual(path.ids, ["D", "E"]);
    assert.equal(path.evidence, null);
  }
});
