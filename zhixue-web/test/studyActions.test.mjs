import { test } from "node:test";
import assert from "node:assert/strict";
import { todayAdvice } from "../src/utils/todayAdvice.ts";
import { usePracticeDrawer } from "../src/composables/usePracticeDrawer.ts";

const weak = { kpId: "KP/03", name: "关系代数" };
const due = { qId: "Q1", kpId: "KP01" };
const rec = { qId: "Q2", layer: "CONSOLIDATE", recommendationId: 8 };
const other = { qId: "Q3", layer: "VARIANT" };

test("首页建议和按钮按到期、逾期、薄弱、今日计划、错题的顺序一起切换", () => {
  const advice = (reviews, overdue, weakest, remaining, hasError, recs = [other, rec]) =>
    todayAdvice(reviews, overdue, weakest, remaining, hasError, recs);
  assert.deepEqual(advice([due], 2, weak, 3, true), {
    title: "今天先复习 1 个知识点", label: "先复习（1 项）", due
  });
  assert.deepEqual(advice([], 2, weak, 3, true), {
    title: "先补上逾期的 2 道计划题", label: "继续计划（2 题）", to: "/plan"
  });
  assert.deepEqual(advice([], 0, weak, 3, true), {
    title: "最该补的是「关系代数」", label: "开始练习", rec
  });
  assert.deepEqual(advice([], 0, weak, 3, true, [other]), {
    title: "最该补的是「关系代数」", label: "查看薄弱知识点", to: "/knowledge-graph?kpId=KP%2F03"
  });
  assert.deepEqual(advice([], 0, null, 3, true), {
    title: "今天还有 3 道计划题", label: "完成今日 3 题", to: "/plan"
  });
  assert.deepEqual(advice([], 0, null, 0, true), {
    title: "再练一次最近的错题", label: "去练这道错题", to: "/error-book?status=CONFIRMED"
  });
  assert.deepEqual(advice([], 0, null, 0, false), { title: "今天没有紧急任务，保持节奏就好" });
});

test("推荐、到期复习和知识点练习交替打开，不能继承前一题的推荐编号或知识点", () => {
  const { practice, practiceVisible, openPractice } = usePracticeDrawer();
  assert.equal(practiceVisible.value, false);
  openPractice(rec);
  assert.equal(practiceVisible.value, true);
  assert.deepEqual(practice.value, { qId: "Q2", kpId: "", recommendationId: 8 });
  practiceVisible.value = false;
  openPractice({ qId: due.qId }, due.kpId);
  assert.deepEqual(practice.value, { qId: "Q1", kpId: "KP01", recommendationId: null });
  openPractice(rec, weak.kpId);
  assert.deepEqual(practice.value, { qId: "Q2", kpId: "KP/03", recommendationId: 8 });
  openPractice(other);
  assert.deepEqual(practice.value, { qId: "Q3", kpId: "", recommendationId: null });
});
