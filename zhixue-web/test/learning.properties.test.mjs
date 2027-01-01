import { test } from "node:test";
import assert from "node:assert/strict";
import { effectScope } from "vue";
import { shanghaiDateStamp } from "../src/api/filenameDate.ts";
import { adviceFor, describeError, isConflict, isGloballyNotified } from "../src/api/errors.ts";
import { normalizeLineBreaks } from "../src/utils/text.ts";
import { buildMappingText, extractOptionBlock, isAnswerKeyText } from "../src/utils/diagnosisText.ts";
import { notifyStudyDataChanged, useStudyDataRefresh } from "../src/composables/useStudyData.ts";

test("上海零点前后及闰日的导出文件名始终属于当地日期", () => {
  for (let month = 0; month < 48; month++) {
    const midnight = Date.UTC(2024, month, 1) - 8 * 3600000;
    for (const dt of [-1, 0, 1, 4*3600000, 24*3600000-1]) {
      const instant = new Date(midnight + dt);
      const expected = new Date(Date.UTC(2024, month, dt < 0 ? 0 : 1));
      assert.equal(shanghaiDateStamp(instant), expected.toISOString().slice(0, 10).replaceAll("-", ""), instant.toISOString());
    }
  }
});

test("误区的混合换行只分行一次，保留每行有效内容和顺序", () => {
  const endings = ["\n", "\r\n", "\r", "\\n", "\\\\n"];
  for (const a of endings) for (const b of endings) {
    const text = "  甲 " + a + " " + b + " 乙 SQL " + b + "丙" + a;
    const result = normalizeLineBreaks(text);
    assert.equal(result, "甲\n乙 SQL\n丙", JSON.stringify(text));
    assert.equal(normalizeLineBreaks(result), result);
  }
});

test("答案标记只在前缀生效，选项块不因标点或再次预填重叠", () => {
  for (const kind of ["选择题", "判断题", "问答题", "填空题", "多项选择"]) {
    for (const gap of ["", " ", "\t", "\n", "　"]) {
      const key = [kind, "参考", "答案"].join(gap);
      assert.ok(isAnswerKeyText(key + " A"));
      assert.ok(!isAnswerKeyText("请分析这道" + key));
    }
  }
  const options = ["A.主码", "B.外码", "C.候选码", "D.超码"];
  for (const separator of [".", "．", "、"]) for (let n = 0; n <= 4; n++) {
    const block = options.slice(0, n).join("\n").replaceAll(".", separator);
    assert.equal(extractOptionBlock("题目\n" + block), n >= 3 ? block : "");
    const once = buildMappingText("题目\n" + block, options.join("\n"));
    assert.equal(once.split("\n").length, 5);
    assert.equal(buildMappingText(once, options.join("\n")), once);
  }
  for (const n of [599, 600, 601]) {
    const block = options.join(" ").padEnd(n, "甲");
    assert.equal(extractOptionBlock("题目 " + block), n > 600 ? "" : block);
  }
});

test("冲突和业务错误只能给出一次处置提示", () => {
  for (const code of [40000, 40100, 40300, 40400, 40900, 42900, 50000, 60000, 60001, 60002, 60003, 60004, -1]) {
    const { hint, retryable } = adviceFor(code);
    assert.equal(isGloballyNotified(code), [40300, 40900, 42900, 50000, -1].includes(code));
    assert.equal(isConflict({ code }), code === 40900);
    if (code === 40900 || code === 60004) assert.equal(retryable, false);
    for (const msg of ["失败", "失败 " + hint]) {
      const error = Object.assign(new Error(msg), { code });
      assert.equal(describeError(error, "兜底").split(hint).length, 2, String(code));
    }
  }
});

test("同一轮的学习变更逐条送达，停止订阅后不再刷新", async () => {
  for (const n of [1, 2, 4, 17]) {
    const scope = effectScope();
    const received = [];
    scope.run(() => useStudyDataRefresh(change => received.push(change.kpId)));
    const ids = Array.from({ length: n }, (_, i) => "K" + i);
    try {
      ids.forEach((kpId, i) => notifyStudyDataChanged({ type: i % 2 ? "checkin" : "practice", kpId }));
      await Promise.resolve();
      assert.deepEqual(received, ids);
    } finally {
      scope.stop();
    }
    notifyStudyDataChanged({ type: "plan", kpId: "卸载后" });
    await Promise.resolve();
    assert.deepEqual(received, ids);
  }
});
