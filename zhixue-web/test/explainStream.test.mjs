import { test } from "node:test";
import assert from "node:assert/strict";
import { ref } from "vue";
import { useExplainStream } from "../src/composables/useExplainStream.ts";

test("来源按知识点、页码及标题去重，分段正文只有收到 done 才算完成", () => {
  const done = [];
  const stream = useExplainStream(ref(""), id => done.push(id));
  stream.handleFrame("meta", { explainId: "E1" });
  for (const page of ["12", "12", "13"]) {
    stream.handleFrame("source", { kpId: "K", textbookPage: page });
  }
  stream.handleFrame("source", { title: "无知识点" });
  stream.handleFrame("delta", { text: "字段" });
  stream.handleFrame("delta", { text: "边界" });
  stream.handleFrame("degraded", { level: "L2" });
  assert.deepEqual(stream.sources.value.map(s => s.textbookPage), ["12", "13"]);
  assert.equal(stream.completed.value, false);
  assert.equal(stream.explainText.value, "字段边界");
  assert.equal(stream.degradeLevel.value, "L2");
  stream.handleFrame("done", {});
  assert.deepEqual(done, ["E1"]);
  assert.equal(stream.completed.value, true);
  stream.resetStream();
  assert.equal(stream.degraded.value, false);
  assert.equal(stream.degradeLevel.value, "");
  assert.equal(stream.explainText.value, "");
  assert.equal(stream.explainId.value, "");
  assert.deepEqual(stream.sources.value, []);
  assert.equal(stream.completed.value, false);
});

test("合规拦截撤下正文，下一轮的普通错误不沿用拦截状态", () => {
  const error = ref("");
  const stream = useExplainStream(error, () => assert.fail("错误不能触发完成回调"));
  stream.handleFrame("meta", { explainId: "E2" });
  stream.handleFrame("delta", { text: "未审核内容" });
  stream.handleFrame("error", { code: 60004, message: "需复核" });
  assert.equal(error.value, "需复核");
  assert.equal(stream.explainText.value, "");
  assert.equal(stream.explainId.value, "");
  assert.equal(stream.blocked.value, true);
  stream.resetStream();
  assert.equal(error.value, "");
  stream.handleFrame("error", { code: 60001, message: "缺少教材依据" });
  assert.equal(error.value, "缺少教材依据");
  assert.equal(stream.blocked.value, false);
});

test("讲解终态只消费一次，拦截后拒绝迟到的来源、正文和完成回调", () => {
  for (const end of ["done", "blocked", "failed"]) {
    const done = [];
    const stream = useExplainStream(ref(""), id => done.push(id));
    stream.handleFrame("meta", { explainId: "E1" });
    stream.handleFrame("source", { kpId: "K1" });
    stream.handleFrame("delta", { text: "第一段" });
    if (end === "done") stream.handleFrame("done", {});
    else stream.handleFrame("error", { code: end === "blocked" ? 60004 : 60001 });
    stream.handleFrame("delta", { text: "迟到" });
    stream.handleFrame("source", { kpId: "K2" });
    stream.handleFrame("done", { explainId: "E2" });
    assert.deepEqual(done, end === "done" ? ["E1"] : []);
    assert.equal(stream.completed.value, end === "done");
    assert.equal(stream.explainText.value, end === "blocked" ? "" : "第一段");
    assert.equal(stream.sources.value.length, end === "blocked" ? 0 : 1);
    stream.resetStream();
    stream.handleFrame("delta", { text: "下一轮" });
    assert.equal(stream.explainText.value, "下一轮");
  }
});
