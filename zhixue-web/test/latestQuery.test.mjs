import { test } from "node:test";
import assert from "node:assert/strict";
import { useLatestQuery } from "../src/composables/useLatestQuery.ts";

test("先完成的旧查询不能发起下一段请求或关闭当前加载提示", async () => {
  const { run, loading, error } = useLatestQuery("查询失败");
  let resume, reject;
  const seen = [];
  const first = run(async current => {
    await new Promise(resolve => { resume = resolve; });
    if (current()) seen.push("关联请求");
    return "旧数据";
  }, value => seen.push(value));
  const second = run(() => new Promise((_, fail) => { reject = fail; }), value => seen.push(value), true);
  resume();
  await first;
  assert.deepEqual(seen, []);
  assert.equal(loading.value, true);
  reject(new Error());
  await second;
  assert.equal(error.value, "查询失败");
  assert.equal(loading.value, false);
  await run(async () => {
    assert.equal(loading.value, false);
    return 2;
  }, value => seen.push(value), true);
  assert.deepEqual(seen, [2]);
  assert.equal(error.value, "");
});

test("写操作已返回新值时，之前启动的读取无权覆盖或报错", async () => {
  for (const failed of [false, true]) {
    const { run, invalidate, loading, error } = useLatestQuery("过期");
    let finish;
    let value = 0;
    const read = run(() => new Promise((resolve, reject) => {
      finish = () => failed ? reject(new Error("旧请求失败")) : resolve(1);
    }), result => { value = result; });
    invalidate();
    value = 2;
    finish();
    await read;
    assert.equal(value, 2);
    assert.equal(error.value, "");
    assert.equal(loading.value, false);
  }
});
