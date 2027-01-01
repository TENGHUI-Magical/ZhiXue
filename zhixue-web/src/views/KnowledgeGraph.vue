<template>
  <div class="page report-page">
    <div class="page-head">
      <div>
        <h2>课程知识图谱</h2>
        <p class="sub">按章节浏览先修关系，选择知识点查看讲解和练习。</p>
      </div>
      <div class="graph-tools">
        <el-select
          v-model="chapterFilter"
          clearable
          placeholder="全部章节"
          size="small"
          class="chapter-select"
          aria-label="按章节筛选知识点"
        >
          <el-option
            v-for="chapter in chapterOptions"
            :key="chapter"
            :label="chapterLabel(chapter)"
            :value="chapter"
          />
        </el-select>
        <el-select
          class="graph-search"
          :model-value="activeId || undefined"
          filterable
          aria-label="搜索图中知识点"
          placeholder="输入名称或编号"
          no-match-text="当前范围未找到知识点"
          @change="openNode"
        >
          <el-option
            v-for="node in visibleNodes" :key="node.id"
            :value="node.id || ''" :disabled="!node.id"
            :label="node.id + ' · ' + node.name"
          />
        </el-select>
        <div class="legend">
          <span class="dot weak" /> 薄弱知识点
          <span class="dot normal" /> 其他知识点
        </div>
      </div>
    </div>

    <PageState
      :loading="loading"
      :error="error"
      :empty="!loading && !error && nodes.length === 0"
      empty-text="课程暂无知识点图谱数据。"
      @retry="load"
    >
      <template #empty-action>
        <el-button type="primary" @click="router.push('/diagnosis')">开始诊断</el-button>
      </template>

      <el-card class="graph-card">
        <button
          v-if="chapterFilter != null"
          type="button"
          class="chapter-back"
          aria-label="返回全课程"
          @click="showAllChapters"
        >
          ← 返回全课程
        </button>
        <div v-if="visibleNodes.length" class="graph-controls" role="group" aria-label="图谱缩放与视图">
          <button type="button" aria-label="放大" @click="zoomBy(1.2)">+</button>
          <button type="button" aria-label="缩小" @click="zoomBy(0.83)">−</button>
          <button type="button" aria-label="重置视图" @click="resetView">重置</button>
        </div>
        <svg
          v-if="visibleNodes.length"
          ref="svgRef"
          class="graph-svg"
          :class="{ dragging }"
          viewBox="0 0 1200 620"
          role="group"
          aria-label="知识点先修关系图；默认按章节聚合，点击章名展开，点击知识点查看详情"
          @wheel="onWheel"
          @pointerdown="onPointerDown"
          @pointermove="onPointerMove"
          @pointerup="onPointerUp"
          @pointercancel="onPointerUp"
        >
          <defs>
            <marker
              id="kg-arrow"
              viewBox="0 0 10 10"
              refX="16"
              refY="5"
              markerWidth="6"
              markerHeight="6"
              orient="auto-start-reverse"
            >
              <path d="M 0 0 L 10 5 L 0 10 z" fill="var(--app-border-strong)" />
            </marker>
          </defs>
          <g class="graph-viewport" :transform="viewportTransform">
            <g v-if="chapterFilter == null" class="chapter-groups">
              <g v-for="chapter in chapterLayouts" :key="chapter.id" class="chapter-group">
                <rect
                  class="chapter-card"
                  :x="chapter.x"
                  :y="chapter.y"
                  :width="chapter.width"
                  :height="chapter.height"
                  rx="14"
                />
                <g
                  class="chapter-node"
                  role="button"
                  tabindex="0"
                  :aria-label="`展开${chapter.label}，共 ${chapter.nodes.length} 个知识点`"
                  @click="expandChapter(chapter.id)"
                  @keydown.enter.prevent="expandChapter(chapter.id)"
                  @keydown.space.prevent="expandChapter(chapter.id)"
                >
                  <rect
                    class="chapter-hit"
                    :x="chapter.x + 1"
                    :y="chapter.y + 1"
                    :width="chapter.width - 2"
                    height="66"
                    rx="13"
                  />
                  <text :x="chapter.x + 18" :y="chapter.y + 29" class="chapter-label">
                    {{ chapter.shortLabel }}
                  </text>
                  <text :x="chapter.x + 18" :y="chapter.y + 52" class="chapter-meta">
                    {{ chapter.nodes.length }} 个知识点 · 点击展开
                  </text>
                  <title>{{ chapter.label }}，共 {{ chapter.nodes.length }} 个知识点</title>
                </g>
              </g>
            </g>
            <line
              v-for="edge in edgeLines"
              :key="edge.id"
              :class="['graph-edge', { active: isEdgeActive(edge), dim: activeId && !isEdgeActive(edge) }]"
              :x1="edge.x1"
              :y1="edge.y1"
              :x2="edge.x2"
              :y2="edge.y2"
              stroke-width="1.2"
              marker-end="url(#kg-arrow)"
            />
            <g
              v-for="node in nodePoints"
              :key="node.id"
              :class="[
                'graph-node',
                {
                  active: node.id === activeId,
                  adjacent: adjacentIds.has(node.id),
                  dim: activeId && node.id !== activeId && !adjacentIds.has(node.id)
                }
              ]"
              role="button"
              tabindex="0"
              :aria-label="`${node.id} ${node.name}`"
              @click="openNode(node.id)"
              @keydown.enter.prevent="openNode(node.id)"
              @keydown.space.prevent="openNode(node.id)"
            >
              <rect
                class="node-hit"
                :x="node.x - node.r"
                :y="node.y - 24"
                :width="node.hitWidth"
                height="48"
                rx="8"
              />
              <circle
                :cx="node.x"
                :cy="node.y"
                :r="node.r"
                :class="['node-circle', { weak: node.weak }]"
              />
              <text
                :x="node.x"
                :y="node.y + 4"
                text-anchor="middle"
                class="node-code"
              >
                {{ node.codeText }}
              </text>
              <text
                :x="node.labelX"
                :y="node.labelY"
                text-anchor="start"
                class="node-label"
              >
                {{ node.labelText }}
              </text>
              <title>{{ node.id }} {{ node.name }}</title>
            </g>
          </g>
        </svg>
        <div v-if="!visibleNodes.length" class="graph-empty">
          <BrandEmpty description="本章暂无知识点" />
        </div>
        <div class="graph-note">
          <template v-if="chapterFilter == null">
            课程共 {{ visibleNodes.length }} 个知识点；当前按 {{ chapterLayouts.length }} 章展示 {{ nodePoints.length }} 个代表知识点与 {{ edgeLines.length }} 条可见先修关系。点击章名展开全部，点击知识点查看详情。
          </template>
          <template v-else>
            已筛选{{ chapterNoLabel(chapterFilter) }}，显示本章 {{ visibleNodes.length }} 个知识点与 {{ edgeLines.length }} 条先修关系；点击知识点查看详情。
          </template>
          完整名称见下方“知识点清单”。
          <a class="mobile-list-jump" href="#kp-list">节点太小？按清单浏览</a>
        </div>
      </el-card>

      <el-card v-if="visibleNodes.length" id="kp-list" header="知识点清单" class="list-card">
        <div class="node-list">
          <el-tag
            v-for="node in visibleNodes"
            :key="node.id"
            :type="weakIds.has(node.id ?? '') ? 'danger' : 'info'"
            class="node-tag"
            role="button"
            tabindex="0"
            @click="openNode(node.id)"
            @keydown.enter.prevent="openNode(node.id)"
            @keydown.space.prevent="openNode(node.id)"
          >
            {{ node.id }} {{ node.name }}
          </el-tag>
        </div>
      </el-card>
    </PageState>

    <el-drawer
      v-model="drawerVisible"
      title="知识点详情"
      :size="isMobile ? '82%' : '480px'"
      :direction="isMobile ? 'btt' : 'rtl'"
      class="kp-drawer"
      :class="{ 'glass-sheet': isMobile }"
      append-to-body
      @closed="activeId = ''"
    >
      <el-skeleton v-if="detailLoading" :rows="5" animated />
      <el-alert v-else-if="detailError" :title="detailError" type="error" show-icon :closable="false" />
      <template v-else-if="detail">
        <h3 class="kp-title">{{ detail.kpId }} {{ detail.name }}</h3>
        <div class="kp-meta">
          <el-tag size="small">{{ detail.dimensionKey || "未分维度" }}</el-tag>
          <el-tag size="small" type="info">{{ detail.textbookPage || "页码待定" }}</el-tag>
        </div>
        <el-button type="primary" class="kp-practice" :loading="practiceLoading" @click="startPractice">
          开始练习
        </el-button>
        <section v-if="review" class="prereq">
          <h4>{{ review.evidence ? "建议复习顺序" : "直接先修" }}</h4>
          <p v-if="review.evidence">
            {{ nodeNames.get(review.evidence.kpId) || review.evidence.kpId }}已练
            {{ review.evidence.sampleCount }} 次，掌握度 {{ Math.round(review.evidence.mastery * 100) }}%。
          </p>
          <ol>
            <li v-for="id in review.ids" :key="id">
              <span v-if="id === activeId" aria-current="step">{{ nodeNames.get(id) || id }}（当前）</span>
              <button v-else type="button" @click="openNode(id)">{{ nodeNames.get(id) || id }}</button>
            </li>
          </ol>
        </section>
        <p class="kp-text">{{ detail.conceptText || "暂无概念切片" }}</p>
        <p v-if="misconceptionText" class="kp-text muted">
          <strong>常见误区：</strong>{{ misconceptionText }}
        </p>
      </template>
    </el-drawer>

    <QuestionPracticeDrawer
      v-model="practiceVisible"
      :q-id="practiceQId"
      :kp-id="practiceKpId"
      :recommendation-id="practiceRecommendationId"
      @completed="practiceVisible = false"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import PageState from "../components/PageState.vue";
import BrandEmpty from "../components/BrandEmpty.vue";
import QuestionPracticeDrawer from "../components/QuestionPracticeDrawer.vue";
import { DEFAULT_COURSE_ID, getRecommendations } from "../api/diagnosis";
import {
  getKnowledgeGraph,
  getKnowledgePoint,
  listChapters,
  listCourses,
  type Chapter,
  type GraphEdge,
  type GraphNode,
  type KnowledgePointDetail
} from "../api/course";
import { getPortrait, type WeakestKp } from "../api/portrait";
import { prerequisitePath } from "../utils/prerequisitePath";
import { normalizeLineBreaks } from "../utils/text";
import { useIsMobile } from "../composables/useBreakpoint";

const router = useRouter();
const route = useRoute();
const isMobile = useIsMobile();
const loading = ref(false);
const error = ref("");
const nodes = ref<GraphNode[]>([]);
const edges = ref<GraphEdge[]>([]);
const weakEvidence = ref<WeakestKp[]>([]);
const weakIds = computed(() => new Set(weakEvidence.value.map(item => item.kpId).filter(Boolean)));
const nodeNames = computed(() => new Map(nodes.value.map(node => [node.id, node.name])));
const drawerVisible = ref(false);
const detailLoading = ref(false);
const detailError = ref("");
const detail = ref<KnowledgePointDetail | null>(null);
const practiceVisible = ref(false);
const practiceLoading = ref(false);
const practiceQId = ref("");
const practiceKpId = ref("");
const practiceRecommendationId = ref<number | null>(null);
const chapterFilter = ref<number | null>(null);
const svgRef = ref<SVGSVGElement | null>(null);
const scale = ref(1);
const tx = ref(0);
const ty = ref(0);
const activeId = ref("");
const review = computed(() => prerequisitePath(activeId.value, nodes.value, edges.value, weakEvidence.value));
const dragging = ref(false);

const chapters = ref<Chapter[]>([]);

/** chapterId 是 course_chapter 主键，展示章号必须用教材章号 chapterNo（契约 chapters 接口）。 */
const chapterMeta = computed(() => {
  const map = new Map<number, Chapter>();
  for (const chapter of chapters.value) {
    if (typeof chapter.chapterId === "number") map.set(chapter.chapterId, chapter);
  }
  return map;
});

const chapterOptions = computed(() =>
  Array.from(
    new Set(
      nodes.value
        .map((node) => node.chapterId)
        .filter((id): id is number => typeof id === "number")
    )
  ).sort((a, b) => {
    const noA = chapterMeta.value.get(a)?.chapterNo;
    const noB = chapterMeta.value.get(b)?.chapterNo;
    return (noA ?? a) - (noB ?? b);
  })
);

const chapterLabel = (chapterId: number) => {
  const meta = chapterMeta.value.get(chapterId);
  if (meta?.chapterNo == null) return `第 ${chapterId} 章`;
  return meta.title ? `第 ${meta.chapterNo} 章 · ${meta.title}` : `第 ${meta.chapterNo} 章`;
};

const chapterNoLabel = (chapterId: number) => {
  const meta = chapterMeta.value.get(chapterId);
  return meta?.chapterNo != null ? `第 ${meta.chapterNo} 章` : `第 ${chapterId} 章`;
};

const visibleNodes = computed(() =>
  chapterFilter.value == null
    ? nodes.value
    : nodes.value.filter((node) => node.chapterId === chapterFilter.value)
);

const GRAPH_WIDTH = 1200;
const GRAPH_HEIGHT = 620;
const truncate = (text: string, max: number) =>
  text.length > max ? `${text.slice(0, max)}…` : text;
const compactCode = (id: string) => {
  const match = /^KP(\d{2})(\d{2})$/i.exec(id);
  return match ? `${Number(match[1])}·${match[2]}` : id;
};
const sortNodes = (items: GraphNode[]) => [...items]
  .filter((node) => !!node.id)
  .sort((a, b) => (a.id ?? "").localeCompare(b.id ?? ""));

const chapterGroups = computed(() =>
  chapterOptions.value.map((id) => ({
    id,
    label: chapterLabel(id),
    nodes: sortNodes(nodes.value.filter((node) => node.chapterId === id))
  }))
);

/** 默认每章一个固定网格卡片，标签按格子排布，从布局上避免 81 点互相遮挡。 */
const chapterLayouts = computed(() => {
  const groups = chapterGroups.value;
  const columns = groups.length <= 3 ? Math.max(groups.length, 1) : 4;
  const rows = Math.max(Math.ceil(groups.length / columns), 1);
  const margin = 24;
  const gap = 16;
  const width = (GRAPH_WIDTH - margin * 2 - gap * (columns - 1)) / columns;
  const height = (GRAPH_HEIGHT - margin * 2 - gap * (rows - 1)) / rows;
  return groups.map((group, index) => ({
    ...group,
    shortLabel: truncate(group.label, Math.max(8, Math.floor((width - 36) / 16))),
    x: margin + (index % columns) * (width + gap),
    y: margin + Math.floor(index / columns) * (height + gap),
    width,
    height
  }));
});

const nodePoints = computed(() => {
  if (chapterFilter.value == null) {
    return chapterLayouts.value.flatMap((chapter) =>
      chapter.nodes.slice(0, 3).map((node, index) => {
        const id = node.id as string;
        const x = chapter.x + 36;
        const y = chapter.y + 100 + index * 64;
        return {
          id,
          name: node.name ?? id,
          codeText: compactCode(id),
          labelText: truncate(node.name ?? id, Math.max(8, Math.floor((chapter.width - 86) / 14))),
          x,
          y,
          labelX: x + 28,
          labelY: y + 5,
          r: 17,
          hitWidth: chapter.width - 54,
          weak: weakIds.value.has(id)
        };
      })
    );
  }

  const visible = sortNodes(visibleNodes.value);
  const count = visible.length;
  if (!count) return [];
  const columns = count <= 6 ? 2 : 3;
  const rows = Math.ceil(count / columns);
  const marginX = 32;
  const marginY = 32;
  const gapX = 24;
  const gapY = 18;
  const cellWidth = (GRAPH_WIDTH - marginX * 2 - gapX * (columns - 1)) / columns;
  const cellHeight = (GRAPH_HEIGHT - marginY * 2 - gapY * (rows - 1)) / rows;
  return visible.map((node, index) => {
    const id = node.id as string;
    const x = marginX + (index % columns) * (cellWidth + gapX) + 34;
    const y = marginY + Math.floor(index / columns) * (cellHeight + gapY) + Math.min(cellHeight / 2, 46);
    return {
      id,
      name: node.name ?? id,
      codeText: compactCode(id),
      labelText: truncate(node.name ?? id, Math.max(8, Math.floor((cellWidth - 90) / 14))),
      x,
      y,
      labelX: x + 28,
      labelY: y + 5,
      r: 18,
      hitWidth: cellWidth - 54,
      weak: weakIds.value.has(id)
    };
  });
});

const byId = computed(() => new Map(nodePoints.value.map((node) => [node.id, node])));

const edgeLines = computed(() =>
  edges.value
    .map((edge, index) => {
      const source = edge.source ? byId.value.get(edge.source) : undefined;
      const target = edge.target ? byId.value.get(edge.target) : undefined;
      if (!source || !target) return null;
      return {
        id: `edge-${index}`,
        sourceId: edge.source ?? "",
        targetId: edge.target ?? "",
        x1: source.x,
        y1: source.y,
        x2: target.x,
        y2: target.y
      };
    })
    .filter((edge): edge is NonNullable<typeof edge> => !!edge)
);

const MIN_SCALE = 0.6;
const MAX_SCALE = 2.5;
const clamp = (value: number, min: number, max: number) => Math.min(max, Math.max(min, value));
const viewportTransform = computed(
  () => `translate(${tx.value} ${ty.value}) scale(${scale.value})`
);

/** 屏幕坐标 → SVG viewBox 坐标；getScreenCTM 自动处理 viewBox、letterbox 与容器缩放 */
const clientToViewBox = (clientX: number, clientY: number) => {
  const svg = svgRef.value;
  if (!svg) return null;
  const ctm = svg.getScreenCTM();
  if (ctm && ctm.a && ctm.d) {
    const point = new DOMPoint(clientX, clientY).matrixTransform(ctm.inverse());
    return { x: point.x, y: point.y };
  }
  const rect = svg.getBoundingClientRect();
  if (!rect.width || !rect.height) return null;
  return {
    x: ((clientX - rect.left) / rect.width) * GRAPH_WIDTH,
    y: ((clientY - rect.top) / rect.height) * GRAPH_HEIGHT
  };
};

/** 把 scale 设到 next，并让 viewBox 坐标 (cx,cy) 保持不动 */
const applyScale = (next: number, cx = GRAPH_WIDTH / 2, cy = GRAPH_HEIGHT / 2) => {
  const target = clamp(next, MIN_SCALE, MAX_SCALE);
  if (target === scale.value) return false;
  const ratio = target / scale.value;
  tx.value = cx - (cx - tx.value) * ratio;
  ty.value = cy - (cy - ty.value) * ratio;
  scale.value = target;
  return true;
};
const zoomAt = (factor: number, cx = 400, cy = 300) => applyScale(scale.value * factor, cx, cy);
const zoomBy = (factor: number) => zoomAt(factor);
const resetView = () => {
  scale.value = 1;
  tx.value = 0;
  ty.value = 0;
};

const onWheel = (event: WheelEvent) => {
  const anchor = clientToViewBox(event.clientX, event.clientY);
  if (!anchor) return;
  const factor = event.deltaY < 0 ? 1.15 : 0.87;
  const next = clamp(scale.value * factor, MIN_SCALE, MAX_SCALE);
  // 已到缩放边界时把滚轮还给页面，避免整页卡在图谱上
  if (next === scale.value) return;
  event.preventDefault();
  applyScale(next, anchor.x, anchor.y);
};

type PointerPoint = { x: number; y: number };
const pointers = new Map<number, PointerPoint>();
let panStart = { x: 0, y: 0, tx: 0, ty: 0 };
let activePointerId: number | null = null;
let pinchStart: { distance: number; scale: number } | null = null;
const pointDistance = (a: PointerPoint, b: PointerPoint) => Math.hypot(a.x - b.x, a.y - b.y);

const onPointerDown = (event: PointerEvent) => {
  const target = event.target as Element | null;
  // 鼠标/触控笔首指落在节点上视为点击；触摸必须始终记录，才能识别落在节点上的双指缩放
  if (pointers.size === 0 && event.pointerType !== "touch" && target?.closest(".graph-node, .chapter-node")) return;
  if (event.button !== 0) return;
  if (pointers.size >= 2) return; // 最多两指；第三指忽略
  const anchor = clientToViewBox(event.clientX, event.clientY);
  if (!anchor) return;
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  (event.currentTarget as SVGSVGElement).setPointerCapture?.(event.pointerId);
  if (pointers.size === 1) {
    activePointerId = event.pointerId;
    dragging.value = true;
    panStart = { x: anchor.x, y: anchor.y, tx: tx.value, ty: ty.value };
    return;
  }
  // 第二指按下：停止单指拖拽，进入双指缩放；双指不重置 panStart
  const [first, second] = [...pointers.values()];
  pinchStart = { distance: Math.max(pointDistance(first, second), 1), scale: scale.value };
  dragging.value = false;
  activePointerId = null;
};

const onPointerMove = (event: PointerEvent) => {
  if (!pointers.has(event.pointerId)) return;
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  if (pinchStart && pointers.size === 2) {
    const [first, second] = [...pointers.values()];
    const anchor = clientToViewBox((first.x + second.x) / 2, (first.y + second.y) / 2);
    if (!anchor) return;
    // 每次从“按下时的 scale”算目标，避免多次 pointermove 累积误差
    applyScale(pinchStart.scale * (pointDistance(first, second) / pinchStart.distance),
      anchor.x, anchor.y);
    return;
  }
  if (!dragging.value || event.pointerId !== activePointerId) return;
  const current = clientToViewBox(event.clientX, event.clientY);
  if (!current) return;
  tx.value = panStart.tx + (current.x - panStart.x);
  ty.value = panStart.ty + (current.y - panStart.y);
};

const onPointerUp = (event: PointerEvent) => {
  if (!pointers.has(event.pointerId)) return;
  pointers.delete(event.pointerId);
  (event.currentTarget as SVGSVGElement).releasePointerCapture?.(event.pointerId);
  if (pinchStart && pointers.size === 1) {
    // 双指变单指：剩下那根手指继续平移，避免松手后跳回
    const [remainingId, remaining] = [...pointers.entries()][0];
    const anchor = clientToViewBox(remaining.x, remaining.y);
    pinchStart = null;
    if (anchor) {
      activePointerId = remainingId;
      dragging.value = true;
      panStart = { x: anchor.x, y: anchor.y, tx: tx.value, ty: ty.value };
    } else {
      activePointerId = null;
      dragging.value = false;
    }
    return;
  }
  if (pointers.size === 0) {
    pinchStart = null;
    activePointerId = null;
    dragging.value = false;
  }
};

const isEdgeActive = (edge: { sourceId: string; targetId: string }) =>
  !!activeId.value && (edge.sourceId === activeId.value || edge.targetId === activeId.value);

const adjacentIds = computed(() => {
  const result = new Set<string>();
  if (!activeId.value) return result;
  for (const edge of edges.value) {
    if (edge.source === activeId.value && edge.target) result.add(edge.target);
    if (edge.target === activeId.value && edge.source) result.add(edge.source);
  }
  return result;
});

/** 种子误区可能含字面 \n（如 KP0501），归一化为真实换行后再渲染（见 utils/text） */
const misconceptionText = computed(() => normalizeLineBreaks(detail.value?.misconception));

const expandChapter = (chapterId: number) => {
  chapterFilter.value = chapterId;
};
const showAllChapters = () => {
  chapterFilter.value = null;
};

watch(chapterFilter, () => {
  activeId.value = "";
  drawerVisible.value = false;
  resetView();
});

const load = async () => {
  loading.value = true;
  error.value = "";
  try {
    const [courses, portrait] = await Promise.all([
      listCourses(),
      getPortrait().catch(() => null)
    ]);
    const courseId = courses[0]?.courseId ?? 1;
    const [data, chapterList] = await Promise.all([
      getKnowledgeGraph(courseId),
      listChapters(courseId).catch(() => [] as Chapter[])
    ]);
    chapters.value = chapterList;
    nodes.value = data.nodes ?? [];
    edges.value = data.edges ?? [];
    weakEvidence.value = portrait?.weakestKps ?? [];
    await applyQuery();
  } catch (e) {
    error.value = (e as Error).message || "知识图谱加载失败";
  } finally {
    loading.value = false;
  }
};

let detailSeq = 0;

const openNode = async (id?: string) => {
  if (!id) return;
  const seq = ++detailSeq;
  activeId.value = id;
  drawerVisible.value = true;
  detailLoading.value = true;
  detailError.value = "";
  detail.value = null;
  try {
    const data = await getKnowledgePoint(id);
    if (seq !== detailSeq) return; // 快速切换节点时丢弃旧响应
    detail.value = data;
  } catch (e) {
    if (seq !== detailSeq) return;
    detailError.value = (e as Error).message || "知识点详情加载失败";
  } finally {
    if (seq === detailSeq) detailLoading.value = false;
  }
};

const startPractice = async () => {
  const kpId = activeId.value || detail.value?.kpId || "";
  if (!kpId || practiceLoading.value) return;
  practiceLoading.value = true;
  try {
    const recommendations = await getRecommendations({ kpId, courseId: DEFAULT_COURSE_ID });
    const first = recommendations[0];
    if (!first) {
      ElMessage.info("该知识点暂无推荐练习");
      return;
    }
    practiceQId.value = first.qId;
    practiceKpId.value = kpId;
    practiceRecommendationId.value = first.recommendationId ?? null;
    drawerVisible.value = false;
    practiceVisible.value = true;
  } catch (e) {
    ElMessage.error((e as Error).message || "练习加载失败，请重试");
  } finally {
    practiceLoading.value = false;
  }
};

/** 深链：?chapterId=3 先筛选章节；?kpId=KP0301 自动打开节点详情（来自画像/今日的深链） */
const applyQuery = async () => {
  const chapterRaw = route.query.chapterId;
  const chapter = typeof chapterRaw === "string" ? Number(chapterRaw) : NaN;
  if (Number.isFinite(chapter) && chapter > 0) {
    chapterFilter.value = chapter;
    // 等筛选 watch 执行完（会清 activeId/关抽屉）再打开深链节点
    await nextTick();
  }
  const kpRaw = route.query.kpId;
  const kpId = typeof kpRaw === "string" ? kpRaw.trim() : "";
  if (kpId && nodes.value.some((node) => node.id === kpId)) {
    await openNode(kpId);
  }
};

onMounted(load);
</script>

<style scoped>
.page {
  max-width: var(--app-page-max);
  /* 图谱卡下方保留一档留白：滚轮在缩放边界交还页面时，页面本身必须有可滚动余量 */
  padding-bottom: var(--app-space-6);
}
.graph-search { width: 192px; }
.graph-tools {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.chapter-select {
  width: 150px;
}
.graph-empty {
  padding: 18px 0 6px;
}
.legend {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
}
.legend .dot {
  width: 8px;
  height: 8px;
  flex: none;
  border-radius: 50%;
}
.legend .dot.weak {
  background: var(--app-danger);
}
.legend .dot.normal {
  background: var(--app-primary);
}
/* C 阅读承载面：近实底 + 发丝边 + 轻阴影，外层大容器 24px */
.el-card.graph-card {
  position: relative;
  overflow: hidden;
  border: 1px solid var(--app-hairline);
  border-radius: var(--app-radius-2xl);
  background: color-mix(in srgb, var(--app-surface) 97%, transparent);
  box-shadow: var(--app-shadow-sm);
}
.graph-controls {
  position: absolute;
  top: 14px;
  right: 14px;
  z-index: 2;
  display: flex;
  gap: 6px;
}
.graph-controls button,
.chapter-back {
  min-width: 36px;
  height: 36px;
  padding: 0 10px;
  border: 1px solid var(--app-hairline);
  border-radius: var(--app-radius-md);
  background: color-mix(in srgb, var(--app-surface) 88%, transparent);
  color: var(--app-text-secondary);
  font-size: var(--app-fs-sm);
  font-variant-numeric: tabular-nums;
  cursor: pointer;
  transition: transform var(--app-dur-fast) var(--app-ease-spring),
    background-color var(--app-dur-fast) var(--app-ease-standard),
    border-color var(--app-dur-fast) var(--app-ease-standard),
    color var(--app-dur-fast) var(--app-ease-standard),
    box-shadow var(--app-dur-fast) var(--app-ease-standard);
}
.graph-controls button:hover,
.chapter-back:hover {
  color: var(--app-primary);
  border-color: color-mix(in srgb, var(--app-primary) 40%, var(--app-border));
  background: var(--app-surface);
  box-shadow: var(--app-shadow-sm);
}
.graph-controls button:active,
.chapter-back:active {
  transform: scale(0.97);
}
.graph-controls button:focus-visible,
.chapter-back:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: 2px;
}
.chapter-back {
  position: absolute;
  top: 14px;
  left: 14px;
  z-index: 2;
}
.graph-svg {
  display: block;
  width: 100%;
  aspect-ratio: 1200 / 620;
  height: auto;
  background:
    radial-gradient(circle at 1px 1px, var(--app-hairline) 1px, transparent 1px) 0 0 / 20px 20px,
    var(--app-surface-muted);
  border-radius: var(--app-radius-inner);
  box-shadow: inset 0 0 0 1px var(--app-hairline);
  /* 竖向手势留给页面滚动，横向拖拽用于平移图谱 */
  touch-action: pan-y;
  cursor: grab;
}
.graph-svg.dragging {
  cursor: grabbing;
}
.graph-viewport {
  transition: transform 0.15s var(--app-ease-standard);
}
.chapter-card {
  fill: color-mix(in srgb, var(--app-surface) 92%, transparent);
  stroke: var(--app-hairline);
  stroke-width: 1;
  pointer-events: none;
}
.chapter-node {
  cursor: pointer;
  outline: none;
}
.chapter-hit {
  fill: transparent;
  stroke: transparent;
  stroke-width: 2;
}
.chapter-node:hover .chapter-hit,
.chapter-node:focus .chapter-hit {
  stroke: var(--app-primary);
}
.chapter-label {
  fill: var(--app-text);
  font-size: 16px;
  font-weight: 700;
  pointer-events: none;
}
.chapter-meta {
  fill: var(--app-text-secondary);
  font-size: 12px;
  pointer-events: none;
}
.graph-edge {
  stroke: var(--app-border-strong);
  transition: opacity 0.15s ease, stroke 0.15s ease;
}
.graph-edge.active {
  stroke: var(--app-warning);
  stroke-width: 2.2;
}
.graph-edge.dim {
  opacity: 0.18;
}
.graph-node {
  cursor: pointer;
  outline: none;
  transition: opacity 0.15s ease;
}
.graph-node.dim {
  opacity: 0.22;
}
.graph-node.active .node-circle {
  stroke: var(--app-warning);
  stroke-width: 4;
}
.graph-node.adjacent .node-circle {
  stroke: var(--app-primary);
  stroke-width: 2.5;
}
.graph-node:focus .node-circle {
  stroke: var(--app-warning);
  stroke-width: 3;
}
.node-hit {
  fill: transparent;
  pointer-events: all;
}
.node-circle {
  fill: var(--app-primary);
  stroke: var(--app-surface);
  stroke-width: 2;
  transition: fill 0.2s ease;
}
.node-circle.weak {
  fill: var(--app-danger);
}
.graph-node:hover .node-circle {
  fill: var(--app-primary-strong);
  stroke: var(--app-primary-strong);
  stroke-width: 3;
}
.graph-node:hover .node-circle.weak {
  fill: color-mix(in srgb, var(--app-danger) 82%, black);
}
.graph-node.active:hover .node-circle {
  stroke: var(--app-warning);
  stroke-width: 4;
}
.graph-node:hover .node-label,
.graph-node.active .node-label {
  fill: var(--app-text);
  font-weight: 700;
}
.node-code {
  fill: var(--app-surface);
  font-size: var(--app-fs-xs);
  font-weight: 700;
  pointer-events: none;
  user-select: none;
}
.node-label {
  fill: var(--app-text-secondary);
  font-size: 14px;
  font-weight: 500;
  pointer-events: none;
}
.graph-note {
  margin-top: 10px;
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
  line-height: 1.5;
}
.mobile-list-jump {
  display: none;
}
.el-card.list-card {
  margin-top: 16px;
  border: 1px solid var(--app-hairline);
  border-radius: var(--app-radius-2xl);
  background: color-mix(in srgb, var(--app-surface) 97%, transparent);
  box-shadow: var(--app-shadow-sm);
}
.node-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.node-tag {
  cursor: pointer;
  transition: background-color var(--app-dur-fast) var(--app-ease-standard),
    border-color var(--app-dur-fast) var(--app-ease-standard),
    box-shadow var(--app-dur-fast) var(--app-ease-standard);
}
.node-tag:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: 2px;
}
.prereq {
  margin: 16px 0;
  padding: 14px 16px;
  background: color-mix(in srgb, var(--app-primary) 5%, var(--app-surface));
  border: 1px solid var(--app-hairline);
  border-radius: 14px;
  color: var(--app-text);
  font-size: var(--app-fs-sm);
  overflow-wrap: anywhere;
}
.prereq h4, .prereq p { margin: 0 0 6px; }
.prereq p { color: var(--app-text-secondary); line-height: 1.6; }
.prereq ol { margin: 0; padding-left: 1.5em; line-height: 2; }
.prereq button {
  padding: 4px 0;
  border: none;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  text-decoration: underline;
  text-underline-offset: 4px;
  cursor: pointer;
  overflow-wrap: anywhere;
}
.prereq button:focus-visible { outline: 2px solid var(--app-primary); outline-offset: 2px; }
.kp-title {
  margin: 0 0 10px;
  font-size: var(--app-fs-lg);
}
.kp-meta {
  display: flex;
  gap: 8px;
  margin-bottom: 14px;
}
.kp-text {
  line-height: 1.75;
  color: var(--app-text);
  white-space: pre-wrap;
}
.kp-text.muted {
  color: var(--app-text-secondary);
}
.kp-practice {
  margin-top: 16px;
}
:deep(.el-drawer) {
  max-width: 92vw;
}
/* 桌面：图例/工具条为 1 层 A 玻璃观感（高不透明实底 + 镜面边）；
   父层 .content 已模糊，这里不再叠加 backdrop-filter */
@media (min-width: 769px) {
  .graph-tools {
    padding: 6px 10px;
    border: 1px solid var(--app-hairline);
    border-radius: var(--app-radius-pill);
    background: color-mix(in srgb, var(--app-surface) 86%, transparent);
    box-shadow: var(--app-shadow-sm), inset 0 1px 0 var(--app-glass-edge-hi);
  }
}
@media (hover: hover) and (pointer: fine) {
  .graph-controls button:hover,
  .chapter-back:hover {
    transform: translateY(-1px);
  }
}
@media (max-width: 768px) {
  .page-head {
    flex-direction: column;
  }
  .graph-tools {
    width: 100%;
  }
  .chapter-select, .graph-search {
    width: 100%;
  }
  /* iOS 聚焦自动放大：输入字号 ≥16px，筛选控件保持 44 高 */
  .graph-tools :deep(.el-select__wrapper) {
    min-height: 44px;
    font-size: 16px;
  }
  .graph-tools :deep(.el-select__input) {
    font-size: 16px;
  }
  .graph-svg {
    min-height: 0;
  }
  .graph-controls button,
  .chapter-back {
    min-width: 44px;
    height: 44px;
  }
  .graph-controls {
    top: 12px;
    right: 12px;
  }
  .chapter-back {
    top: 12px;
    left: 12px;
  }
  .node-label {
    display: none;
  }
  .mobile-list-jump {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
    margin-top: 6px;
    color: var(--app-primary);
    font-size: var(--app-fs-sm);
    text-decoration: none;
  }
  /* 图谱节点随 SVG 缩放，无法稳定达到 44px；用下方清单提供等价大目标 */
  .node-tag {
    min-height: 44px;
    display: inline-flex;
    align-items: center;
    padding: 0 12px;
    font-size: var(--app-fs-sm);
  }
  .kp-practice {
    width: 100%;
  }
}
</style>
