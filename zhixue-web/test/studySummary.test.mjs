import { test } from "node:test";
import assert from "node:assert/strict";
import { chapterIndex, remaining, weekProgress } from "../src/utils/studySummary.ts";

test("周进度按总题量加权，无安排和超额完成时剩余题量不为负", () => {
  const plans = [{ planCount: 1, doneCount: 1 }, { planCount: 5, doneCount: 1 }, {}];
  assert.deepEqual(weekProgress(plans), { done: 2, total: 6, percent: 33 });
  assert.deepEqual(weekProgress([]), { done: 0, total: 0, percent: 0 });
  assert.equal(remaining(plans[1]), 4);
  assert.equal(remaining({ planCount: 2, doneCount: 3 }), 0);
  assert.equal(remaining(null), 0);
});

test("章节索引用主键关联教材章号，忽略缺失主键，保留后返回的元数据", () => {
  const map = chapterIndex([{ chapterId: 5, chapterNo: 2 }, { title: "缺少主键" },
    { chapterId: 3, chapterNo: 5 }, { chapterId: 5, chapterNo: 1 }]);
  assert.equal(map.size, 2);
  assert.equal(map.get(5).chapterNo, 1);
  assert.equal(map.get(3).chapterNo, 5);
});
