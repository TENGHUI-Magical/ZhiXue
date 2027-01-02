import { test } from "node:test";
import assert from "node:assert/strict";
import { useCsvExport } from "../src/composables/useCsvExport.ts";

test("导出失败不触发成功通知，重试读取当下筛选条件并恢复按钮", async () => {
  let filter = "ALL";
  const calls = [];
  let saved = 0;
  const { exporting, onExport } = useCsvExport(async () => {
    calls.push(filter);
    if (filter === "ALL") throw new Error("超出容量");
  }, () => saved++);
  const first = onExport();
  assert.equal(exporting.value, true);
  await first;
  assert.equal(exporting.value, false);
  assert.equal(saved, 0);
  filter = "PENDING";
  await onExport();
  assert.deepEqual(calls, ["ALL", "PENDING"]);
  assert.equal(saved, 1);
  assert.equal(exporting.value, false);
});
