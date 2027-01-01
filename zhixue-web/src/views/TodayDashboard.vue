<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>今日工作台</h2>
        <p class="sub">{{ todayLabel }}</p>
      </div>
      <el-button :loading="loading" @click="loadAll()">刷新</el-button>
    </div>

    <el-alert
      v-if="hasPartialError && !loading"
      class="partial-alert"
      type="warning"
      :closable="false"
      show-icon
      :title="partialErrorText"
    />

    <el-skeleton v-if="loading" :rows="6" animated />

    <template v-else>
      <div v-if="fatalError" class="fatal-state">
        <el-alert
          type="error"
          :closable="false"
          show-icon
          :title="`今日建议加载失败：${planError}；${portraitError}`"
        />
        <el-button type="primary" @click="loadAll()">重试</el-button>
      </div>

      <!-- 首次使用：三步启动 -->
      <el-card v-else-if="isFirstUse" class="hero-card" shadow="never">
        <h3 class="hero-title">从第一道错题开始</h3>
        <div class="start-grid">
          <div class="start-step">
            <span class="step-no">1</span>
            <div>
              <strong>上传第一道错题</strong>
              <p>上传图片或粘贴题干，确认错因后查看讲解。</p>
            </div>
            <el-button type="primary" @click="router.push('/diagnosis')">去上传</el-button>
          </div>
          <div class="start-step">
            <span class="step-no">2</span>
            <div>
              <strong>生成本周计划</strong>
              <p>按学习记录安排每天的练习，做完即可打卡。</p>
            </div>
            <el-button @click="router.push('/plan')">去生成</el-button>
          </div>
          <div class="start-step">
            <span class="step-no">3</span>
            <div>
              <strong>完成第一次练习</strong>
              <p>做完后可在学情画像查看掌握情况。</p>
            </div>
            <el-button @click="router.push('/plan')">去练习</el-button>
          </div>
        </div>
      </el-card>

      <template v-else>
        <!-- 操作优先级由 todayAdvice 统一决定。 -->
        <el-card class="hero-card" shadow="never">
          <div class="hero-main">
            <div class="hero-copy">
              <h3 class="hero-title">{{ primary.title }}</h3>
              <div v-if="evidence.length" class="hero-evidence">
                <span v-for="item in evidence" :key="item" class="evidence-chip">{{ item }}</span>
              </div>
              <div class="hero-actions">
                <el-button v-if="primary.label" type="primary" @click="handlePrimary">
                  {{ primary.label }}
                </el-button>
                <el-button @click="router.push('/diagnosis')">诊断错题</el-button>
              </div>
            </div>
            <div class="week-progress">
              <template v-if="planError">
                <span role="status">计划加载失败</span>
                <el-button link @click="loadAll()">重试加载计划</el-button>
              </template>
              <template v-else-if="week.total">
                <div>本周完成 <strong>{{ week.done }} / {{ week.total }} 题</strong></div>
                <el-progress :percentage="week.percent" :stroke-width="6" aria-label="本周完成进度" />
              </template>
              <el-button v-else link @click="router.push('/plan')">去生成本周计划</el-button>
            </div>
          </div>
          <div class="metric-grid">
            <div class="metric-card">
              <div class="metric-label">今日待完成</div>
              <div class="metric-value">{{ planError ? "—" : todayRemaining }} <small v-if="!planError">题</small></div>
              <p class="metric-hint">
                <template v-if="planError">数据暂不可用</template>
                <template v-else>{{ todayPlan ? (todayRemaining > 0 ? "完成后可打卡" : "今天的题已完成") : "今天暂无计划" }}</template>
              </p>
              <button v-if="planError" type="button" class="metric-link" @click="loadAll()">重试加载</button>
              <button v-else type="button" class="metric-link" @click="router.push('/plan')">去看计划</button>
            </div>
            <div class="metric-card">
              <div class="metric-label">累计练习</div>
              <div class="metric-value">{{ sampleCount }} <small>次</small></div>
              <p class="metric-hint">{{ snapshotDate ? "截至 " + snapshotDate : "暂无画像" }}</p>
              <button type="button" class="metric-link" @click="router.push('/portrait')">查看画像</button>
            </div>
            <div class="metric-card">
              <div class="metric-label">建议复习</div>
              <div class="metric-value small">{{ weakest ? weakest.name || weakest.kpId : "暂无" }}</div>
              <p class="metric-hint">
                {{ weakest ? `掌握度 ${pct(weakest.mastery)} · 样本 ${weakest.sampleCount ?? 0}` : "样本不足时不排名" }}
              </p>
              <button type="button" class="metric-link" @click="router.push('/knowledge-graph')">看知识图谱</button>
            </div>
          </div>
        </el-card>

        <!-- 到期复习：三来源中排最前，复习项不被新题挤掉（docs/05 §3.8） -->
        <el-card class="section-card due-card" shadow="never">
          <div class="section-head">
            <span>到期复习</span>
            <span v-if="dueReviews.length" class="due-caption">先复习，再练新题</span>
          </div>
          <div v-if="dueReviews.length" class="due-list">
            <div v-for="due in dueReviews" :key="due.kpId" class="due-row">
              <div class="due-main">
                <div class="due-kp">
                  {{ due.kpName || due.kpId }} <span class="due-id">{{ due.kpId }}</span>
                </div>
                <p class="due-reason">
                  {{ due.reason }} · 掌握度 {{ pct(due.mastery) }} · 样本 {{ due.sampleCount ?? 0 }}
                </p>
              </div>
              <el-button size="small" @click="openDuePractice(due)">重做这题</el-button>
            </div>
          </div>
          <p v-else-if="dueError" class="due-empty" role="status">到期复习暂不可用</p>
          <BrandEmpty
            v-else
            description="今天没有到期的复习项。"
          >
            <el-button @click="router.push('/plan')">查看本周计划</el-button>
          </BrandEmpty>
        </el-card>

        <!-- 推荐练习 -->
        <el-card v-if="recommendations.length" class="section-card" header="推荐练习" shadow="never">
          <RecommendationList :items="recommendations" @practice="openPractice" />
        </el-card>

        <el-card v-if="latestError" class="section-card" shadow="never">
          <div class="section-head">
            <span>最近确认的错题</span>
            <button type="button" class="metric-link" @click="router.push('/error-book')">去错题本</button>
          </div>
          <div class="error-row">
            <el-tag size="small" type="warning">{{ errorTypeLabel(latestError.errorType) }}</el-tag>
            <span class="error-kp">{{ latestError.kpId }} {{ latestError.kpName || "" }}</span>
            <span class="error-text">{{ latestError.correctedText || latestError.ocrText || "（未校正）" }}</span>
            <span class="error-time">{{ (latestError.createdAt || "").slice(0, 10) }}</span>
          </div>
        </el-card>
      </template>
    </template>

    <QuestionPracticeDrawer v-model="practiceVisible" v-bind="practice" />
  </div>
</template>

<script setup lang="ts">
import { usePracticeDrawer } from "../composables/usePracticeDrawer";
import type { Ref } from "vue";
import { todayAdvice } from "../utils/todayAdvice";
import { remaining, weekProgress } from "../utils/studySummary";
import { addDays, formatDate, mondayOf, pct } from "../utils/format";
import { ERROR_LABELS } from "../utils/errorLabels";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import RecommendationList from "../components/RecommendationList.vue";
import QuestionPracticeDrawer from "../components/QuestionPracticeDrawer.vue";
import BrandEmpty from "../components/BrandEmpty.vue";
import { DEFAULT_COURSE_ID, getRecommendations, type Recommendation } from "../api/diagnosis";
import { listErrorRecords, type ErrorRecordItem } from "../api/errorBook";
import { getPortrait, type Portrait } from "../api/portrait";
import { getDueReviews, listPlans, type DueReviewItem, type StudyPlan } from "../api/plan";
import { useStudyDataRefresh } from "../composables/useStudyData";

const router = useRouter();

const loading = ref(true);
const planError = ref("");
const portraitError = ref("");
const latestErrorMsg = ref("");
const recError = ref("");
const dueError = ref("");
const allPlans = ref<StudyPlan[]>([]);
const portrait = ref<Portrait | null>(null);
const latestError = ref<ErrorRecordItem | null>(null);
const recommendations = ref<Recommendation[]>([]);
const dueReviews = ref<DueReviewItem[]>([]);

const { practice, practiceVisible, openPractice } = usePracticeDrawer();

const today = formatDate(new Date());
const weekStart = formatDate(mondayOf(new Date()));
const weekEnd = formatDate(addDays(mondayOf(new Date()), 6));
// 逾期可能来自更早的周，向后多取 4 周；本周指标只统计本周区间
const overdueStart = formatDate(addDays(mondayOf(new Date()), -28));
const todayLabel = (() => {
  const names = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  const now = new Date();
  return `${now.getMonth() + 1} 月 ${now.getDate()} 日 ${names[now.getDay()]}`;
})();

const weekPlans = computed(() =>
  allPlans.value.filter(
    (plan) => !!plan.planDate && plan.planDate >= weekStart && plan.planDate <= weekEnd
  )
);
// 首页额外回看之前的周，状态尚未更新的过期计划也要计算。
const overdueCount = computed(() =>
  allPlans.value.reduce((sum, plan) => {
    const overdue = plan.status === "OVERDUE" || (plan.planDate && plan.planDate < today);
    return sum + (overdue ? remaining(plan) : 0);
  }, 0)
);
const todayPlan = computed(() => weekPlans.value.find((plan) => plan.planDate === today));
const todayRemaining = computed(() => remaining(todayPlan.value));
const week = computed(() => weekProgress(weekPlans.value));
const sampleCount = computed(() => portrait.value?.totalPractice ?? 0);
const snapshotDate = computed(() => portrait.value?.statDate ?? "");
const weakest = computed(() => {
  const list = (portrait.value?.weakestKps ?? []).filter(
    (item) => (item.sampleCount ?? 0) >= 3
  );
  return [...list].sort((a, b) => (a.mastery ?? 1) - (b.mastery ?? 1))[0] ?? null;
});

const primary = computed(() => todayAdvice(
  dueReviews.value, overdueCount.value, weakest.value,
  todayRemaining.value, !!latestError.value, recommendations.value
));

const evidence = computed(() => {
  const items: string[] = [];
  if (dueReviews.value.length) {
    items.push("待复习 " + dueReviews.value.slice(0, 2).map(item => item.kpName || item.kpId).join("、"));
  }
  if (dueReviews.value.length && overdueCount.value > 0) items.push("逾期计划 " + overdueCount.value + " 题");
  if (!items.length && recommendations.value.length) items.push("已准备 " + recommendations.value.length + " 道针对性练习");
  return items;
});

const isFirstUse = computed(
  () =>
    !planError.value &&
    !portraitError.value &&
    !latestErrorMsg.value &&
    allPlans.value.length === 0 &&
    !portrait.value &&
    !latestError.value
);
const hasPartialError = computed(
  () => !!planError.value || !!portraitError.value || !!latestErrorMsg.value || !!recError.value
    || !!dueError.value
);
// 计划与画像都拿不到时，不能把失败写成“今天没有紧急任务”
const fatalError = computed(() => !!planError.value && !!portraitError.value);
const partialErrorText = computed(() =>
  ["部分数据暂不可用", planError.value, portraitError.value, latestErrorMsg.value, recError.value, dueError.value]
    .filter(Boolean)
    .join("；")
);

const errorTypeLabel = (value?: string | null) => {
  return value ? ERROR_LABELS[value] ?? value : "未标注";
};

let loadSeq = 0;

/** 卡片独立降级，只有当前刷新批次可以写入。加载顺序留给 loadAll 编排。 */
function cardLoader<T>(target: Ref<T>, empty: T, error: Ref<string>, fallback: string, request: () => Promise<T>) {
  return async (seq: number) => {
    try {
      const result = await request();
      if (seq !== loadSeq) return;
      target.value = result;
      error.value = "";
    } catch (e) {
      if (seq !== loadSeq) return;
      error.value = (e as Error)?.message || fallback;
      target.value = empty;
    }
  };
}

const loadPlans = cardLoader(allPlans, [], planError, "计划加载失败", () => listPlans(overdueStart, weekEnd));
const loadPortrait = cardLoader(portrait, null, portraitError, "画像加载失败", () => getPortrait());
const loadLatestError = cardLoader(latestError, null, latestErrorMsg, "最近错题加载失败", async () => {
  const page = await listErrorRecords({ page: 1, size: 1, status: "CONFIRMED" });
  return page.records?.[0] ?? null;
});
const loadRecommendations = cardLoader(recommendations, [], recError, "推荐加载失败", async () => {
  const params = latestError.value?.logId && (!weakest.value?.kpId || latestError.value.kpId === weakest.value.kpId)
    ? { logId: latestError.value.logId, courseId: DEFAULT_COURSE_ID }
    : weakest.value?.kpId
      ? { kpId: weakest.value.kpId, courseId: DEFAULT_COURSE_ID }
      : null;
  if (!params) return [];
  const data = await getRecommendations(params);
  return weakest.value ? [...data].sort((a, b) =>
    Number(b.layer === "CONSOLIDATE") - Number(a.layer === "CONSOLIDATE")) : data;
});
const loadDueReviews = cardLoader(dueReviews, [], dueError, "到期复习加载失败", async () => {
  return (await getDueReviews(DEFAULT_COURSE_ID)) ?? [];
});

// 练习或打卡后静默刷新，保留刚显示的结果。
const loadAll = async (silent = false) => {
  const seq = ++loadSeq;
  recommendations.value = [];
  if (!silent) loading.value = true;
  // 只在同轮画像、最近错题均返回后选一个推荐入口。慢计划和复习不阻塞推荐。
  const sources = Promise.all([loadPortrait(seq), loadLatestError(seq)]);
  await Promise.all([loadPlans(seq), loadDueReviews(seq),
    sources.then(() => seq === loadSeq ? loadRecommendations(seq) : undefined)]);
  if (seq === loadSeq) loading.value = false;
};

const handlePrimary = () => {
  const { due, rec, to } = primary.value;
  if (due) openDuePractice(due);
  else if (rec) openPractice(rec);
  else if (to) router.push(to);
};

// 到期复习走 SELF，练习记录本身就是复习回执。刷新统一由 useStudyDataRefresh 触发。
const openDuePractice = (due: DueReviewItem) => {
  if (due) openPractice({ qId: due.qId }, due.kpId || "");
};

onMounted(loadAll);
onBeforeUnmount(() => { ++loadSeq; });

/** 练习/打卡完成后今日建议要重算（待完成数、到期复习、推荐都会变） */
useStudyDataRefresh(() => void loadAll(true));
</script>

<style scoped>
.partial-alert { margin-bottom: 12px; }
.fatal-state, .start-grid { display: grid; gap: 12px; }
.fatal-state { justify-items: start; }
.hero-main, .hero-actions, .section-head, .due-row, .start-step, .error-row {
  display: flex;
  align-items: center;
  gap: 12px;
}
.hero-main, .section-head, .due-row { justify-content: space-between; }
.hero-title { margin: 0; font-size: 20px; line-height: 1.4; }
.hero-copy, .due-main { min-width: 0; overflow-wrap: anywhere; }
.hero-evidence, .hero-actions { display: flex; flex-wrap: wrap; gap: 8px 16px; }
.hero-evidence { margin-top: 8px; font-size: var(--app-fs-sm); color: var(--app-text-secondary); }
.hero-actions { margin-top: 16px; gap: 8px; }
.hero-actions :deep(.el-button) { margin: 0; }
.week-progress { width: 230px; flex: none; font-size: var(--app-fs-sm); }
.week-progress strong { float: right; }
.week-progress :deep(.el-progress) { margin-top: 10px; }
.week-progress :deep(.el-progress__text) { min-width: 36px; font-size: 13px !important; }
.start-grid { margin-top: 16px; }
.start-step { border-top: 1px solid var(--app-divider); padding-top: 12px; }
.start-step :deep(.el-button) { margin-left: auto; }
.step-no { color: var(--app-primary); font-weight: 600; }
.start-step p, .due-reason, .metric-hint {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--app-text-muted);
  line-height: 1.6;
}
.metric-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin-top: 18px;
  padding-top: 16px;
  border-top: 1px solid var(--app-divider);
}
.metric-card { padding: 0 18px; min-width: 0; }
.metric-card:first-child { padding-left: 0; }
.metric-card + .metric-card { border-left: 1px solid var(--app-divider); }
.metric-label, .metric-value { display: inline; font-size: var(--app-fs-sm); }
.metric-label { color: var(--app-text-muted); margin-right: 10px; }
.metric-value { font-size: var(--app-fs-lg); font-weight: 600; overflow-wrap: anywhere; }
.metric-value.small { font-size: var(--app-fs-md); }
.metric-value small { font-weight: 400; }
.metric-link {
  padding: 0;
  margin-top: 6px;
  border: 0;
  color: var(--app-primary);
  background: transparent;
  font-size: var(--app-fs-sm);
  cursor: pointer;
}
.metric-link:hover { text-decoration: underline; }
.section-card { margin-top: 16px; }
.section-head, .due-kp { font-weight: 600; font-size: var(--app-fs-md); }
.section-head .metric-link { margin: 0; }
.due-caption, .due-id, .error-time {
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
  font-weight: 400;
}
.due-row, .error-row { border-top: 1px solid var(--app-divider); margin-top: 12px; padding-top: 12px; }
.error-row { flex-wrap: wrap; font-size: var(--app-fs-sm); }
.error-text { flex: 1; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
@media (max-width: 767px) {
  .hero-main { flex-direction: column; align-items: stretch; gap: 16px; }
  .week-progress { width: 100%; }
  .metric-grid { grid-template-columns: 1fr; padding-top: 0; margin-top: 12px; }
  .metric-grid .metric-card {
    display: grid;
    grid-template-columns: auto 1fr auto;
    align-items: center;
    padding: 6px 0;
    border-left: 0;
  }
  .metric-card + .metric-card { border-top: 1px solid var(--app-divider); }
  .metric-hint { grid-column: 1 / 3; margin: 0; }
  .metric-card .metric-link { grid-column: 3; grid-row: 1 / 3; margin: 0; }
  .error-text { min-width: 100%; }
  .due-caption { display: none; }
  .start-step { align-items: flex-start; gap: 8px; }
}
</style>
