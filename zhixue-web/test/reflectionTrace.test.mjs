import { test } from "node:test";
import assert from "node:assert/strict";
import { reflect } from "../src/utils/practiceReflection.ts";
const inspect = (steps, question = "计算可用记录数") =>
  reflect({question, steps, answer:"B", standard:"A", type:"单选"});

test("链式等式按书写顺序检查，区分代入错误与计算错误", () => {
  const substitution = inspect("n=12\nm=n+5=13+5=18\nm*2=37");
  assert.equal(substitution.type, "CALCULATION_ERROR");
  assert.match(substitution.reason, /第 2 步.*代入.*17/);
  assert.match(inspect("n=8\ns=n*3=8*3=25\ns-1=24").reason, /第 2 步.*24/);
  assert.match(inspect("m=6\nn=2\n(m+n)*3=8*3=24\nr=24-7=16").reason, /第 4 步.*17/);
  assert.match(inspect("n=8\nm=n+1=8+1=9\nm*2=19").reason, /第 3 步.*18/);
  for (const text of ["n=8\nm=n+2=2+8=10", "a=5\nb=a-2=5-2=3", "n=7\nx=n/2=3=3",
    "x=未知\nx+4=5+4=9", "n=4\nn+1=5+0=5", "x=0\nr=4/x=1+2=3",
    "a=7\nb=a+1=8+1=9\n改为 8"]) assert.equal(inspect(text).type,null,text);
});

test("步骤号和变量作用域按学生原文保留，不能把最终正确当作之前每一步都正确", () => {
  assert.match(inspect("第3步： n=6\n第4步：n+7=12\n第5步：12+1=13").reason,/第 4 步.*13/);
  assert.match(inspect("题目已知每页8行\n第2步：a=8*5=40\n第4步：a-2=39").reason,/第 4 步.*38/);
  assert.match(inspect("a=5\nb=a*2=11\na=8\nb=a*2=16").reason,/第 2 步.*10/);
  assert.equal(inspect("a=8\nb=a+1=8+1=10\nb=a+1=8+1=9").type,null);
  assert.equal(inspect("a=8\nb=a+1=8+1=10\nb=已更正").type,null);
  assert.equal(inspect("反例：\n3+4=5\n请找错").type,null);
});

test("合并的合法前置步骤不能遮住下一处错误，闭包支持显式编号和依赖", () => {
  const q="给定 F={A→B,B→C,C→DE}，求 (A)+。";
  assert.match(inspect("X0={A}\n由 B→C 得 X1={ABC}\n由 C→DE 得 X2={ABCD}",q).reason,/第 3 步.*漏.*E/);
  assert.match(inspect("第1步：X0={A}\n第2步：由 B→C 得 X1={AC}\n第3步：最终闭包={ABCDE}",q).reason,/第 2 步.*缺少 B/);
  assert.match(inspect("第3步：X0={A}\n第4步：X1={ABC}\n第5步：最终闭包={AC}",q).reason,/第 5 步.*B/);
  assert.equal(inspect("X0={A}\n由 B→C 得 X1={ABC}\n最终闭包={ABCDE}",q).type,null);
  assert.equal(inspect("X0={A}\n由 B→C 得 X1={AC}\n更正为 X1={AB}",q).type,null);
});

test("多个信号按过程先后取第一处，拒绝无法核实的顺序", () => {
  const q="查询 stock 至少 50 的记录";
  const earliest = inspect("第1步：stock>50\n第2步：7*8=55",q);
  assert.equal(earliest.type, "BOUNDARY_ERROR");
  assert.match(earliest.reason, /第 1 步.*50/);
  assert.match(inspect("第2步：7*8=55\n第4步：stock>50",q).reason,/第 2 步.*56/);
  assert.equal(inspect("第2步：stock>50\n第1步：7*8=55",q).type,null);
  assert.equal(inspect("第1步：stock>50\n第1步：7*8=55",q).type,null);
});

test("聚合条件沿用原步骤号，区分跳号、未编号和已更正的过程", () => {
  const hint = text => inspect(text, "按院系统计每组人数，筛选超过5人的组");
  const group = "GROUP BY dept", check = "WHERE COUNT(*)>5";
  assert.match(hint("第3步：" + group + "\n第5步：" + check).reason, /第 5 步.*WHERE/);
  assert.match(hint("步骤4：" + check + "\n步骤7：" + group).reason, /第 4 步.*WHERE/);
  assert.match(hint(group + "\n" + check).reason, /第 2 步.*WHERE/);
  assert.equal(hint("第3步：" + group + "\n第2步：" + check).type, null);
  assert.equal(hint("第3步：" + group + "\n第5步：" + check + "，改为 HAVING COUNT(*)>5").type, null);
});

test("已证实的代入错误不被后续未知项掩盖", () => {
  assert.match(inspect("n=12\nm=n+5=13+5=x\n4*2=9").reason, /第 2 步.*17/);
  assert.equal(inspect("n=12\nm=n+5=x=13+5").type, null);
  assert.equal(inspect("n=12\nm=n+5=12+5=x").type, null);
});

test("多步统计先核对分组位置，再看后续计算，改正后不再归因", () => {
  const q = "分组统计每组人数";
  const bad = "WHERE COUNT(*) > 2\nGROUP BY dept";
  assert.match(inspect(bad+"\n5+3=9",q).reason,/第 1 步.*WHERE/);
  assert.match(inspect("5+3=9\n"+bad,q).reason,/第 1 步.*8/);
  assert.equal(inspect(bad+"\n改为 HAVING COUNT(*) > 2",q).type,null);
  assert.equal(inspect("",q).type,null);
});
