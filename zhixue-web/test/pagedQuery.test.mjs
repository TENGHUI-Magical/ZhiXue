import { test } from "node:test";
import assert from "node:assert/strict";
import { usePagedQuery } from "../src/composables/usePagedQuery.ts";

test("过期的成功或失败不会覆盖最新页，也不能提前结束加载", async () => {
  const pending = [];
  const query = usePagedQuery(({ page, size }) => new Promise((resolve, reject) => {
    pending.push({ page, size, resolve, reject });
  }), "加载失败");
  const first = query.load();
  query.page.value = 2;
  const second = query.load();
  query.page.value = 3;
  const third = query.load();
  assert.deepEqual(pending.map(r => [r.page, r.size]), [[1, 10], [2, 10], [3, 10]]);
  pending[0].reject(new Error("旧请求失败"));
  await first;
  assert.equal(query.loading.value, true);
  assert.equal(query.error.value, "");
  pending[2].resolve({ records: ["新页"], total: 21 });
  await third;
  pending[1].resolve({ records: ["旧页"], total: 12 });
  await second;
  assert.deepEqual(query.records.value, ["新页"]);
  assert.equal(query.total.value, 21);
  assert.equal(query.loading.value, false);
});

test("只有开启退页的评阅队列才回退到有记录的页，首页空时停止", async () => {
  for (const backtrack of [false, true]) {
    const calls = [];
    const query = usePagedQuery(async ({ page }) => {
      calls.push(page);
      return { records: [], total: 0 };
    }, "加载失败", { backtrack });
    query.page.value = 3;
    await query.load();
    assert.deepEqual(calls, backtrack ? [3, 1] : [3]);
    assert.equal(query.page.value, backtrack ? 1 : 3);
    assert.equal(query.loading.value, false);
  }
});

test("失败时保留上次列表，重试成功清除错误", async () => {
  let failing = false;
  const query = usePagedQuery(async () => {
    if (failing) throw new Error();
    return { records: ["有效记录"], total: 1 };
  }, "列表加载失败");
  await query.load();
  failing = true;
  await query.load();
  assert.equal(query.error.value, "列表加载失败");
  assert.deepEqual(query.records.value, ["有效记录"]);
  failing = false;
  await query.load();
  assert.equal(query.error.value, "");
  assert.equal(query.loading.value, false);
});

test("评阅队列批量变短时按总数直接定位最后一页", async () => {
  const calls = [];
  const query = usePagedQuery(async ({ page }) => {
    calls.push(page);
    return { records: page === 2 ? ["保留记录"] : [], total: 11 };
  }, "加载失败", { backtrack: true });
  query.page.value = 80;
  await query.load();
  assert.deepEqual(calls, [80, 2]);
  assert.equal(query.page.value, 2);
  assert.deepEqual(query.records.value, ["保留记录"]);
});
