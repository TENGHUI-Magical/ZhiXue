import { test } from "node:test";
import assert from "node:assert/strict";
import { useOcrTask } from "../src/composables/useOcrTask.ts";

function fixture(t, read, upload = async file => ({ taskId: file.name })) {
  const timers = new Map();
  const previous = globalThis.window;
  globalThis.window = {
    setTimeout(fn, ms) {
      assert.equal(ms,1500)
      timers.set(fn, () => { timers.delete(fn); return fn() })
      return fn
    },
    clearTimeout(id) { timers.delete(id) },
    setInterval(fn, ms) { assert.equal(ms, 2000); timers.set(fn, fn); return fn; },
    clearInterval(id) { timers.delete(id); }
  };
  t.after(() => { if (previous) globalThis.window = previous; else delete globalThis.window; });
  const results = [];
  const ocr = useOcrTask(upload, read, async task => results.push(task.taskId));
  return { ...ocr, results, timers, tick: () => [...timers.values()][0]() };
}

const photo = name => Object.assign(new Blob([name], { type: "image/png" }), { name });

test("轮询只发起一次在途查询，达到三十次后停止并提示手动录入", async t => {
  let count = 0;
  const o = fixture(t, async () => { count++; return { status: "RUNNING" }; });
  await o.upload(photo("A"));
  await Promise.all([o.tick(), o.tick()]);
  assert.equal(count, 1);
  for (let i = 1; i <= 30; i++) await o.tick();
  assert.equal(count, 30);
  assert.equal(o.timers.size, 0);
  assert.equal(o.parsing.value, false);
  assert.equal(o.ocrError.value, "识别超时，请手动录入题干");
  o.resetUpload();
});

test("换图后迟到的查询不会覆盖新任务，完成后清除轮询和预览", async t => {
  let finish;
  const o = fixture(t, id => id === "A" ? new Promise(resolve => { finish = resolve; })
    : Promise.resolve({ taskId: id, status: "SUCCESS" }));
  await o.upload(photo("A"));
  const old = o.tick();
  await o.upload(photo("B"));
  finish({ taskId: "A", status: "SUCCESS" });
  await old;
  assert.equal(o.parsing.value, true);
  await o.tick();
  assert.deepEqual(o.results, ["B"]);
  assert.equal(o.timers.size, 0);
  o.resetUpload();
  assert.equal(o.originalPhoto.value, "");
});

test("迟到的上传、超限或格式错误都不启动轮询，当前失败保留服务端文案", async t => {
  let finish;
  const o = fixture(t, async () => ({ status: "FAILED", errorMessage: "无法识别" }),
    file => file.name === "A" ? new Promise(resolve => { finish = resolve; }) : Promise.resolve({ taskId: "B" }));
  const old = o.upload(photo("A"));
  await o.upload({ size: 5 * 1024 * 1024 + 1 });
  assert.match(o.ocrError.value, /5MB/);
  finish({ taskId: "A" });
  await old;
  await o.upload({ size: 10, type: "image/gif" });
  assert.match(o.ocrError.value, /JPG/);
  assert.equal(o.timers.size, 0);
  await o.upload(photo("B"));
  await o.tick();
  assert.equal(o.ocrError.value, "无法识别");
  assert.equal(o.timers.size, 0);
  o.resetUpload();
});

test("失败与空结果保留上一张原图，收到非空题干才替换，手改可停止轮询", async t => {
  const o = fixture(t, async id => ({
    taskId: id, status: id === "失败" ? "FAILED" : "SUCCESS",
    fields: { stem: id === "空" ? "" : "本次识别题干" }
  }));
  await o.upload(photo("原题"));
  await o.tick();
  const first = o.originalPhoto.value;
  for (const id of ["失败", "空"]) {
    await o.upload(photo(id));
    await o.tick();
    assert.equal(o.originalPhoto.value, first);
  }
  await o.upload(photo("重拍"));
  await o.tick();
  assert.notEqual(o.originalPhoto.value, first);
  await o.upload(photo("等待查询"));
  o.cancelUpload();
  assert.equal(o.timers.size, 0);
  assert.equal(o.parsing.value, false);
  o.resetUpload();
});
