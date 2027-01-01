import { test } from "node:test";
import assert from "node:assert/strict";
import * as display from "../src/utils/format.ts";

test("计划和首页按本地周一计算，跨年和闰日不修改传入日期", () => {
  const sunday = new Date(2023, 0, 1, 23, 30);
  const monday = display.mondayOf(sunday);
  assert.equal(display.formatDate(monday), "2022-12-26");
  assert.equal(display.formatDate(display.addDays(monday, 6)), "2023-01-01");
  assert.equal(display.formatDate(sunday), "2023-01-01");
  assert.equal(display.formatDate(display.addDays(new Date(2024, 2, 1), -1)), "2024-02-29");
});

test("百分比和时长区分空值、零与临界单位", () => {
  assert.deepEqual([null, 0, 0.556].map(display.pct), ["—", "0%", "56%"]);
  assert.deepEqual([null, 0, 59, 60, 3599, 3600].map(display.duration),
    ["—", "—", "59 秒", "1 分", "59 分", "1 小时"]);
});

test("推荐层级保留未知值，空值由页面选择兜底文字", () => {
  assert.equal(typeof display.layerLabel, "function");
  assert.deepEqual(["CONSOLIDATE", "VARIANT", "ADVANCE", "NEXT"].map(x => display.layerLabel(x)),
    ["同点巩固", "变式迁移", "进阶挑战", "NEXT"]);
  assert.equal(display.layerLabel(undefined), "推荐");
  assert.equal(display.layerLabel("", ""), "");
});
