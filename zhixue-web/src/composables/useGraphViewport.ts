import { computed, ref } from "vue";

type PointerPoint = { x: number; y: number };
const pointDistance = (a: PointerPoint, b: PointerPoint) => Math.hypot(a.x - b.x, a.y - b.y);

export function useGraphViewport(width: number, height: number) {
  const svgRef = ref<SVGSVGElement | null>(null);
  const scale = ref(1);
  const tx = ref(0);
  const ty = ref(0);
  const dragging = ref(false);
  const viewportTransform = computed(
    () => `translate(${tx.value} ${ty.value}) scale(${scale.value})`
  );

  /** 屏幕坐标 → SVG viewBox 坐标；getScreenCTM 自动处理 viewBox、letterbox 与容器缩放 */
  const clientToViewBox = (clientX: number, clientY: number) => {
    const svg = svgRef.value;
    if (!svg) return null;
    const ctm = svg.getScreenCTM();
    if (ctm && ctm.a && ctm.d) {
      return new DOMPoint(clientX, clientY).matrixTransform(ctm.inverse());
    }
    const rect = svg.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    return {
      x: ((clientX - rect.left) / rect.width) * width,
      y: ((clientY - rect.top) / rect.height) * height
    };
  };

  /** 把 scale 设到 next，并让 viewBox 坐标 (cx,cy) 保持不动 */
  const applyScale = (next: number, cx: number, cy: number) => {
    const target = Math.min(2.5, Math.max(0.6, next));
    if (target === scale.value) return false;
    const ratio = target / scale.value;
    tx.value = cx - (cx - tx.value) * ratio;
    ty.value = cy - (cy - ty.value) * ratio;
    scale.value = target;
    return true;
  };
  // 按钮沿用原锚点；滚轮和双指使用实际触点。
  const zoomBy = (factor: number) => applyScale(scale.value * factor, 400, 300);
  const resetView = () => {
    scale.value = 1;
    tx.value = 0;
    ty.value = 0;
  };

  const onWheel = (event: WheelEvent) => {
    const anchor = clientToViewBox(event.clientX, event.clientY);
    if (!anchor) return;
    const factor = event.deltaY < 0 ? 1.15 : 0.87;
    // 到达边界后把滚轮还给页面。
    if (applyScale(scale.value * factor, anchor.x, anchor.y)) event.preventDefault();
  };

  const pointers = new Map<number, PointerPoint>();
  let pointerType = "";
  let panStart = { x: 0, y: 0, tx: 0, ty: 0 };
  function startPan(anchor: PointerPoint | null) {
    dragging.value = !!anchor;
    if (anchor) panStart = { x: anchor.x, y: anchor.y, tx: tx.value, ty: ty.value };
  }

  let pinchStart: { distance: number; scale: number } | null = null;

  const onPointerDown = (event: PointerEvent) => {
    const target = event.target as Element | null;
    // 鼠标/触控笔首指落在节点上视为点击；触摸必须始终记录，才能识别落在节点上的双指缩放
    if (pointers.size === 0 && event.pointerType !== "touch" && target?.closest(".graph-node, .chapter-node")) return;
    // 鼠标或笔正在拖动时，另一种设备的触点不能加入本次手势。
    if (event.button !== 0 || (pointers.size && event.pointerType !== pointerType)) return;
    if (pointers.size >= 2) return; // 最多两指；第三指忽略
    const anchor = clientToViewBox(event.clientX, event.clientY);
    if (!anchor) return;
    pointerType = event.pointerType;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    (event.currentTarget as SVGSVGElement).setPointerCapture?.(event.pointerId);
    if (pointers.size === 1) {
      startPan(anchor);
      return;
    }
    // 第二指按下：停止单指拖拽，进入双指缩放；双指不重置 panStart
    const [first, second] = pointers.values();
    pinchStart = { distance: Math.max(pointDistance(first, second), 1), scale: scale.value };
    dragging.value = false;
  };

  const onPointerMove = (event: PointerEvent) => {
    if (!pointers.has(event.pointerId)) return;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (pinchStart && pointers.size === 2) {
      const [first, second] = pointers.values();
      const anchor = clientToViewBox((first.x + second.x) / 2, (first.y + second.y) / 2);
      if (!anchor) return;
      // 每次从“按下时的 scale”算目标，避免多次 pointermove 累积误差
      applyScale(pinchStart.scale * (pointDistance(first, second) / pinchStart.distance),
        anchor.x, anchor.y);
      return;
    }
    if (!dragging.value) return;
    const current = clientToViewBox(event.clientX, event.clientY);
    if (!current) return;
    tx.value = panStart.tx + (current.x - panStart.x);
    ty.value = panStart.ty + (current.y - panStart.y);
  };

  const onPointerUp = (event: PointerEvent) => {
    if (!pointers.has(event.pointerId)) return;
    pointers.delete(event.pointerId);
    (event.currentTarget as SVGSVGElement).releasePointerCapture?.(event.pointerId);
    // 双指变单指时从剩余触点重新计算平移起点，防止跳回。
    const [remaining] = pointers.values();
    pinchStart = null;
    startPan(remaining ? clientToViewBox(remaining.x, remaining.y) : null);
  };

  return { svgRef, dragging, viewportTransform, zoomBy, resetView, onWheel, onPointerDown, onPointerMove, onPointerUp };
}
