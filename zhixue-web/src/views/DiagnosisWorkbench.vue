<template>
  <div class="page diagnosis">
    <div class="page-head">
      <div>
        <h2>错题诊断</h2>
      </div>
      <el-button @click="router.push('/error-book')">查看错题本</el-button>
    </div>
    <DiagnosisProgress :steps="steps" :stage="stage" />

    <el-alert
      v-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      closable
      class="error-bar"
      @close="errorMsg = ''"
    />

    <div class="workspace-row">
      <el-card class="upload-card">
        <div class="card-head">原题</div>
        <el-upload
          class="ocr-upload" :disabled="explaining" :class="{ compact: originalPhoto }"
          drag
          accept="image/jpeg,image/png"
          :show-file-list="false"
          :http-request="handleUpload"
        >
          <UploadIcon v-if="!originalPhoto" class="upload-icon" :size="28" aria-hidden="true" />
          <div class="upload-title">{{ originalPhoto ? "更换图片" : "上传错题图片" }}</div>
          <div v-if="!originalPhoto" class="upload-sub">点击选择或拖入 JPG、PNG 图片，单张不超过 5 MB</div>
        </el-upload>
        <div v-if="parsing" class="ocr-status" role="status">
          <span class="ocr-dot" />正在识别，请稍候…
        </div>
        <div v-if="ocrFollowUp" class="ocr-status ocr-follow-up" role="status">
          {{ ocrFollowUp }}
        </div>
        <details v-if="originalPhoto && !parsing" :key="originalPhoto" :open="showOriginal">
          <summary>查看原图，逐行核对</summary>
          <div class="photo">
            <img :src="originalPhoto" alt="本次上传的错题原图" />
          </div>
        </details>
        <el-alert
          v-if="needsReview"
          type="warning"
          :closable="false"
          show-icon
          class="ocr-alert"
          :title="lowConfidence ? '整题或部分文字的识别置信度低于 75%，请对照原图核对题干' : '以下字符可能改变题意，请对照原图核对'"
        >
          <button
            v-for="hint in reviewHints" :key="hint.title"
            type="button" class="review-link" @click="locateHint(hint)"
          >
            {{ hint.title }}
          </button>
        </el-alert>
        <el-alert
          v-if="ocrError"
          type="error"
          :closable="false"
          show-icon
          class="ocr-alert"
          :title="ocrError"
        />
        <label class="label" for="question-stem">题干</label>
        <el-input
          id="question-stem" v-model="questionText" :readonly="explaining"
          type="textarea"
          :rows="5"
          maxlength="3000"
          show-word-limit
          placeholder="直接输入或粘贴题目，也可以先上传图片。"
          @input="onManualInput"
        />
        <el-button
          v-if="needsReview"
          class="ack-btn"
          link
          type="primary"
          @click="acknowledgeLowConfidence"
        >
          我已核对识别结果，继续
        </el-button>
        <div class="actions">
          <el-button
            type="primary"
            :loading="matching"
            :disabled="explaining || parsing || needsReview || answerKeyDetected"
            @click="analyze"
          >
            匹配知识点
          </el-button>
        </div>
      </el-card>
      <el-card class="match-card">
        <div class="card-head">
          <span ref="matchHeading">知识点匹配</span>
          <el-tag v-if="decision" :type="decision.type">{{ decision.label }}</el-tag>
        </div>
        <el-skeleton v-if="matching" :rows="3" animated class="skeleton" />
        <div v-else-if="candidates.length" class="match-list">
          <div class="label">选择最符合题意的一项</div>
          <el-radio-group v-model="selectedKpId" :disabled="explaining">
            <el-radio
              v-for="item in candidates"
              :key="item.kpId"
              :value="item.kpId"
              border
              class="match-item"
            >
              {{ item.kpId }} {{ item.name }} · {{ pct(item.score) }}
            </el-radio>
          </el-radio-group>
          <el-select
            v-if="otherCandidates.length"
            v-model="otherKpId" :disabled="explaining"
            filterable
            class="full-select more-candidates"
            aria-label="搜索其余知识点"
            placeholder="前三项都不合适？按编号或名称搜索其余知识点"
          >
            <el-option
              v-for="item in otherCandidates"
              :key="item.kpId"
              :value="item.kpId"
              :label="`${item.kpId} · ${item.name}`"
            />
          </el-select>
        </div>
        <div v-else-if="!selectedKpId" class="match-empty">
          <BrandMark :size="88" />
          <strong>{{ decision ? "未找到匹配的知识点" : needsReview ? "请先核对题干" : "等待匹配知识点" }}</strong>
          <p>{{ decision ? "补充题目条件后再试一次。" : "确认知识点后，可以查看讲解、教材依据和练习。" }}</p>
        </div>
        <div v-if="selectedKpId" class="linked-question">
          <div class="label">关联题库题目（可选）</div>
          <el-select
            v-model="linkedQId"
            clearable
            filterable
            class="full-select"
            :loading="linkedLoading"
            :disabled="!!logId || explaining"
            placeholder="选择一道题库题目，错题本即可直接练习"
          >
            <el-option
              v-for="(item, index) in linkedQuestions"
              :key="item.qId ?? index"
              :label="`${item.qId} · ${shortText(item.questionText)}`"
              :value="item.qId ?? ''"
            />
          </el-select>
          <p v-if="logId" class="linked-hint">
            错题记录已创建，关联题目已固定。如需更换，请修改题干或知识点后重新分析。
          </p>
          <p v-else-if="!linkedLoading && !linkedQuestions.length" class="linked-hint">
            暂未关联题目，确认后将保存错题并提供教材学习卡。
          </p>
          <p v-else class="linked-hint">
            确认后将保存到错题本。未关联原题时提供教材学习卡。
          </p>
        </div>
        <div v-if="selectedKpId && !parsing" class="cause-check">
          <details>
            <summary>回看解题过程（选填）</summary>
            <textarea
              v-model="work" rows="3" maxlength="500" aria-label="本题解题过程"
              :placeholder="reflectionExample(questionText)" :disabled="explaining || !!logId"
              @input="errorType = ''"
            />
            <p v-if="work.trim()" aria-live="polite">
              <strong v-if="suggestion.type">可能是{{ causeLabel(suggestion.type) }}。</strong>{{ suggestion.reason }}
            </p>
            <p>过程只在本页核对，不会随错题保存。</p>
          </details>
          <label>我认为的错因
            <select v-model="errorType" :disabled="explaining || !!logId">
              <option value="">请根据自己的解题过程选择</option>
              <option v-for="item in causes" :key="item.value" :value="item.value">{{ item.label }}</option>
            </select>
          </label>
          <p v-if="!logId">点击生成讲解时，题目和所选错因会一起存入错题本。</p>
        </div>
        <el-button
          v-show="candidates.length || selectedKpId || parsing"
          class="generate"
          type="primary"
          :loading="explaining"
          :disabled="!canExplain"
          @click="startExplain"
        >
          生成启发式讲解
        </el-button>
      </el-card>
    </div>
    <el-card v-if="explaining || explainText || blocked || degraded" class="explain-detail">
      <div class="card-head">
        <span ref="explainHeading">启发式讲解</span>
        <span class="head-actions">
          <el-tooltip v-if="degraded" :content="degradeTip" placement="top">
            <el-tag type="warning">{{ degradeLabel }}</el-tag>
          </el-tooltip>
          <el-tag v-if="blocked" type="danger">学术诚信拦截</el-tag>
          <el-button v-if="explaining" size="small" @click="stopExplain">停止生成</el-button>
        </span>
      </div>
      <el-skeleton v-if="explaining && !explainText" :rows="4" animated class="skeleton" />
      <div
        v-else-if="explainText"
        ref="explainBox"
        class="explain-text"
        aria-live="polite"
      >{{ explainText }}</div>
      <p v-if="priorReturn && reviewResult == null" role="status">上次讲解被退回，教师意见为“{{ priorReturn }}”。本次讲解待复核。</p>
      <ReviewStatus v-if="explainText" :result="reviewResult" :comment="reviewComment" />
      <div
        v-if="completed && !explaining && !errorMsg && !blocked"
        class="explain-done"
        role="status"
      >
        <div class="done-copy">
          <strong>{{ degradeLevel === "L3" ? "已展示教材学习卡" : "讲解已生成" }}，错题已归档</strong>
          <span>{{ linkedQId ? "可在错题本查看教师复核意见，或继续练习。" : "未关联题库原题，本次学习卡不进入常规教师评阅队列。" }}</span>
        </div>
        <div class="done-actions">
          <el-button type="primary" size="small" @click="router.push('/error-book')">去错题本</el-button>
          <el-button size="small" @click="router.push('/plan')">去周计划</el-button>
        </div>
      </div>
      <div v-if="sources.length" class="sources">
        <div class="label">教材依据</div>
        <div v-for="source in sources" :key="sourceKey(source)" class="source-item">
          《数据库系统概论（第6版）》{{ source.textbookPage || "页码待定" }} ·
          {{ source.title || source.kpId }}
        </div>
      </div>
    </el-card>

    <el-card v-if="logId || questions.length || recommendFailed || recommendLoading" class="recommend-card">
      <div class="card-head">分层练习</div>
      <div v-if="!questions.length" class="recommend-empty">
        <p>{{ recommendLoading ? "正在准备练习…" : recommendFailed ? "练习加载失败，请重试。" : "暂无同类练习，可以先去错题本复习。" }}</p>
        <el-button
          v-if="recommendFailed && !recommendLoading"
          size="small"
          type="primary"
          plain
          class="recommend-retry"
          @click="loadRecommend"
        >
          重新获取推荐
        </el-button>
      </div>
      <div v-else>
        <button
          v-for="question in questions"
          :key="question.qId"
          type="button"
          class="question"
          @click="openPractice(question)"
        >
          <span class="q-head">
            <el-tag size="small">{{ layerLabel(question.layer, '') }}</el-tag>
            <el-tag size="small" type="info">难度 {{ question.difficulty }}</el-tag>
            <span class="q-id">{{ question.qId }} · {{ question.reason }}</span>
            <span class="q-action">开始练习</span>
          </span>
          <span class="q-text">{{ question.questionText }}</span>
        </button>
      </div>
    </el-card>

    <QuestionPracticeDrawer
      v-model="practiceVisible"
      :q-id="practice.qId"
      :kp-id="selectedKpId"
      :recommendation-id="practice.recommendationId"
      @completed="practiceVisible = false"
    />
  </div>
</template>

<script setup lang="ts">
import { useDiagnosisInput } from "../composables/useDiagnosisInput";
import { usePracticeDrawer } from "../composables/usePracticeDrawer";
import { useExplainStream } from "../composables/useExplainStream";
import { layerLabel, pct } from "../utils/format";
import { computed, nextTick, onBeforeUnmount, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import DiagnosisProgress from "../components/DiagnosisProgress.vue";
import { Upload as UploadIcon } from "@lucide/vue";
import { ApiError } from "../api/request";
import { ErrorCode, isUnauthorized } from "../api/errors";
import QuestionPracticeDrawer from "../components/QuestionPracticeDrawer.vue";
import ReviewStatus from "../components/ReviewStatus.vue";
import { getErrorRecord } from "../api/errorBook";
import { getQuestionDetail } from "../api/questions";
import BrandMark from "../components/BrandMark.vue";
import {
  DEFAULT_COURSE_ID,
  createErrorRecord,
  confirmErrorRecord,
  getExplain,
  getRecommendations,
  newClientToken,
  streamExplain,
  type Recommendation
} from "../api/diagnosis";
import { useStudyDataRefresh } from "../composables/useStudyData";
import { clearSession } from "../utils/authSession";
import { reportError } from "../utils/telemetry";
import { ERROR_TYPE_OPTIONS, reflect, reflectionExample } from "../utils/practiceReflection";

const causes = ERROR_TYPE_OPTIONS;
const causeLabel = (type: string) => causes.find(item => item.value === type)?.label;

const router = useRouter();
const route = useRoute();
const errorType = ref("");
const work = ref("");
const clearCause = () => {
  errorType.value = "";
  work.value = "";
};
const explaining = ref(false);
const reviewResult = ref<"PASS" | "RETURN" | null>(null);
const reviewComment = ref<string | null>(null);
const logId = ref("");
const priorReturn = ref("");
let draftToken = "";
/** 本轮讲解对应的 DRAFT 记录：confirm 失败重试时复用，不重复建草稿 */
const draftLogId = ref("");

const questions = ref<Recommendation[]>([]);
const recommendLoading = ref(false);
/** 推荐请求失败时提供可点重试出口，避免「失败」与「无推荐」在界面上不可区分 */
const recommendFailed = ref(false);
const { practice, practiceVisible, openPractice } = usePracticeDrawer();
const errorMsg = ref("");
const {
  explainText, explainBox, sources, sourceKey, degraded, degradeLevel, degradeLabel,
  degradeTip, blocked, explainId, completed, handleFrame, clearContent, resetStream
} = useExplainStream(errorMsg, id => void loadReviewState(id));

let autoExplainSeq = 0;
const {
  questionText, matching, selectedKpId, linkedQId, linkedQuestions, linkedLoading,
  candidates, otherCandidates, otherKpId, decision, shortText, waitForLink,
  parsing, originalPhoto, showOriginal, ocrError, ocrFollowUp, lowConfidence, reviewHints,
  needsReview, answerKeyDetected, locateHint, acknowledgeLowConfidence,
  handleUpload, onManualInput, analyze, resetInput, resetDiagnosis
} = useDiagnosisInput(logId, errorMsg, explainText, () => {
  autoExplainSeq++;
  clearCause();
}, () => {
  cancelExplanation();
  clearRecord();
});

const suggestion = computed(() => reflect({
  steps: work.value, question: questionText.value, type: "", answer: "", standard: ""
}));
const canExplain = computed(() => !!selectedKpId.value && !!errorType.value && !!questionText.value.trim()
  && !parsing.value && !matching.value && !linkedLoading.value && !needsReview.value && !answerKeyDetected.value);
const steps = computed(() => [
  parsing.value ? "识别题目" : needsReview.value ? "核对题干" : "录入题目",
  matching.value ? "匹配中" : selectedKpId.value && !errorType.value ? "确认错因" : "确认知识点",
  explaining.value ? "生成讲解" : "查看讲解",
  "分层练习"
]);
const stage = computed(() => {
  if (parsing.value || needsReview.value || answerKeyDetected.value) return 0;
  if (completed.value && !explaining.value && !blocked.value) return 3;
  if (explaining.value || explainText.value || blocked.value) return 2;
  return matching.value || candidates.value.length || selectedKpId.value ? 1 : 0;
});
const matchHeading = ref<HTMLElement>();
const explainHeading = ref<HTMLElement>();
// 小屏上下一步可能完全在屏幕外，进入新步骤时只滚动一次。
watch(stage, async (next, prev) => {
  if (next <= prev || next === 3) return;
  await nextTick();
  const heading = next === 1 ? matchHeading.value : explainHeading.value;
  if (heading && heading.getBoundingClientRect().top > window.innerHeight * 0.65) {
    heading.scrollIntoView({ block: "start" });
  }
});

let controller: AbortController | null = null;
let authExpired = false;
let recSeq = 0;
let explainQuerySeq = 0;
const resetExplainState = () => {
  recSeq += 1;
  explainQuerySeq += 1;
  recommendLoading.value = false;
  recommendFailed.value = false;
  resetStream();
  reviewResult.value = null;
  reviewComment.value = null;
  questions.value = [];
  authExpired = false;
};

const cancelExplanation = () => {
  explainRunSeq += 1;
  // 先中止在途讲解流，避免旧流继续写入已清空的 explainText（竞态）
  controller?.abort();
  controller = null;
  explaining.value = false;
  resetExplainState();
};

function clearRecord() {
  logId.value = "";
  draftLogId.value = draftToken = priorReturn.value = "";
}

const loadExplainDetail = async (id: string) => {
  resetExplainState();
  const seq = ++explainQuerySeq;
  explaining.value = true;
  try {
    const data = await getExplain(id);
    if (seq !== explainQuerySeq) return;
    if (!data) throw new Error("讲解记录不存在");
    explainText.value = data.content || "";
    sources.value = data.sources ?? [];
    degraded.value = !!data.degraded;
    degradeLevel.value = data.degradeLevel ?? "";
    blocked.value = !!data.blocked;
    explainId.value = data.explainId;
    reviewResult.value = data.reviewResult ?? null;
    reviewComment.value = data.reviewComment ?? null;
  } catch (error) {
    if (seq === explainQuerySeq) {
      errorMsg.value = error instanceof Error ? error.message : "讲解记录加载失败";
    }
  } finally {
    if (seq === explainQuerySeq) explaining.value = false;
  }
};

const loadReviewState = async (id: string) => {
  if (!id) return;
  const seq = ++explainQuerySeq;
  const current = () => seq === explainQuerySeq && explainId.value === id;
  // done 可能先于日志落库。仅对本次讲解的查无记录短暂重查，不重发生成请求。
  for (const delay of [0, 150, 350]) {
    if (delay) await new Promise(resolve => window.setTimeout(resolve, delay));
    if (!current()) return;
    try {
      const data = await getExplain(id);
      if (!current() || data?.explainId !== id) return;
      reviewResult.value = data.reviewResult ?? null;
      reviewComment.value = data.reviewComment ?? null;
      return;
    } catch (error) {
      // 保留流式正文，未取得该条记录时不显示复核标记。
      if (!current() || !(error instanceof ApiError) || error.code !== ErrorCode.NOT_FOUND) return;
    }
  }
};

watch(
  () => route.query.explainId,
  (id) => {
    if (typeof id === "string" && id) void loadExplainDetail(id);
  },
  { immediate: true }
);

const redirectIfUnauthorized = (raw: unknown) => {
  if (isUnauthorized(raw)) {
    authExpired = true;
    clearSession();
    void router.replace("/login");
    return true;
  }
  return false;
};

let explainRunSeq = 0;
const startExplain = async () => {
  if (!canExplain.value || explaining.value) return;
  ocrFollowUp.value = "";
  if (questionText.value.length > 2000) {
    errorMsg.value = "讲解题干最多 2000 字，请保留本题的题干、条件和选项。";
    return;
  }
  if (reviewResult.value === "RETURN") priorReturn.value = reviewComment.value || "请核对原讲解";
  const seq = ++explainRunSeq;
  const streamController = new AbortController();
  controller?.abort();
  controller = streamController;
  resetExplainState();
  explaining.value = true;

  try {
    // 契约前置：先落一条 CONFIRMED 错题记录，再请求讲解
    const recordId = await ensureRecord(seq);
    if (!recordId || seq !== explainRunSeq) return;
    void loadRecommend();
    await streamExplain(
      {
        logId: recordId,
        kpId: selectedKpId.value,
        errorType: errorType.value,
        questionText: questionText.value,
        forceRefresh: !!priorReturn.value
      },
      (event, payload) => {
        if (seq === explainRunSeq) handleFrame(event, payload);
      },
      streamController.signal,
      redirectIfUnauthorized
    );
    if (seq !== explainRunSeq) return;
    // 连接正常结束却没有 done：不能把半截讲解当成完整结果
    if (!completed.value && !blocked.value && !errorMsg.value && !authExpired) {
      clearContent();
      errorMsg.value = "讲解生成中断，请重试";
    }
  } catch (error) {
    if (seq !== explainRunSeq || (error instanceof DOMException && error.name === "AbortError")) return;
    clearContent();
    errorMsg.value = error instanceof Error ? error.message : "讲解失败，请稍后重试";
  } finally {
    if (seq === explainRunSeq) explaining.value = false;
  }
};

// 旧练习链接仅预填。已确认的错题可从复盘或错题本直接生成讲解，复用同一记录。
watch(() => [route.query.record, route.query.autoExplain, route.query.qId] as const, async ([id, auto, qId]) => {
  const seq = ++autoExplainSeq;
  const saved = typeof id === "string" && !!id;
  if (route.query.explainId || (!saved && (auto !== "1" || typeof qId !== "string"))) return;
  practiceVisible.value = false;
  resetInput();
  resetDiagnosis();
  clearCause();
  matching.value = true;
  try {
    const row = saved ? await getErrorRecord(id) : null;
    if (seq !== autoExplainSeq) return;
    if (saved && (!row || row.status !== "CONFIRMED" || !row.kpId || !row.qId || row.logId !== id))
      throw new Error("请在错题本核对原题和确认状态。");
    const key = row?.qId || String(qId);
    const detail = row?.correctedText ? null : await getQuestionDetail(key);
    if (seq !== autoExplainSeq) return;
    questionText.value = row?.correctedText || detail?.questionText || "";
    selectedKpId.value = row?.kpId || detail?.kpId || "";
    if (!questionText.value.trim() || !selectedKpId.value) throw new Error("题目缺少题干或知识点");
    await waitForLink();
    if (seq !== autoExplainSeq) return;
    linkedQId.value = key;
    if (!row) {
      ocrFollowUp.value = "已带入练习题，请核对知识点并选择错因";
      return;
    }
    errorType.value = row.errorType || "UNCLASSIFIED";
    await nextTick();
    if (seq !== autoExplainSeq) return;
    logId.value = row.logId;
    if (row.reviewResult === "RETURN") priorReturn.value = row.reviewComment || "请核对原讲解";
    matching.value = false;
    await startExplain();
  } catch (err) {
    if (seq === autoExplainSeq) errorMsg.value = err instanceof Error ? err.message : "读取错题失败";
  } finally {
    if (seq === autoExplainSeq) matching.value = false;
  }
}, { immediate: true });

/** 用户主动中断流式讲解；abort 后 finally 会复位 explaining，不落错误提示 */
const stopExplain = () => {
  controller?.abort();
};

/** 只在学生明确生成时确认。超时复用同一令牌，冲突时核对已保存内容。 */
const ensureRecord = async (seq: number) => {
  if (logId.value) return logId.value;
  const qId = linkedQId.value || undefined;
  const payload = { kpId: selectedKpId.value, errorType: errorType.value, correctedText: questionText.value };
  if (!draftLogId.value) {
    draftToken ||= newClientToken();
    const created = await createErrorRecord({ ...payload, courseId: DEFAULT_COURSE_ID, clientToken: draftToken, qId });
    if (seq !== explainRunSeq) return;
    draftLogId.value = created.logId;
  }
  const id = draftLogId.value;
  try {
    const confirmed = await confirmErrorRecord(id, payload);
    if (confirmed.status !== "CONFIRMED" || confirmed.logId !== id) throw new Error("请重试确认错题");
  } catch (err) {
    if (!(err instanceof ApiError) || err.code !== 40900) throw err;
    const saved = await getErrorRecord(id);
    if (saved.status !== "CONFIRMED" || saved.kpId !== payload.kpId || saved.errorType !== payload.errorType
        || saved.correctedText !== payload.correctedText || (saved.qId || undefined) !== qId) throw err;
  }
  if (seq !== explainRunSeq) return;
  logId.value = id;
  return id;
};

/** 推荐列表由 useStudyDataRefresh 在练习提交后统一刷新。 */
const loadRecommend = async () => {
  const seq = ++recSeq;
  recommendLoading.value = true;
  recommendFailed.value = false;
  try {
    // 契约参数是 logId；没有记录时才退回 kpId（理论上不会发生）
    const params = logId.value
      ? { logId: logId.value }
      : { kpId: selectedKpId.value };
    const data = await getRecommendations({ ...params, courseId: DEFAULT_COURSE_ID });
    if (seq === recSeq) questions.value = data;
  } catch (error) {
    // 推荐失败不影响讲解展示，但静默会让人误以为“本题没有同类练习”
    if (seq === recSeq) recommendFailed.value = true;
    reportError(error, "diagnosis.recommend");
  } finally {
    if (seq === recSeq) recommendLoading.value = false;
  }
};

// 题干/知识点变化后，旧错题记录与旧关联题目都不再对应当前内容；
// 只改错因时记录需重建，但关联题目仍有效，不能静默清空。
const resetForChange = (clearLinkedQuestion: boolean) => {
  clearRecord();
  if (clearLinkedQuestion) linkedQId.value = "";
  if (explaining.value || completed.value || explainText.value || questions.value.length || recommendLoading.value || recommendFailed.value) {
    cancelExplanation();
  }
};
watch([questionText, selectedKpId], () => {
  clearCause();
  resetForChange(true);
});
watch(errorType, () => resetForChange(false));
watch(linkedQId, () => { if (!logId.value && draftToken) resetForChange(false); });

onBeforeUnmount(() => {
  autoExplainSeq += 1;
  explainRunSeq += 1;
  explainQuerySeq += 1;
  controller?.abort();
});

/** 练习/打卡完成后推荐层应重排（服务端按采纳与掌握度重新生成） */
useStudyDataRefresh(() => {
  if (logId.value) void loadRecommend();
});
</script>

<style scoped>
.diagnosis { --gap: clamp(16px, 1.65vw, 26px); }
.diagnosis .page-head { align-items: center; margin-bottom: var(--gap); }
.card-head, .actions, .head-actions, .explain-done, .q-head, .done-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.workspace-row { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--gap); }
.diagnosis .el-card :deep(.el-card__body) { padding: var(--gap); }
.card-head, .actions, .explain-done { justify-content: space-between; flex-wrap: wrap; }
.card-head span { scroll-margin-top: 34px; }
.card-head { font-size: 17px; font-weight: 600; margin-bottom: 18px; }
.actions { margin-top: 18px; justify-content: flex-end; }
.actions :deep(.el-button), .match-card :deep(.generate) { height: 40px; min-width: 128px; }
.cause-check {
  margin-top: 16px;
  border-top: 1px solid var(--app-border);
  padding-top: 14px;
  font-size: var(--app-fs-sm);
  line-height: 1.6;
}
.cause-check summary { color: var(--app-primary); cursor: pointer; }
.cause-check label { display: grid; margin-top: 12px; }
.cause-check textarea, .cause-check select {
  box-sizing: border-box;
  width: 100%;
  min-height: 40px;
  padding: 8px;
  margin-top: 6px;
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-sm);
  background: var(--app-surface);
  color: var(--app-text);
  font: inherit;
  resize: vertical;
}
.cause-check p { margin: 6px 0 0; color: var(--app-text-secondary); overflow-wrap: anywhere; }
.full-select, .ocr-upload :deep(.el-upload), .match-list :deep(.el-radio-group) { width: 100%; }
.ocr-upload :deep(.el-upload-dragger) {
  padding: 24px 10px;
  color: var(--app-primary);
  border: 1px dashed color-mix(in srgb, currentColor 45%, transparent);
  background: color-mix(in srgb, var(--app-primary-soft) 50%, transparent);
  border-radius: var(--app-radius-md);
}
.ocr-upload :deep(.el-upload-dragger:hover), .ocr-upload :deep(.is-dragover) {
  border-color: var(--app-primary);
  background: var(--app-primary-soft);
}
.ocr-upload.compact :deep(.el-upload-dragger) { padding: 9px; }
.upload-title { font-weight: 600; font-size: var(--app-fs-md); }
.upload-icon { display: block; margin: 0 auto 10px; }
.upload-sub, .linked-hint, .match-empty p, .source-item, .q-id, .done-copy span {
  font-size: var(--app-fs-sm);
  line-height: 1.65;
  color: var(--app-text-muted);
  margin: 6px 0 0;
}
.label { display: block; margin: 18px 0 10px; font-weight: 500; font-size: var(--app-fs-sm); }
.ocr-status, details { color: var(--app-primary); margin-top: 12px; font-size: var(--app-fs-sm); }
summary { cursor: pointer; }
.photo { max-height: 300px; overflow: auto; margin-top: 8px; }
.photo img { width: 100%; display: block; }
.error-bar { margin-bottom: 14px; }
.ocr-alert, .ack-btn { margin-top: 12px; }
.ocr-alert :deep(.el-alert__description) { color: var(--app-text); line-height: 1.65; }
.review-link {
  display: block;
  padding: 5px 0;
  border: 0;
  color: var(--app-text);
  background: transparent;
  cursor: pointer;
  text-align: left;
  font: inherit;
  text-decoration: underline;
  text-underline-offset: 3px;
  overflow-wrap: anywhere;
}
.review-link:hover { color: var(--app-primary-strong); }
.upload-card :deep(.el-textarea__inner) { padding: 12px 14px 24px; font-size: 14px; line-height: 1.65; }
.match-card :deep(.el-card__body) { height: 100%; display: flex; flex-direction: column; }
.match-empty {
  flex: 1;
  display: grid;
  place-items: center;
  align-content: center;
  padding: 32px 0 56px;
  text-align: center;
}
.match-empty strong { margin-top: 20px; font-size: var(--app-fs-md); }
.match-empty .brand-mark { opacity: .8; }
.match-list :deep(.match-item) {
  width: 100%;
  min-height: 44px;
  height: auto;
  padding: 12px;
  margin: 0 0 10px;
  border-radius: var(--app-radius-sm);
}
.match-list :deep(.el-radio__label) { white-space: normal; overflow-wrap: anywhere; line-height: 1.5; }
.match-list :deep(.match-item.is-checked) { background: var(--app-primary-soft); }
.generate { align-self: flex-end; margin-top: 20px; }
.explain-detail, .recommend-card { margin-top: var(--gap); scroll-margin-top: 14px; }
.head-actions, .q-head { flex-wrap: wrap; }
.explain-text { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.9; max-height: 55vh; overflow: auto; }
.explain-done { padding: 14px; margin-top: 18px; background: var(--app-primary-soft); border-radius: var(--app-radius-md); }
.done-copy span, .q-text { display: block; }
.question {
  width: 100%;
  display: block;
  background: none;
  text-align: left;
  border: 0;
  border-top: 1px solid var(--app-divider);
  padding: 16px 4px;
  font: inherit;
  cursor: pointer;
  color: inherit;
}
.question:hover, .question:focus-visible { background: var(--app-primary-soft); }
.q-text { margin-top: 10px; line-height: 1.6; overflow-wrap: anywhere; }
.q-action { margin-left: auto; color: var(--app-primary); font-size: var(--app-fs-sm); }
@media (max-width: 1020px) {
  .workspace-row { grid-template-columns: 1fr; }
  .match-empty { padding: 16px 0; }
}
@media (max-width: 767px) {
  .cause-check select { min-height: 44px; }
  .actions :deep(.el-button), .match-card :deep(.generate) { width: 100%; height: 44px; }
  .ocr-upload :deep(.el-upload-dragger) { padding: 16px 6px; }
  .match-empty .brand-mark { width: 58px; height: 58px; }
  .match-empty strong { margin-top: 12px; }
}
</style>
