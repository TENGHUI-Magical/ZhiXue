import { test } from "node:test";
import assert from "node:assert/strict";
import { reflect, sameReflection } from "../src/utils/practiceReflection.ts";

const analyze = (steps, other = {}) => reflect({ steps, answer: "B", standard: "A", type: "单选", ...other });

test("只核算独立的整数等式，保留计算证据", () => {
  for (const steps of ["7 × 8 = 54", "14+23=36", "24÷3=7", "10-4=7", "12*4＝46"]) {
    assert.equal(analyze(steps).type, "CALCULATION_ERROR");
  }
  assert.match(analyze("7*8=54").reason, /56/);
  for (const steps of ["30/6=5", "31/6=5", "1/0=1", "x=9", "7*8=56", "7*8=54;7*8=56", "3+4*5=9", "alert(1)", "12345678901*10=0", ""]) {
    assert.equal(analyze(steps).type, null);
  }
});

test("多选严格子集只提示漏选，干扰项、空答和格式不明时不归因", () => {
  const multi = { type: "多选", standard: "ACD" };
  const hint = analyze("", { ...multi, answer: "A,C" });
  assert.equal(hint.type, null);
  assert.match(hint.reason, /少选了 D/);
  for (const answer of ["B", "ACD", "", "选A", "C,D,A"]) {
    assert.equal(analyze("", { ...multi, answer }).type, null);
  }
});


test("多行推理定位首个错误，保留每步计算的含义", () => {
  for (const steps of ["4*6=24\n24+8=31\n31/2=15", "先算 4×6＝24，再算 24+8=31", "4*6=24；24+8=31"]) {
    const r = analyze(steps);
    assert.equal(r.type,"CALCULATION_ERROR", steps);
    assert.match(r.reason, /第 2 步.*32/);
  }
  assert.match(analyze("12+6=18\n18/3=5\n5*4=21").reason, /第 2 步.*6/);
  for (const s of ["3*2=6\n6+5=11", "7*8=54\n7*8=56", "8/0=2", "1+2*3=9", "之前算错 3*4=10", "2026-01-01=0", "3*4=10\n改为 12"]) {
    assert.equal(analyze(s).type,null,s);
  }
});

test("只依据明确的端点和遗漏陈述，不把少选和遗忘混为一谈", () => {
  const gap = {type:"多选",standard:"AC",answer:"A"};
  assert.equal(analyze("我确认了 A 和 C，提交时漏选了 C",gap).type,"STEP_OMISSION");
  assert.equal(analyze("没有漏选，只是没理解隔离性",gap).type,null);
  assert.equal(analyze("不知道如何计算，随便猜的").type,"METHOD_MISSING");
  assert.equal(analyze("x > 15",{question:"年龄至少15岁，谁能加入？"}).type,"BOUNDARY_ERROR");
  assert.equal(analyze("先筛选\n5 <= x < 8",{question:"在闭区间5到8内是否包含8？"}).type,"BOUNDARY_ERROR");
  assert.equal(analyze("先筛选\n5 <= x <= 8",{question:"在闭区间5到8内是否包含8？"}).type,null);
  for (const question of ["余额大于15元", "年龄至少150岁", "年龄至少15.5岁", "至少15件且单价不超过15元"]) {
    assert.equal(analyze("x > 15",{question}).type,null,question);
  }
});

test("代入前一步的已知数值，遇到未定义、失效或非整除的变量停下", () => {
  const r = analyze("n=7*6=42\nm=n+8=50\nm/5=9");
  assert.equal(r.type,"CALCULATION_ERROR");
  assert.match(r.reason,/第 3 步.*10/);
  assert.match(analyze("n=5\nm=2\nn*m=13").reason,/第 3 步.*10/);
  for (const s of ["n=12\nn=未知\nn+1=5","x=9\nX+5=12","n=8/3=2\nn+1=4","n=7\nn=5\nn+1=6","3*4=11\n3*4=12\n12+1=13","n=1200000000000\nn+4=20"]) {
    assert.equal(analyze(s).type,null,s);
  }
});

test("核对同一条 SQL 中的分组和聚合过滤，不跨语句、子查询或已改正的过程", () => {
  const question = "按部门统计，筛出每组至少有两条记录的部门，应如何查询？";
  for (const s of ["先 GROUP BY dept\n再 WHERE COUNT(*) >= 2","WHERE SUM(cost)>10\nGROUP BY owner_id"]) {
    const r = analyze(s,{question});
    assert.equal(r.type,"CONCEPT_CONFUSION");
    assert.match(r.reason,/WHERE.*HAVING/);
  }
  for (const s of ["GROUP BY dept\nHAVING COUNT(*)>=2","WHERE price>4\nGROUP BY dept","WHERE COUNT(*)>1; GROUP BY dept","GROUP BY dept\nWHERE COUNT(*)>2\n改为 HAVING","WHERE COUNT(*)>2","GROUP BY dept\nWHERE COUNT(*)>2\nHAVING COUNT(*)>2","GROUP BY dept\nWHERE cost>(SELECT COUNT(*) FROM t)","WHERE COUNT(*)>2\nSELECT x FROM b GROUP BY x"]) {
    assert.equal(analyze(s,{question}).type,null,s);
  }
});

test("相同记录才能把超时重试判为已确认", () => {
  const want = { qId:"Q1", kpId:"K1", errorType:"METHOD_MISSING", studentNote:"按列看", correctedText:"题面" };
  const saved = { ...want, status:"CONFIRMED" };
  assert.ok(sameReflection(saved, want));
  for (const key of Object.keys(saved)) assert.ok(!sameReflection({ ...saved, [key]:"x" }, want));
});

test("不同变量的相同算式独立核对，同一变量重算后采纳纠正结果", () => {
  assert.match(analyze("m=4*6=23\nn=4*6=24").reason, /第 1 步.*24/);
  assert.equal(analyze("m=4*6=23\nm=4*6=24").type, null);
  assert.equal(analyze("n=10\nn=2,000\nn+1=2001").type, null);
});

test("中文上下界按完整词判断，保护相反方向、其他字段与反问题", () => {
  for (const [term, sign] of [
    ["不小于", ">"], ["不少于", ">"], ["不大于", "<"], ["不多于", "<"],
    ["不超过", "<"], ["至多", "<"], ["不低于", ">"]
  ]) {
    const question = "要求 stock " + term + " 5 件。";
    assert.equal(analyze("WHERE stock " + sign + " 5", {question}).type, "BOUNDARY_ERROR", term);
    assert.equal(analyze("WHERE stock " + sign + "= 5", {question}).type, null, term);
    assert.equal(analyze("price " + sign + " 5", {question}).type, null, term);
  }
  for (const question of [
    "库存不小于5，下列哪项错误？", "要求库存至少 5,000 件", "库存不得少于五件",
    "不要求库存至少5", "库存至少5件且不多于9件", "库存至少5件，哪些不符合要求？"
  ]) assert.equal(analyze("stock > 5", {question}).type, null, question);
  assert.equal(analyze("stock <= 5", {question: "库存不小于5件"}).type, null);
  assert.equal(analyze("x>=5", {question:"x 大于5时是否通过？"}).type, "BOUNDARY_ERROR");
});

test("聚合条件可以在一条完整查询中定位，逗号不计作解题步骤", () => {
  const question = "按部门统计，筛选每组人数超过2的部门";
  const sql = "SELECT dept, COUNT(*)\nFROM staff\nWHERE COUNT(*) > 2\nGROUP BY dept;";
  assert.match(analyze(sql, {question}).reason, /第 3 行.*WHERE.*HAVING/);
  assert.equal(analyze(sql.replaceAll("\n"," "), {question}).type,"CONCEPT_CONFUSION");
  assert.equal(analyze(sql, {question:"按部门分组，下面哪条是错误的 SQL？"}).type,null);
  for (const s of [
    sql+"\nSELECT 1",sql.replace("staff","(SELECT dept FROM staff) t"),sql.replace("dept,", "dept, row_number() OVER(),"),
    sql.replace("WHERE COUNT(*) > 2","WHERE salary > 2"),sql.replace("COUNT(*) > 2","COUNT(*) > 2 OR code=0"),
    sql.replace("FROM staff", "FROM staff -- 反例"),"SELECT 'WHERE COUNT(*) > 2 GROUP BY dept' FROM t",
    "举例\nWHERE COUNT(*) > 2\nGROUP BY dept","先排除这一种\nWHERE COUNT(*) > 2\nGROUP BY dept"
  ]) assert.equal(analyze(s,{question}).type,null,s);
});

test("追踪中间结果、代入与括号，只提示能复算的第一处偏差", () => {
  const result = analyze("a=7\nb=a*3\nc=b\n(c+3)/4=5");
  assert.equal(result.type, "CALCULATION_ERROR");
  assert.match(result.reason, /第 4 步.*应得 6/);
  assert.match(analyze("n=2\nn=n+2\nrows=3*(n+1)\nrows-1=13").reason, /应得 14/);
  for (const steps of ["a=5/2\na*2=4", "b=4\nb=未知\nb+1=7", "n=5\n(n/2)*2=6",
    "n=2\nn=n/0\nn+1=8", "n=6\nn*3=17\nn*3=18", "a=4\nb=a*2\nb-1=7"]) {
    assert.equal(analyze(steps).type, null, steps);
  }
});

test("阈值只归属明确指定的条件字段", () => {
  const q = { question: "查询 student_id，要求 score 至少 60 分" };
  assert.equal(analyze("student_id>60", q).type, null);
  assert.equal(analyze("score>60", q).type, "BOUNDARY_ERROR");
});

test("属性闭包根据前序集合和依赖找遗漏，不能要求每一行都写到闭包", () => {
  const q = { question: "给定 F={A→B,BC→D,D→E}，计算 (AC)+。" };
  const hint = analyze("X0={A,C}\nX1={A,B,C}\n最终闭包={A,B,C,D}", q);
  assert.equal(hint.type, "STEP_OMISSION");
  assert.match(hint.reason, /第 3 步.*D→E/);
  assert.match(analyze("X0={AC}\nX1={ABC}\nX2={BC}", q).reason, /第 3 步.*A/);
  assert.equal(analyze("X0={AC}\nX1={ACZ}", q).type, "CONCEPT_CONFUSION");
  for (const steps of ["X0={AC}\nX1={ABC}", "X0={AC}\n最终闭包={EDCBA}", "X0={AC}\nX1={ACE}\nX2={ABCDE}",
    "X0={A}\n最终闭包={A}", "X0={AC}\nX2={ACZ}", "X0={AC}\n已更正\n最终闭包={AC}",
    "最终闭包={A}", "X0={AC}\nX1={ABC}\n接下来不确定"]) {
    assert.equal(analyze(steps, q).type, null, steps);
  }
  for (const question of ["F={A→B,C→D}，计算 (A)+ 和 (C)+。", "F={A→B}，求候选码。", "F={A→B}，求 (A)+，以下哪个过程错误？",
    "F={A→B, C↠D}，求 (A)+", "F={A→B}，G={B→A}，求 (A)+"]) {
    assert.equal(analyze("X0={A}\n最终闭包={A}", {question}).type, null, question);
  }
});

test("按学生标明的依赖核对前提和新增属性，最后写对也能定位中间一步", () => {
  const q = {question:"给定 F={A→B,BC→DE,D→G}，计算 (AC)+。"};
  const first = analyze("X0={A,C}\n由 BC→DE 得 X1={ACDE}\n最终闭包={ABCDEG}", q);
  assert.equal(first.type, "CONCEPT_CONFUSION");
  assert.match(first.reason, /第 2 步.*BC→DE.*缺少 B/);
  const lost = analyze("X0={AC}\nX1={ABC}（使用 A→B）\nX2={ABCD}（使用 CB->ED）", q);
  assert.equal(lost.type, "STEP_OMISSION");
  assert.match(lost.reason, /第 3 步.*漏.*E/);
  for (const steps of ["X0={AC}\n由 A→B 得 X1={ABC}\n由 BC→DE 得 X2={ABCDE}\n最终闭包={ABCDEG}",
    "X0={AC}\n由 AC→D 得 X1={ACD}", "X0={AC}\n不能由 BC→DE 得 X1={ACDE}",
    "X0={AC}\n由 BC→DE 得 X1={ACDE}\n更正为 X1={ABC}", "X0={AC}\nX1={ACDE}\n最终闭包={ABCDEG}",
    "X0={AC}\n由 BC→DE 得 X1={ACDE}\nX4={ABCDEG}", "X0={AC}\n由 BC→DE 得 X1={ABCDE}",
    "X0={AC}\n由 BC→DE 得 最终闭包={ABCDEG}"
  ]) assert.equal(analyze(steps,q).type,null,steps);
});

test("多条件只在字段和阈值逐一对应时解释首个等号偏差", () => {
  const q = {question:"查询 score 至少 60 且 age 小于 30 的学生。"};
  const second = analyze("WHERE score>=60\nAND age<=30",q);
  assert.equal(second.type,"BOUNDARY_ERROR");
  assert.match(second.reason,/第 2 个条件.*age.*30/);
  assert.match(analyze("WHERE age<=30 AND score>60",q).reason,/第 1 个条件.*age/);
  assert.match(analyze("WHERE points>40 AND level<=40",{question:"points 至少40且 level 至多40"}).reason,/points/);
  for (const steps of ["WHERE score>=60 AND age<30", "WHERE age<30 AND score>=60",
    "WHERE score>60 OR age<=30", "WHERE score>60 AND age<=31", "WHERE rank>60 AND age<=30",
    "WHERE score>60 AND score<=30", "WHERE score>60 AND NOT age<=30", "WHERE score>60 AND age>=30",
    "反例\nWHERE score>60 AND age<=30"]) assert.equal(analyze(steps,q).type,null,steps);
  for (const question of ["score 至少60或 age 小于30","不满足 score 至少60 且 age 小于30",
    "score 至少60 且 age 小于30，哪个条件错误？","score 至少60且 age 小于30.5",
    "score 至少60且 age 小于30或允许免检", "score 至少60且 age 小于30，哪一项不正确？",
    "score 至少60，age 小于30，且地区不限", "score 至少60 且 age 小于30，错误示例是什么？"]) {
    assert.equal(analyze("WHERE score>60 AND age<=30",{question}).type,null,question);
  }
});
