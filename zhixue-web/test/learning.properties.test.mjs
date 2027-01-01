import { test } from "node:test";
import assert from "node:assert/strict";
import { effectScope } from "vue";
import { shanghaiDateStamp } from "../src/api/filenameDate.ts";
import { adviceFor, describeError, isConflict, isGloballyNotified } from "../src/api/errors.ts";
import { normalizeLineBreaks } from "../src/utils/text.ts";
import { buildMappingText, extractOptionBlock, isAnswerKeyText } from "../src/utils/diagnosisText.ts";
import { reflect, sameReflection } from "../src/utils/practiceReflection.ts";
import { prerequisitePath } from "../src/utils/prerequisitePath.ts";
import { ocrReviewHints } from "../src/utils/ocrReview.ts";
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

test("错因提示随端点的包含关系改变，不把其他字段判成边界错", () => {
  for (const [word, op] of [["不高于", "<"], ["至少", ">"], ["不低于", ">"], ["至多", "<"]]) {
    for (const n of [1, 5, 18, 99, 1000]) for (const field of ["price", "stock"]) {
      const question = "要求 " + field + " " + word + " " + n + " 件。";
      const check = steps => reflect({ question, steps, type: "单选", answer: "A", standard: "B" }).type;
      assert.equal(check(field + " " + op + " " + n), "BOUNDARY_ERROR", question);
      assert.equal(check(field + " " + op + "= " + n), null, question);
      assert.equal(check("other " + op + " " + n), null, question);
      assert.equal(check(field + " " + op + " " + (n + 1)), null, question);
    }
  }
});

test("整数代入只标首个错误，少选本身不能判定错因", () => {
  for (let n = 2; n <= 18; n++) for (const d of [-1, 0, 1]) {
    const work = "m=" + n + "\nm*3=" + (3*n + d);
    const hint = reflect({ steps: work, answer: "B", standard: "A", type: "单选" });
    assert.equal(hint.type, d === 0 ? null : "CALCULATION_ERROR", work);
    if (d) assert.match(hint.reason, /第 2 步/);
  }
  const choices = mask => [..."ABCD"].filter((_, i) => mask & (1 << i)).join(",");
  for (let a = 0; a < 16; a++) for (let b = 1; b < 16; b++) {
    const result = reflect({ steps: "", answer: choices(a), standard: choices(b), type: "多选" });
    assert.equal(result.type, null, a + "/" + b);
  }
});

test("复盘重放须与原记录每个字段一致，草稿和过期内容不算成功", () => {
  for (let i = 0; i < 20; i++) {
    const wanted = { qId: "Q"+i, kpId: "K"+i, correctedText: "题"+i, studentNote: "笔记"+i, errorType: "METHOD_MISSING" };
    const row = { ...wanted, status: "CONFIRMED" };
    assert.ok(sameReflection(row, wanted));
    for (const key of Object.keys(row)) assert.ok(!sameReflection({ ...row, [key]: row[key]+"x" }, wanted), key);
  }
});

test("OCR 只给有上下文的断词与运算符标提示，保护字面量和不同查询", () => {
  const hints = sql => ocrReviewHints(sql).map(h => h.title).join(" ");
  for (const name of ["item", "user", "unit"]) for (const sep of [" ", "_\n", "\n", "__"]) {
    const broken = name + sep + "cost";
    const field = name + "_cost";
    assert.match(hints("SELECT id, " + broken + "\nFROM Rates\nWHERE " + field + " > 60"), /下划线/);
    assert.doesNotMatch(hints("SELECT '" + broken + "' FROM Rates WHERE " + field + " > 60"), /下划线/);
    assert.doesNotMatch(hints("SELECT " + broken + " FROM Rates;\nSELECT " + field + " FROM Rates"), /下划线/);
  }
  for (const n of [11, 42, 123, 1000]) {
    const prefix = "单价不低于" + n + "\nWHERE price ";
    assert.match(hints(prefix + "= " + n), /运算符/);
    assert.doesNotMatch(hints(prefix + ">= " + n), /运算符/);
  }
});

test("图谱穷举四节点有向图，乱序、重复边与环不改变最短先修路径", () => {
  const nodes = [..."ABCD"].map(id => ({ id }));
  const all = nodes.flatMap(({id: source}) => nodes.filter(n => n.id !== source)
    .map(({id: target}) => ({ source, target, relation: "PREREQ" })));
  const evidence = [{ kpId: "A", mastery: 0.25, sampleCount: 3 }];
  const paths = ["AD", "ABD", "ACD", "ABCD", "ACBD"];
  for (let mask = 0; mask < 4096; mask++) {
    const edges = all.filter((_, i) => mask & (1 << i));
    const graph = new Set(edges.map(e => e.source + e.target));
    const shortest = paths.find(path => [...path.slice(1)].every((v, i) => graph.has(path[i] + v)));
    const path = prerequisitePath("D", nodes, edges, evidence);
    const permuted = [...edges, ...edges, { source: "A", target: "D", relation: "OTHER" }].reverse();
    assert.deepEqual(prerequisitePath("D", nodes, permuted, evidence), path, String(mask));
    if (shortest) {
      assert.equal(path?.ids.length, shortest.length, String(mask));
      assert.equal(path.evidence.kpId, "A");
      assert.ok(paths.includes(path.ids.join("")));
      assert.ok(path.ids.slice(1).every((v, i) => graph.has(path.ids[i] + v)));
    } else {
      assert.ok(!path?.evidence);
      assert.equal(path?.ids.length ?? 0, edges.some(e => e.target === "D") ? 2 : 0);
    }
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
