import { test } from "node:test";
import assert from "node:assert/strict";
import { layoutChapters, graphPoints, graphLines, neighbors } from "../src/utils/graphLayout.ts";
import { useGraphViewport } from "../src/composables/useGraphViewport.ts";

const meta = new Map([[50, { chapterNo: 1, title: "基础" }]]);
const items = Array.from({ length: 7 }, (_, i) => ({ id: "KP010" + (7 - i), chapterId: 50 }));
const input = [{ id: "B", chapterId: 2 }, ...items, { chapterId: 3 }, { id: "章外" }];
const weak = new Set(["KP0101"]);
const columnWidth = 1120 / 3;
const step = columnWidth + 16;

test("总览按教材章号排版，每章只取前三个有效编号，清单顺序不变", () => {
  const chapters = layoutChapters(input, meta);
  assert.deepEqual(chapters.map(c => [c.label, c.x]), [["第 1 章 · 基础", 24], ["第 2 章", 24 + step], ["第 3 章", 24 + 2 * step]]);
  const points = graphPoints(chapters, null, weak);
  assert.deepEqual(points.map(p => p.id), ["KP0101", "KP0102", "KP0103", "B"]);
  assert.deepEqual(points[0], {
    id: "KP0101", name: "KP0101", codeText: "1·01", labelText: "KP0101",
    x: 60, y: 124, labelX: 88, labelY: 129, r: 17, hitWidth: columnWidth - 54, weak: true
  });
  assert.equal(points[3].codeText, "B");
  assert.equal(input[1].id, "KP0107");
});

test("展开六点使用两列，七点换三列，保留命中宽度和标签截断", () => {
  const six = items.slice(1).map(n => ({ ...n, name: "长".repeat(36) }));
  const a = graphPoints(layoutChapters(six, meta), 50, weak);
  const b = graphPoints(layoutChapters(items, meta), 50, weak);
  assert.deepEqual([a.length, a[1].x, a[0].hitWidth, a[0].labelText], [6, 646, 502, "长".repeat(33) + "…"]);
  assert.deepEqual([b.length, b[0].r, b[2].y, b[2].x], [7, 18, 78, 66 + 2 * (1088 / 3 + 24)]);
  assert.deepEqual(graphPoints(layoutChapters(input, meta), 3, weak), []);
  assert.deepEqual(graphPoints([], 99, weak), []);
});

test("可见连线沿用原始序号，邻接高亮仍包含未展示的点", () => {
  const points = graphPoints(layoutChapters(input, meta), null, weak);
  const edges = [{ source: "B", target: "KP0107" }, { source: "KP0101", target: "B" }, {}];
  assert.deepEqual(graphLines(edges, points), [
    { id: "edge-1", sourceId: "KP0101", targetId: "B", x1: 60, y1: 124, x2: 60 + step, y2: 124 }
  ]);
  assert.deepEqual(neighbors(edges, "B"), new Set(["KP0107", "KP0101"]));
  assert.deepEqual(neighbors(edges, ""), new Set());
});

function viewport() {
  const state = useGraphViewport(1200, 620);
  state.svgRef.value = {
    getScreenCTM: () => null,
    getBoundingClientRect: () => ({ left: 10, top: 20, width: 600, height: 310 })
  };
  return state;
}

test("按钮锚点、缩放上下限和滚轮交还页面", () => {
  const v = viewport();
  v.zoomBy(1.2);
  assert.equal(v.viewportTransform.value, "translate(-80 -60) scale(1.2)");
  for (const [factor, deltaY] of [[100, -1], [0.01, 1]]) {
    v.zoomBy(factor);
    let prevented = 0;
    const wheel = { clientX: 50, clientY: 70, deltaY, preventDefault() { prevented++; } };
    v.onWheel(wheel);
    assert.equal(prevented, 0);
    v.onWheel({ ...wheel, deltaY: -deltaY });
    assert.equal(prevented, 1);
  }
  v.resetView();
  assert.equal(v.viewportTransform.value, "translate(0 0) scale(1)");
});

test("鼠标点击节点不拖动，双指忽略第三指，松开一指后接续平移", () => {
  const v = viewport();
  const touch = (pointerId, clientX) => ({
    pointerId, clientX, clientY: 20, button: 0, pointerType: "touch",
    target: { closest: () => true }, currentTarget: v.svgRef.value
  });
  v.onPointerDown({ ...touch(1, 10), pointerType: "mouse" });
  assert.equal(v.dragging.value, false);
  v.onPointerDown(touch(1, 10));
  v.onPointerDown(touch(2, 60));
  v.onPointerDown(touch(3, 70));
  v.onPointerMove(touch(2, 110));
  assert.equal(v.viewportTransform.value, "translate(-100 0) scale(2)");
  v.onPointerUp(touch(2, 110));
  v.onPointerMove(touch(1, 20));
  assert.equal(v.viewportTransform.value, "translate(-80 0) scale(2)");
  v.onPointerUp(touch(1, 20));
  assert.equal(v.dragging.value, false);
});

test("鼠标平移期间的独立触摸事件不接管拖动或触发缩放", () => {
  const v = viewport();
  const mouse = { pointerId: 1, pointerType: "mouse", button: 0, clientX: 100, clientY: 100, currentTarget: v.svgRef.value };
  const touch = { ...mouse, pointerId: 99, pointerType: "touch", clientX: 135 };
  v.onPointerDown(mouse);
  v.onPointerMove({ ...mouse, clientX: 130 });
  const before = v.viewportTransform.value;
  v.onPointerDown(touch);
  v.onPointerMove({ ...touch, clientX: 200 });
  assert.equal(v.viewportTransform.value, before);
  v.onPointerUp(touch);
  v.onPointerMove({ ...mouse, clientX: 150 });
  assert.equal(v.viewportTransform.value, "translate(100 0) scale(1)");
});
