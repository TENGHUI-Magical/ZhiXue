<template>
  <div class="page">
    <div class="page-head">
      <div>
        <h2>我的错题本</h2>
        <p class="sub">先重做，再对照讲解和老师的评语。</p>
      </div>
      <el-button type="primary" @click="router.push('/diagnosis')">录入错题</el-button>
    </div>

    <el-card class="filter-card">
      <div class="filters">
        <el-select
          v-model="kpId"
          clearable
          filterable
          placeholder="全部知识点"
          class="filter"
          aria-label="按知识点筛选错题"
        >
          <el-option
            v-for="item in kpOptions"
            :key="item.kpId"
            :label="`${item.kpId} ${item.name}`"
            :value="item.kpId"
          />
        </el-select>
        <el-select v-model="status" clearable placeholder="全部状态" class="filter" aria-label="按状态筛选错题">
          <el-option label="草稿" value="DRAFT" />
          <el-option label="已确认" value="CONFIRMED" />
        </el-select>
        <el-button @click="search">查询</el-button>
        <el-button @click="resetFilters">重置</el-button>
      </div>
    </el-card>

    <PageState
      :loading="loading"
      :error="error"
      :empty="!loading && !error && records.length === 0"
      empty-text="暂无错题记录，完成一次诊断后自动归档。"
      @retry="load"
    >
      <template #empty-action>
        <el-button type="primary" @click="router.push('/diagnosis')">开始诊断</el-button>
      </template>

      <el-card class="table-card desktop-only">
        <el-table :data="records" row-key="logId" stripe>
          <el-table-column label="编号" width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <el-button class="error-record-link" link type="primary" @click="openDetail(row as ErrorRecordItem)">
                {{ row.logId }}
              </el-button>
            </template>
          </el-table-column>
          <el-table-column label="知识点" width="160" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.kpId || "—" }} {{ row.kpName || "" }}
            </template>
          </el-table-column>
          <el-table-column label="错因" width="110">
            <template #default="{ row }">
              <el-tag v-if="row.errorType" size="small" type="warning">
                {{ errorTypeLabel(row.errorType) }}
              </el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column label="题干（校正后）" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">
              <div>{{ row.correctedText || row.ocrText || "（未校正）" }}</div>
              <ReviewStatus :result="row.reviewResult" :comment="row.reviewComment" />
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="row.status === 'CONFIRMED' ? 'success' : 'info'" size="small">
                {{ statusLabel(row.status) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="createdAt" label="录入时间" width="150" show-overflow-tooltip />
          <el-table-column label="操作" width="155" fixed="right">
            <template #default="{ row }">
              <el-button
                v-if="row.qId && row.kpId"
                link
                type="primary"
                @click="openPractice(row as ErrorRecordItem)"
              >
                开始练习
              </el-button>
              <span v-else class="pending-link" title="该错题尚未关联题库题目，暂不能直接练习">
                待关联题目
              </span>
              <el-button v-if="row.qId && row.kpId && row.status === 'CONFIRMED'" link type="primary"
                @click="router.push({ path: '/diagnosis', query: { record: row.logId } })">生成讲解</el-button>
              <el-button
                v-if="!row.qId || !row.kpId"
                link
                type="primary"
                @click="goDiagnosis(row as ErrorRecordItem)"
              >
                去诊断
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="pager">
          <el-pagination
            v-model:current-page="page"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="load"
          />
        </div>
      </el-card>

      <div class="mobile-only mobile-list">
        <el-card v-for="row in records" :key="row.logId" class="mobile-card">
          <div class="mobile-head">
            <el-button class="error-record-link mobile-id" link type="primary" @click="openDetail(row)">
              {{ row.logId }}
            </el-button>
            <el-tag :type="row.status === 'CONFIRMED' ? 'success' : 'info'" size="small">
              {{ statusLabel(row.status) }}
            </el-tag>
          </div>
          <div class="mobile-kp">
            <span class="mobile-label">知识点</span>
            <span class="mobile-value">{{ row.kpId || "—" }} {{ row.kpName || "" }}</span>
          </div>
          <div class="mobile-text">
            <span class="mobile-label">题干</span>
            <span class="mobile-value">{{ row.correctedText || row.ocrText || "（未校正）" }}</span>
          </div>
          <ReviewStatus :result="row.reviewResult" :comment="row.reviewComment" />
          <div class="mobile-foot">
            <el-tag v-if="row.errorType" size="small" type="warning">
              {{ errorTypeLabel(row.errorType) }}
            </el-tag>
            <el-button
              v-if="row.qId && row.kpId"
              link
              type="primary"
              @click="openPractice(row)"
            >
              开始练习
            </el-button>
            <span v-else class="pending-link">待关联题目</span>
            <el-button v-if="row.qId && row.kpId && row.status === 'CONFIRMED'" link type="primary"
              @click="router.push({ path: '/diagnosis', query: { record: row.logId } })">生成讲解</el-button>
            <el-button
              v-if="!row.qId || !row.kpId"
              link
              type="primary"
              @click="goDiagnosis(row)"
            >
              去诊断
            </el-button>
          </div>
        </el-card>
        <div class="pager">
          <el-pagination
            v-model:current-page="page"
            :total="total"
            layout="total, prev, pager, next"
            @current-change="load"
          />
        </div>
      </div>
    </PageState>

    <QuestionPracticeDrawer
      v-model="drawerVisible"
      :q-id="activeQId"
      :kp-id="activeKpId"
      @completed="onPracticeCompleted"
    />

    <el-drawer
      v-model="detailVisible"
      title="错题详情"
      size="520px"
      class="error-record-drawer"
      append-to-body
    >
      <el-skeleton v-if="detailLoading" :rows="4" animated />
      <el-alert v-else-if="detailError" :title="detailError" type="error" show-icon :closable="false" />
      <template v-else-if="detail">
        <h3 class="detail-title">{{ detail.logId }} {{ detail.kpName || "未关联知识点" }}</h3>
        <p class="detail-text">{{ detail.correctedText || detail.ocrText || "（未校正）" }}</p>
        <p v-if="detail.studentNote" class="detail-text">学生备注：{{ detail.studentNote }}</p>
        <ReviewStatus :result="detail.reviewResult" :comment="detail.reviewComment" />
      </template>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { ERROR_LABELS } from "../utils/errorLabels";
import { onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { ElMessage } from "element-plus";
import PageState from "../components/PageState.vue";
import QuestionPracticeDrawer from "../components/QuestionPracticeDrawer.vue";
import ReviewStatus from "../components/ReviewStatus.vue";
import { getErrorRecord, listErrorRecords, type ErrorRecordItem } from "../api/errorBook";
import { useStudyDataRefresh } from "../composables/useStudyData";
import { reportError } from "../utils/telemetry";
import { getKnowledgeGraph } from "../api/course";
import { DEFAULT_COURSE_ID } from "../api/diagnosis";
import {
  DIAGNOSIS_PREFILL_KEY,
  MAX_MAPPING_TEXT_CHARS,
  buildMappingText,
  extractOptionBlock
} from "../utils/diagnosisText";

const router = useRouter();
const route = useRoute();
const records = ref<ErrorRecordItem[]>([]);
const total = ref(0);
const page = ref(1);
const size = ref(10);
const kpId = ref("");
const status = ref("");
const loading = ref(false);
const error = ref("");
const kpOptions = ref<{ kpId: string; name: string }[]>([]);
const drawerVisible = ref(false);
const activeQId = ref("");
const activeKpId = ref("");
const detailVisible = ref(false);
const detailLoading = ref(false);
const detailError = ref("");
const detail = ref<ErrorRecordItem | null>(null);

const errorTypeLabel = (value: string) => ERROR_LABELS[value] ?? value;
const statusLabel = (value?: string) =>
  value === "CONFIRMED" ? "已确认" : value === "DRAFT" ? "草稿" : value || "—";

const STATUS_FILTERS = new Set(["DRAFT", "CONFIRMED"]);
/** 学情首页的“去练这道错题”会带 ?status=CONFIRMED，这里必须生效，否则会把草稿也列出来 */
const syncStatusFromQuery = () => {
  const raw = route.query.status;
  const next = typeof raw === "string" && STATUS_FILTERS.has(raw) ? raw : "";
  if (next === status.value) return false;
  status.value = next;
  page.value = 1;
  return true;
};

let loadSeq = 0;

const load = async () => {
  const seq = ++loadSeq;
  loading.value = true;
  error.value = "";
  try {
    const result = await listErrorRecords({
      page: page.value,
      size: size.value,
      kpId: kpId.value || undefined,
      status: status.value || undefined
    });
    if (seq !== loadSeq) return; // 快速筛选/翻页时丢弃旧响应
    records.value = result.records ?? [];
    total.value = result.total ?? 0;
  } catch (e) {
    if (seq !== loadSeq) return;
    error.value = (e as Error).message || "错题列表加载失败";
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
};

const search = () => {
  page.value = 1;
  load();
};

const resetFilters = () => {
  kpId.value = "";
  status.value = "";
  page.value = 1;
  load();
};


let detailSeq = 0;
const openDetail = async (row: ErrorRecordItem) => {
  const seq = ++detailSeq;
  detailVisible.value = true;
  detailLoading.value = true;
  detailError.value = "";
  detail.value = null;
  try {
    const data = await getErrorRecord(row.logId);
    if (seq !== detailSeq) return;
    if (!data) throw new Error("错题详情不存在");
    detail.value = data;
  } catch (e) {
    if (seq === detailSeq) detailError.value = (e as Error).message || "错题详情加载失败";
  } finally {
    if (seq === detailSeq) detailLoading.value = false;
  }
};

const openPractice = (row: ErrorRecordItem) => {
  if (!row.qId || !row.kpId) {
    ElMessage.warning("这条错题缺少题目编号，无法直接练习");
    return;
  }
  activeQId.value = row.qId;
  activeKpId.value = row.kpId;
  drawerVisible.value = true;
};

/** 未关联题库题目的错题：去诊断台重新录入，并带上知识点预选与原文（含选项） */
const goDiagnosis = (row: ErrorRecordItem) => {
  const stem = (row.correctedText || row.ocrText || "").trim();
  // 学生修正题干时可能删掉选项；从 OCR 原文补回选项块，避免映射丢信号
  const optionBlock = row.ocrText ? extractOptionBlock(row.ocrText) : "";
  const text = buildMappingText(stem, optionBlock).slice(0, MAX_MAPPING_TEXT_CHARS);
  try {
    // 同标签页跳转，长文本走 sessionStorage，避免 URL 长度限制
    if (text) sessionStorage.setItem(DIAGNOSIS_PREFILL_KEY, text);
    else sessionStorage.removeItem(DIAGNOSIS_PREFILL_KEY);
  } catch {
    // 隐私模式/配额满时预填失败，不阻断跳转
  }
  router.push({
    path: "/diagnosis",
    query: row.kpId ? { kpId: row.kpId } : undefined
  });
};

const loadKpOptions = async () => {
  try {
    const graph = await getKnowledgeGraph(DEFAULT_COURSE_ID);
    kpOptions.value = (graph.nodes ?? []).map((node) => ({
      kpId: node.id ?? "",
      name: node.name ?? ""
    }));
  } catch (error) {
    // 知识点筛选是增强项，加载失败不阻断错题列表；但要留下可定位的痕迹
    reportError(error, "error-book.loadKpOptions");
  }
};

/** 抽屉关闭后刷新：练习会写 practice 记录并可能更新错题状态，列表不能停留在旧值 */
const onPracticeCompleted = () => {
  drawerVisible.value = false;
  void load();
};

/** 其它页面（诊断台/找题/计划）完成练习时同样回流，避免“练完回来还是旧列表” */
useStudyDataRefresh(() => {
  if (!drawerVisible.value) void load();
});

onMounted(() => {
  syncStatusFromQuery();
  loadKpOptions();
  load();
});

watch(
  () => route.query.status,
  () => {
    if (syncStatusFromQuery()) load();
  }
);
</script>

<style scoped>
.page {
  max-width: var(--app-page-max);
}
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: var(--app-space-5);
}
.page-head h2 {
  margin: 0;
  letter-spacing: -0.01em;
}
.sub {
  margin: 6px 0 0;
  color: var(--app-text-secondary);
  font-size: var(--app-fs-sm);
}
/* C 层：筛选器是阅读承载面，近实底 + 发丝边 + 轻阴影 */
.page .filter-card {
  margin-bottom: 16px;
  border-radius: var(--app-radius-inner);
  border-color: var(--app-hairline);
  box-shadow: var(--app-shadow-sm), inset 0 1px 0 var(--app-card-hi);
}
.page .filter-card :deep(.el-card__body) {
  padding: 12px;
}
.filters {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
}
.filters :deep(.el-button + .el-button) {
  margin-left: 0;
}
.page .filter-card :deep(.el-select__wrapper) {
  border-radius: var(--app-radius-sm);
  background: var(--app-surface-muted);
  box-shadow: inset 0 0 0 1px var(--app-hairline);
}
.filter {
  width: 220px;
}
.page .table-card {
  border-radius: var(--app-radius-inner);
  border-color: var(--app-hairline);
  box-shadow: var(--app-shadow-sm), inset 0 1px 0 var(--app-card-hi);
  overflow: hidden;
}
.table-card :deep(.el-table th.el-table__cell) {
  background: var(--app-surface-muted);
}
.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
}
.pager :deep(.el-pager li),
.pager :deep(.btn-prev),
.pager :deep(.btn-next) {
  border-radius: var(--app-radius-sm);
}
.pending-link {
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
  cursor: help;
}
.detail-title {
  margin: 0 0 12px;
  font-size: var(--app-fs-lg);
}
.detail-text {
  color: var(--app-text-secondary);
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.mobile-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
/* C 层子卡：18 外层里的 16 圆角，组内行距统一 12 */
.page .mobile-card {
  width: 100%;
  border-radius: var(--app-radius-lg);
  border-color: var(--app-hairline);
  box-shadow: var(--app-shadow-sm), inset 0 1px 0 var(--app-card-hi);
}
.page .mobile-card :deep(.el-card__body) {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px;
}
.mobile-head,
.mobile-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.mobile-id {
  font-weight: 600;
  color: var(--app-text);
  font-size: var(--app-fs-sm);
}
/* 每行“标签 + 值”：固定标签列，长题干在值列内部换行 */
.mobile-kp,
.mobile-text {
  display: grid;
  grid-template-columns: 52px minmax(0, 1fr);
  align-items: start;
  gap: 10px;
  margin: 0;
}
.mobile-label {
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
  line-height: 1.7;
}
.mobile-value {
  color: var(--app-text-secondary);
  font-size: var(--app-fs-sm);
  line-height: 1.7;
  overflow-wrap: anywhere;
}
.mobile-text .mobile-value {
  color: var(--app-text);
}
.mobile-foot {
  flex-wrap: wrap;
  padding-top: 12px;
  border-top: 1px solid var(--app-hairline);
}
.page .mobile-card :deep(.review-status) {
  margin-top: 0;
}
.desktop-only {
  display: block;
}
.mobile-only {
  display: none;
}
@media (max-width: 1024px) {
  .error-record-link {
    min-height: 44px;
  }
  .page-head {
    flex-direction: column;
  }
  .filter {
    width: 100%;
  }
  .desktop-only {
    display: none;
  }
  .mobile-only {
    display: flex;
  }
}
@media (max-width: 768px) {
  .page-head, .filters {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    align-items: center;
  }
  .page-head { grid-template-columns: 1fr auto; }
  .page-head h2 { font-family: "PingFang SC", "Microsoft YaHei", sans-serif; }
  .filters .filter { min-width: 0; }
  .filters .el-button { margin: 0; }
  .mobile-foot :deep(.el-button) { min-height: 44px; margin: 0; }
  .mobile-kp, .mobile-text { min-width: 0; }
  .filters :deep(.el-button) {
    width: 100%;
  }
  /* iOS 聚焦缩放：输入类字号不小于 16px；筛选控件保持 44 高 */
  .page .filter-card :deep(.el-select__wrapper) {
    min-height: 44px;
    font-size: 16px;
  }
  .page .filter-card :deep(.el-select__input) {
    font-size: 16px;
  }
  .pager {
    justify-content: center;
  }
  /* 页数多时允许换行，避免 44px 分页按钮把页面撑出横向滚动 */
  .pager :deep(.el-pagination) {
    flex-wrap: wrap;
    justify-content: center;
    row-gap: 6px;
    white-space: normal;
  }
}
</style>
