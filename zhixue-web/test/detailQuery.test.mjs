import { test } from "node:test";
import assert from "node:assert/strict";
import { useDetailQuery } from "../src/composables/useDetailQuery.ts";

test("快速切换详情时忽略旧结果和旧异常，只有最新请求能结束加载", async () => {
  const jobs = [];
  const d = useDetailQuery(id => new Promise((resolve, reject) => jobs.push({ id, resolve, reject })), "加载失败");
  const first = d.openDetail("A");
  const second = d.openDetail("B");
  const third = d.openDetail("C");
  assert.deepEqual(jobs.map(j => j.id), ["A", "B", "C"]);
  jobs[1].reject(new Error("旧请求失败"));
  await second;
  assert.equal(d.detailLoading.value, true);
  assert.equal(d.detailError.value, "");
  jobs[2].resolve({ id: "C" });
  await third;
  jobs[0].resolve({ id: "A" });
  await first;
  assert.equal(d.detail.value.id, "C");
  assert.equal(d.detailLoading.value, false);
});

test("同一人翻页时保留详情，切换学生时立即清空，失败后可以重试", async () => {
  const d = useDetailQuery(async (id, page) => {
    if (id === 2) throw new Error();
    return { id, page };
  }, "学习记录加载失败");
  await d.openDetail(1, 1);
  const page = d.loadDetail(1, 2);
  assert.equal(d.detail.value.page, 1);
  await page;
  assert.equal(d.detail.value.page, 2);
  const next = d.openDetail(2, 1);
  assert.equal(d.detail.value, null);
  await next;
  assert.equal(d.detailError.value, "学习记录加载失败");
  await d.openDetail(3, 1);
  assert.equal(d.detailError.value, "");
  assert.equal(d.detail.value.id, 3);
});

test("空响应只有错题本提示不存在，抽屉关闭后请求完成不会再打开", async () => {
  for (const missing of [undefined, "错题详情不存在"]) {
    const d = useDetailQuery(async () => null, "失败", missing);
    const done = d.openDetail();
    assert.equal(d.drawerVisible.value, true);
    d.drawerVisible.value = false;
    await done;
    assert.equal(d.detailError.value, missing ?? "");
    assert.equal(d.drawerVisible.value, false);
  }
});
