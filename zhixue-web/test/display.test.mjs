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

test("列表时间保留服务端的日期和分钟，缺失、短日期与异常输入可区分", () => {
  assert.equal(display.displayTime("2026-11-30T08:04:05+08:00"), "2026-11-30 08:04");
  assert.equal(display.displayTime("2026-11-30 12:45:10"), "2026-11-30 12:45");
  assert.equal(display.displayTime("2026-11-30"), "2026-11-30");
  assert.equal(display.displayTime("时间待定"), "时间待定");
  assert.equal(display.displayTime(null), "—");
  assert.equal(display.displayTime("", "暂无活跃"), "暂无活跃");
});
