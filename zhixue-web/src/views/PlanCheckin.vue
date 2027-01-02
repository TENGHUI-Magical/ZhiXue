<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>周计划与打卡</h2>
        <p class="sub">选题作答后打卡，进度按周保存。</p>
      </div>
      <div class="week-actions">
        <el-button text @click="shiftWeek(-1)">上一周</el-button>
        <el-button
          text
          :aria-current="isCurrentWeek ? 'true' : undefined"
          @click="goCurrentWeek"
        >
          本周
        </el-button>
        <span class="week-title">{{ weekStart }} 至 {{ weekEnd }}</span>
        <el-button text @click="shiftWeek(1)">下一周</el-button>
      </div>
    </div>

    <el-alert
      v-if="actionError"
      :title="actionError"
      type="error"
      show-icon
      closable
      class="action-alert"
      @close="actionError = ''"
    />

    <el-card v-if="plans.length" class="week-brief" shadow="never">
      <div class="brief-main">
        <div>
          <div class="brief-eyebrow">{{ isCurrentWeek ? "本周进度" : "该周进度" }}</div>
          <h3 class="brief-title">
            {{ week.done }} / {{ week.total }} 已完成<span v-if="overdueCount"> · {{ overdueCount }} 题逾期</span>
          </h3>
          <p class="brief-sub">{{ briefSub }}</p>
        </div>
        <div class="brief-progress">
          <strong>{{ week.percent }}%</strong>
          <el-progress :percentage="week.percent" :stroke-width="8" :show-text="false" aria-label="本周完成进度" />
        </div>
      </div>
    </el-card>

    <el-card class="section-card">
      <template #header>
        <div class="card-head">
          <span>{{ isCurrentWeek ? "本周打卡清单" : "该周打卡清单" }}</span>
          <el-button v-if="isCurrentWeek && todayPlan && !loading && !error" link @click="focusToday">
            定位今天
          </el-button>
        </div>
      </template>
      <PageState
        :loading="loading"
        :error="error"
        :empty="!loading && !error && plans.length === 0"
        :empty-text="emptyText"
        @retry="loadPlans"
      >
        <template #empty-action>
          <el-button type="primary" :loading="generating" @click="generate">
            {{ isCurrentWeek ? "生成本周计划" : "生成该周计划" }}
          </el-button>
        </template>

        <div ref="schedule" class="day-grid">
          <section v-for="plan in plans" :key="plan.planId" class="day-card"
            tabindex="-1" :aria-current="isCurrentWeek && plan === todayPlan ? 'date' : undefined">
            <div class="day-head">
              <strong>{{ planDateLabel(plan.planDate) }}</strong>
              <span class="day-progress">{{ plan.doneCount || 0 }} / {{ plan.planCount || 0 }} 题</span>
              <el-tag :type="statusType(plan.status)" size="small">
                {{ statusLabel(plan.status) }}
              </el-tag>
            </div>
            <div class="plan-items">
              <div v-for="item in plan.items || []" :key="item.itemId" class="plan-item">
                <div class="item-main">
                  <span class="item-title">{{ item.sortNo || "-" }}. {{ item.qId }}</span>
                  <span class="item-kp">{{ item.kpId }}</span>
                </div>
                <span v-if="item.isDone" class="item-done">已完成</span>
                <el-button
                  v-else
                  size="small"
                  title="先作答再打卡"
                  @click="startCheckin(plan, item)"
                >
                  去打卡
                </el-button>
              </div>
              <BrandEmpty
                v-if="!(plan.items || []).length"
                description="当天暂无题目"
              />
            </div>
          </section>
        </div>
      </PageState>
    </el-card>

    <el-card class="section-card">
      <template #header>
        <div class="card-head">
          <span>分层练习推荐</span>
          <span class="head-hint">依据最近一次已确认错题</span>
        </div>
      </template>
      <PageState
        :loading="recLoading"
        :error="recError"
        :empty="!recLoading && !recError && recommendations.length === 0"
        empty-text="确认错题后，在这里查看推荐练习。"
        @retry="loadRecommendations"
      >
        <template #empty-action>
          <el-button type="primary" @click="router.push('/diagnosis')">开始诊断</el-button>
        </template>

        <RecommendationList :items="recommendations" @practice="openPractice" />
      </PageState>
    </el-card>

    <QuestionPracticeDrawer v-model="practiceVisible" v-bind="practice" />

    <QuestionPracticeDrawer
      v-model="planDrawerVisible"
      :q-id="planQId"
      :kp-id="planKpId"
      mode="plan"
      :plan-id="planId"
      @completed="onPlanCheckinCompleted"
      @next="onPlanNext"
    />
  </div>
</template>

<script setup lang="ts">
import { useLatestQuery } from "../composables/useLatestQuery";
import { usePracticeDrawer } from "../composables/usePracticeDrawer";
import { remaining, weekProgress } from "../utils/studySummary";
import { addDays, formatDate, mondayOf, pad } from "../utils/format";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import PageState from "../components/PageState.vue";
import BrandEmpty from "../components/BrandEmpty.vue";
import RecommendationList from "../components/RecommendationList.vue";
import QuestionPracticeDrawer from "../components/QuestionPracticeDrawer.vue";
import { listErrorRecords } from "../api/errorBook";
import {
  DEFAULT_COURSE_ID,
  getRecommendations,
  type Recommendation
} from "../api/diagnosis";
import { generatePlans, listPlans, type PlanItem, type StudyPlan } from "../api/plan";
import { useStudyDataRefresh } from "../composables/useStudyData";

const router = useRouter();
const weekStartDate = ref(mondayOf(new Date()));
const plans = ref<StudyPlan[]>([]);
const { loading, error, run: readWeek, invalidate } = useLatestQuery("计划加载失败");
const generating = ref(false);
const actionError = ref("");
const recommendations = ref<Recommendation[]>([]);
const { loading: recLoading, error: recError, run: readRecs } = useLatestQuery("推荐加载失败");
const { practice, practiceVisible, openPractice } = usePracticeDrawer();

const planDrawerVisible = ref(false);
const planQId = ref("");
const planKpId = ref("");
const planId = ref<number | null>(null);

const weekStart = computed(() => formatDate(weekStartDate.value));
const weekEnd = computed(() => formatDate(addDays(weekStartDate.value, 6)));
const isCurrentWeek = computed(
  () => formatDate(weekStartDate.value) === formatDate(mondayOf(new Date()))
);
const week = computed(() => weekProgress(plans.value));
const overdueCount = computed(() =>
  plans.value.reduce((sum, plan) => sum + (plan.status === "OVERDUE" ? remaining(plan) : 0), 0)
);
const todayPlan = computed(() => {
  const today = formatDate(new Date());
  return plans.value.find((item) => item.planDate === today) ?? null;
});
const todayRemaining = computed(() => remaining(todayPlan.value));
const schedule = ref<HTMLElement>();

// 只移动焦点，选题和提交仍需学生主动操作。
function focusToday() {
  const row = schedule.value?.querySelector<HTMLElement>('[aria-current="date"]');
  row?.focus({ preventScroll: true });
  row?.scrollIntoView({ block: "center" });
}
const briefSub = computed(() => {
  if (!isCurrentWeek.value) {
    if (!week.value.total) return "该周尚未生成计划。";
    return `该周共 ${Math.max(0, week.value.total - week.value.done)} 题未完成；可查看该周打卡记录。`;
  }
  if (!week.value.total) return "本周尚未生成计划，生成后按天完成打卡。";
  if (!todayPlan.value) return "今天暂无计划；可检查本周安排。";
  if (todayRemaining.value > 0) return `今天还有 ${todayRemaining.value} 题待完成。`;
  return "今天的计划已完成，可以按节奏预习或补弱。";
});
const emptyText = computed(() => (isCurrentWeek.value ? "本周尚未生成练习计划。" : "该周尚未生成练习计划。"));

function planDateLabel(value?: string) {
  if (!value) return "日期待定";
  const raw = String(value).slice(0, 10);
  const date = new Date(`${raw}T00:00:00`);
  if (Number.isNaN(date.getTime())) return "日期待定";
  const names = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${names[date.getDay()]}`;
}

const statusLabel = (status?: string) => {
  if (status === "DONE") return "已完成";
  if (status === "OVERDUE") return "已逾期";
  return "进行中";
};

const statusType = (status?: string) => {
  if (status === "DONE") return "success";
  if (status === "OVERDUE") return "danger";
  return "info";
};

/** 打卡广播与关闭抽屉可能同时触发，同一周只共享尚未结束的那次读取。 */
let pendingWeek: { start: string; promise: Promise<void> } | null = null;

const loadPlans = () => {
  if (plansRefreshTimer !== null) {
    window.clearTimeout(plansRefreshTimer);
    plansRefreshTimer = null;
  }
  const start = weekStart.value;
  if (pendingWeek?.start === start) return pendingWeek.promise;
  const promise = readWeek(() => listPlans(start, weekEnd.value), data => {
    plans.value = data;
  }).finally(() => {
    if (pendingWeek?.promise === promise) pendingWeek = null;
  });
  pendingWeek = { start, promise };
  return promise;
};

const generate = async () => {
  if (generating.value) return;
  const start = weekStart.value;
  generating.value = true;
  actionError.value = "";
  try {
    const data = await generatePlans({ courseId: DEFAULT_COURSE_ID, weekStart: start, dailyQuestionCount: 3 });
    if (start === weekStart.value) {
      invalidate();
      pendingWeek = null;
      plans.value = data;
    }
    ElMessage.success(start === weekStart.value && isCurrentWeek.value ? "已生成本周计划" : `已生成 ${start} 所在周的计划`);
  } catch (e) {
    const message = (e as Error).message || "计划生成失败";
    if (start === weekStart.value) actionError.value = message;
    else ElMessage.error(`${start} 所在周：${message}`);
  } finally {
    generating.value = false;
  }
};

/** 打卡前必先作答：打开练习抽屉（plan 模式），由抽屉提交真实作答并打卡 */
const startCheckin = (plan: StudyPlan, item: PlanItem) => {
  if (!plan.planId || !item.qId) return;
  if (!item.kpId) {
    ElMessage.warning("这道计划题缺少知识点归属，暂不能打卡");
    return;
  }
  planId.value = plan.planId;
  planQId.value = item.qId;
  planKpId.value = item.kpId;
  actionError.value = "";
  planDrawerVisible.value = true;
};

const onPlanNext = async () => {
  // 提交回执在关抽屉时才刷新父页；切下一题前必须主动取最新完成状态。
  await loadPlans();
  const currentPlan = plans.value.find((plan) => plan.planId === planId.value);
  const items = currentPlan?.items ?? [];
  const currentIndex = items.findIndex((item) => item.qId === planQId.value);
  const next = items.slice(Math.max(0, currentIndex + 1)).find((item) => !item.isDone)
    ?? items.find((item) => !item.isDone && item.qId !== planQId.value);
  if (!next?.qId || !next.kpId) {
    planDrawerVisible.value = false;
    return;
  }
  planQId.value = next.qId;
  planKpId.value = next.kpId;
};

/**
 * 关抽屉后延迟一次计划重拉：
 * 1) 打卡/记录进度的写操作先广播，聚合结果落库有毫秒级延迟，立刻重拉可能读到旧周进度；
 * 2) 提交广播与关抽屉回执可能同 tick 触发，用尾沿计时器合并成一次 GET。
 */
let plansRefreshTimer: number | null = null;
const schedulePlansRefresh = () => {
  if (plansRefreshTimer !== null) window.clearTimeout(plansRefreshTimer);
  plansRefreshTimer = window.setTimeout(() => {
    plansRefreshTimer = null;
    void loadPlans();
  }, 400);
};

const onPlanCheckinCompleted = () => {
  planDrawerVisible.value = false;
  schedulePlansRefresh();
};

const loadRecommendations = () => readRecs(async current => {
  const latest = await listErrorRecords({ page: 1, size: 1, status: "CONFIRMED" });
  const logId = latest.records?.[0]?.logId;
  if (!logId || !current()) return [];
  return getRecommendations({ logId, courseId: DEFAULT_COURSE_ID });
}, data => {
  recommendations.value = data;
});

function selectWeek(date: Date) {
  if (formatDate(date) !== weekStart.value) {
    plans.value = [];
    actionError.value = "";
  }
  weekStartDate.value = date;
  return loadPlans();
}

const shiftWeek = (offset: number) => selectWeek(addDays(weekStartDate.value, offset * 7));
const goCurrentWeek = () => selectWeek(mondayOf(new Date()));

onMounted(() => {
  loadPlans();
  loadRecommendations();
});

/** 计划内打卡会在抽屉里写 practice，周进度与推荐需要跟着变 */
useStudyDataRefresh(() => {
  schedulePlansRefresh();
  loadRecommendations();
});

onBeforeUnmount(() => {
  if (plansRefreshTimer !== null) window.clearTimeout(plansRefreshTimer);
});
</script>

<style scoped>
.page-head, .week-actions, .card-head, .day-head, .plan-item {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.week-actions { font-size: var(--app-fs-sm); gap: 4px; }
.week-actions :deep(.el-button), .week-actions :deep(.el-button + .el-button) { margin: 0; }
.week-actions :deep([aria-current]) { color: var(--app-primary); font-weight: 600; }
.week-title { font-variant-numeric: tabular-nums; }
.week-brief, .section-card, .action-alert { margin-bottom: 16px; }
.brief-progress { min-width: 180px; }
.brief-progress strong { display: block; margin-bottom: 8px; font-variant-numeric: tabular-nums; }
.card-head { justify-content: space-between; }
.head-hint, .day-progress, .item-kp, .item-done {
  font-size: var(--app-fs-xs);
  font-weight: 400;
  color: var(--app-text-muted);
}
.day-card {
  display: grid;
  grid-template-columns: 154px minmax(0, 1fr);
  gap: 14px;
  align-items: center;
  padding: 12px 0;
}
.day-card + .day-card { border-top: 1px solid var(--app-divider); }
.day-head strong { flex-basis: 100%; font-size: var(--app-fs-md); }
.day-card:focus { outline: 2px solid var(--app-primary); outline-offset: 2px; }
.day-card[aria-current] strong { color: var(--app-primary); }
.day-card[aria-current] strong::after { content: " · 今天"; font-size: var(--app-fs-xs); }
.plan-items { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); }
.plan-item { padding: 0 14px; justify-content: space-between; border-left: 1px solid var(--app-divider); }
.item-main { display: grid; gap: 4px; min-width: 0; overflow-wrap: anywhere; font-size: var(--app-fs-sm); }
.item-done { color: var(--app-success); }
@media (max-width: 1140px) {
  .day-card { grid-template-columns: 1fr; }
  .day-head strong { flex-basis: auto; }
  .plan-item:first-child { padding-left: 0; border-left: 0; }
}
@media (max-width: 767px) {
  .plan-items { grid-template-columns: 1fr; gap: 6px; }
  .plan-item { min-height: 34px; padding: 0; border: 0; }
  .item-main { display: flex; gap: 12px; align-items: baseline; }
  .week-title { order: -1; flex: 0 0 100%; }
  .week-actions { width: 100%; justify-content: space-between; }
}
</style>
