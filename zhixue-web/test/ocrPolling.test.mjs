import { test } from "node:test";
import assert from "node:assert/strict";
import { startOcrPolling } from "../src/utils/ocrPolling.ts";

function clock(t) {
  t.mock.timers.enable({apis:["setTimeout","setInterval"]});
  const prior = globalThis.window;
  globalThis.window = globalThis;
  t.after(() => { if (prior) globalThis.window = prior; else delete globalThis.window; });
  return async ms => { t.mock.timers.tick(ms); await Promise.resolve(); };
}

test("首查提前，保留第二秒查询，终态后不再轮询", async t => {
  const tick = clock(t);
  let calls = 0;
  const stop = startOcrPolling(async () => { if (++calls === 2) stop(); }, assert.fail);
  await tick(1499);
  assert.equal(calls,0);
  await tick(1);
  assert.equal(calls,1);
  await tick(500);
  assert.equal(calls,2);
  await tick(64000);
  assert.equal(calls,2);
});

test("最后一次保留到第六十秒，上限三十次且超时仅一次", async t => {
  const tick = clock(t);
  let calls = 0, expired = 0;
  startOcrPolling(async () => { calls++; }, () => { expired++; });
  await tick(1500);
  await tick(500);
  for (let i=4; i<=58; i+=2) await tick(2000);
  assert.deepEqual([calls,expired],[29,0]);
  await tick(2000);
  assert.deepEqual([calls,expired],[30,0]);
  await tick(2000);
  await tick(10000);
  assert.deepEqual([calls,expired],[30,1]);
});

test("慢查询不重叠，切换图片后取消首查与后续定时器", async t => {
  const tick = clock(t);
  let calls = 0, finish;
  const stop = startOcrPolling(() => {
    calls++;
    return new Promise(resolve => { finish = resolve; });
  }, assert.fail);
  await tick(1500);
  await tick(2500);
  assert.equal(calls,1);
  finish();
  await Promise.resolve();
  await tick(2000);
  assert.equal(calls,2);
  stop();
  finish();
  const cancel = startOcrPolling(async () => { calls++; }, assert.fail);
  cancel();
  await tick(62000);
  assert.equal(calls,2);
});
