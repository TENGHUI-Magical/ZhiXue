<template>
  <div class="page diagnosis">
    <div class="page-head">
      <div>
        <h2>错题诊断</h2>
      </div>
      <el-button @click="router.push('/error-book')">查看错题本</el-button>
    </div>
    <ol class="steps" aria-label="诊断进度" aria-live="polite">
      <li
        v-for="(step, index) in steps" :key="index"
        :class="{ done: index < stage }" :aria-current="index === stage ? 'step' : undefined"
      >
        <span><Check v-if="index < stage" :size="16" aria-hidden="true" /><template v-else>{{ index + 1 }}</template></span>
        {{ step }}
      </li>
    </ol>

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
          <el-tag v-if="mapResult" :type="decisionType">{{ decisionLabel }}</el-tag>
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
              {{ item.kpId }} {{ item.name }} · {{ percent(item.score) }}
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
          <strong>{{ mapResult ? "未找到匹配的知识点" : needsReview ? "请先核对题干" : "等待匹配知识点" }}</strong>
          <p>{{ mapResult ? "补充题目条件后再试一次。" : "确认知识点后，可以查看讲解、教材依据和练习。" }}</p>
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
          <el-button type="primary" size="small" @click="goErrorBook">去错题本</el-button>
          <el-button size="small" @click="goPlan">去周计划</el-button>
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
            <el-tag size="small">{{ layerLabel(question.layer) }}</el-tag>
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
      :q-id="practiceQId"
      :kp-id="selectedKpId"
      :recommendation-id="practiceRecommendationId"
      @completed="onPracticeCompleted"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import type { UploadRequestOptions } from "element-plus";
import { Check, Upload as UploadIcon } from "@lucide/vue";
import { ApiError } from "../api/request";
import { ErrorCode } from "../api/errors";
import QuestionPracticeDrawer from "../components/QuestionPracticeDrawer.vue";
import ReviewStatus from "../components/ReviewStatus.vue";
import { getErrorRecord } from "../api/errorBook";
import { getQuestionDetail } from "../api/questions";
import { ocrReviewHints, type ReviewHint } from "../utils/ocrReview";
import BrandMark from "../components/BrandMark.vue";
import { listQuestionsByKp, type QuestionBrief } from "../api/course";
import {
  DEFAULT_COURSE_ID,
  LOW_CONFIDENCE_THRESHOLD,
  createErrorRecord,
  confirmErrorRecord,
  getExplain,
  getOcrTask,
  getRecommendations,
  mapKnowledgePoint,
  newClientToken,
  streamExplain,
  uploadOcrImage,
  type MapResult,
  type Recommendation,
  type SourceRef
} from "../api/diagnosis";
import {
  DIAGNOSIS_PREFILL_KEY,
  MAX_MAPPING_TEXT_CHARS,
  isAnswerKeyText
} from "../utils/diagnosisText";
import { useStudyDataRefresh } from "../composables/useStudyData";
import { clearSession } from "../utils/authSession";
import { reportError } from "../utils/telemetry";
import { ERROR_TYPE_OPTIONS, reflect, reflectionExample } from "../utils/practiceReflection";

const causes = ERROR_TYPE_OPTIONS;
const causeLabel = (type: string) => causes.find(item => item.value === type)?.label;

const LAYER_LABELS: Record<string, string> = {
  CONSOLIDATE: "同点巩固",
  VARIANT: "变式迁移",
  ADVANCE: "进阶挑战"
};

const router = useRouter();
const route = useRoute();
const questionText = ref("");
const errorType = ref("");
const work = ref("");
const suggestion = computed(() => reflect({
  steps: work.value, question: questionText.value, type: "", answer: "", standard: ""
}));
const clearCause = () => {
  errorType.value = "";
  work.value = "";
};
const matching = ref(false);
const mapResult = ref<MapResult | null>(null);
const selectedKpId = ref("");
/** 可选关联题库题目：有 qId 错题本才能直接进入练习（FR-05） */
const linkedQId = ref("");
const linkedQuestions = ref<QuestionBrief[]>([]);
const linkedLoading = ref(false);

const candidates = computed(() => mapResult.value?.candidates.slice(0, 3) ?? []);
const otherCandidates = computed(() => mapResult.value?.candidates.slice(3) ?? []);
const otherKpId = computed({
  get: () => otherCandidates.value.some(item => item.kpId === selectedKpId.value) ? selectedKpId.value : "",
  set: (kpId: string) => { selectedKpId.value = kpId; }
});
const decisionLabel = computed(() => {
  const decision = mapResult.value?.decision;
  if (decision === "AUTO") return "自动匹配";
  if (decision === "CONFIRM") return "待人工确认";
  if (decision === "FAILED") return "未匹配";
  return "";
});
const decisionType = computed(() => {
  const decision = mapResult.value?.decision;
  if (decision === "AUTO") return "success";
  if (decision === "CONFIRM") return "warning";
  return "danger";
});

const explaining = ref(false);
const explainText = ref("");
const explainBox = ref<HTMLElement | null>(null);
const sources = ref<SourceRef[]>([]);
const degraded = ref(false);
const degradeLevel = ref("");
const blocked = ref(false);
const explainId = ref("");
/** 仅收到 SSE done 才置 true：用户主动停止/中断不显示“已完成” */
const completed = ref(false);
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
const practiceVisible = ref(false);
const practiceQId = ref("");
const practiceRecommendationId = ref<number | null>(null);
const errorMsg = ref("");

const parsing = ref(false);
const lowConfidence = ref(false);
const reviewHints = ref<ReviewHint[]>([]);
const locateHint = ({ row, target }: ReviewHint) => {
  const field = document.getElementById("question-stem");
  if (!(field instanceof HTMLTextAreaElement)) return;
  const lines = field.value.split("\n");
  const source = lines[row - 1];
  if (!source) return;
  const offset = lines.slice(0, row - 1).join("\n").length + (row > 1 ? 1 : 0);
  // 用原始字符定位，兼容全角符号。规范化改变长度时只定位，不误选其他文字。
  const normalized = source.normalize("NFKC");
  const at = normalized.length === source.length ? normalized.indexOf(target) : source.indexOf(target);
  const start = offset + Math.max(at, 0);
  field.focus();
  field.setSelectionRange(start, at < 0 ? start : start + target.length);
};
const needsReview = computed(() => lowConfidence.value || reviewHints.value.length > 0);
const answerKeyDetected = ref(false);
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
const originalPhoto = ref("");
const showOriginal = ref(false);
const clearPhoto = () => {
  if (originalPhoto.value) URL.revokeObjectURL(originalPhoto.value);
  originalPhoto.value = "";
  showOriginal.value = false;
};
const clearReview = () => {
  lowConfidence.value = false;
  reviewHints.value = [];
};
// 规则 14 例外（2026-11-08）：本视图已超行数线，本次新增预填/答案页状态；
// 原因：必须复用既有 questionText/lowConfidence 生命周期；回滚：删除本次 hunk；到期：下次拆 composable。
const ocrError = ref("");
const ocrFollowUp = ref("");
let pollTimer: number | null = null;

/** 与后端 zhixue.ocr.max-image-bytes（5MB）对齐，超限时上传前直接拦截 */
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

let controller: AbortController | null = null;
/** 本轮流是否收到 done；连接提前结束且无 done 时不能把半截内容当完成 */
let doneSeen = false;
let authExpired = false;
/** 换图让上一轮上传、轮询和自动匹配的在途结果失效。 */
let uploadSeq = 0;

const stopPolling = () => {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer);
    pollTimer = null;
  }
};

const pollTask = (taskId: string, seq: number) => {
  let attempts = 0;
  let pollBusy = false;
  stopPolling();
  pollTimer = window.setInterval(async () => {
    if (seq !== uploadSeq || pollBusy) return;
    pollBusy = true;
    attempts += 1;
    if (attempts > 30) {
      stopPolling();
      parsing.value = false;
      ocrError.value = "识别超时，请手动录入题干";
      pollBusy = false;
      return;
    }
    try {
      const task = await getOcrTask(taskId);
      if (seq !== uploadSeq) return;
      if (task.status === "SUCCESS") {
        stopPolling();
        parsing.value = false;
        const text = task.fields?.stem || task.fields?.rawText || "";
        const lines = task.fields?.lines;
        const weakLine = Array.isArray(lines) && lines.some(
          line => typeof line?.score === "number" && line.score < LOW_CONFIDENCE_THRESHOLD
        );
        lowConfidence.value = (task.confidence ?? 0) < LOW_CONFIDENCE_THRESHOLD || weakLine;
        answerKeyDetected.value = isAnswerKeyText(text);
        if (!text) {
          ocrFollowUp.value = "未识别到题干，请手动输入后匹配知识点";
          return;
        }
        // 新图即使需要先核对，也不能沿用上一题的候选或讲解。
        resetDiagnosis();
        questionText.value = text;
        if (answerKeyDetected.value) {
          ocrFollowUp.value = "识别到答案页/答案区，请上传题干页或手动输入题干";
          return;
        }
        reviewHints.value = ocrReviewHints(text, lines);
        const rows = text.split(/\r?\n/);
        if (weakLine && lines?.length === rows.length) {
          const i = lines.findIndex(line => typeof line?.score === "number" && line.score < LOW_CONFIDENCE_THRESHOLD);
          if (i >= 0 && rows[i] && !reviewHints.value.some(h => h.row === i + 1)) {
            reviewHints.value.unshift({ row: i + 1, title: `第${i + 1}行 · 识别分数较低，点击定位`, target: rows[i] });
          }
        }
        if (needsReview.value) {
          showOriginal.value = true;
          ocrFollowUp.value = "识别完成。请先核对题干，再点击匹配知识点";
          return;
        }
        ocrFollowUp.value = "识别完成，正在自动匹配知识点…";
        await analyze();
        if (seq !== uploadSeq || questionText.value !== text) return;
        if (errorMsg.value) {
          ocrFollowUp.value = "自动匹配未完成，请调整题干后重试";
          return;
        }
        if (mapResult.value?.decision === "AUTO" && selectedKpId.value) {
          const chosen = selectedKpId.value;
          ocrFollowUp.value = "正在核对关联题目…";
          await nextTick();
          // 复用知识点变更时的关联请求，避免发起第二次查询。
          await pendingLink;
          if (seq !== uploadSeq || questionText.value !== text || selectedKpId.value !== chosen) return;
          const linked = linkedQuestions.value.find(q => q.qId === linkedQId.value);
          // 自动流程止于核对关联题目。选择错因后仍需本人点击生成。
          if (!linkedQId.value || linked?.questionText?.trim() !== text.trim()) {
            ocrFollowUp.value = "题干未能完整匹配唯一题目，请核对题干和知识点后再生成讲解";
            return;
          }
          ocrFollowUp.value = "已关联题库题目，请核对知识点并选择错因";
        } else if (mapResult.value?.decision === "CONFIRM") {
          ocrFollowUp.value = "识别完成。请确认知识点并选择错因";
        } else {
          ocrFollowUp.value = "未匹配到可靠知识点，请改写题干后重试";
        }
      } else if (task.status === "FAILED") {
        stopPolling();
        parsing.value = false;
        ocrError.value = task.errorMessage || "OCR 识别失败，请手动录入题干";
      }
    } catch {
      if (seq !== uploadSeq) return;
      stopPolling();
      parsing.value = false;
      ocrError.value = "识别状态查询失败，请手动录入题干";
    } finally {
      pollBusy = false;
    }
  }, 2000);
};

const handleUpload = async (options: UploadRequestOptions) => {
  const seq = ++uploadSeq;
  autoExplainSeq += 1;
  clearCause();
  matching.value = false;
  stopPolling();
  parsing.value = false;
  clearReview();
  clearPhoto();
  answerKeyDetected.value = false;
  ocrError.value = "";
  ocrFollowUp.value = "";
  // 拖拽上传不受 accept 限制，浏览器不会替我们过滤文件，先做与后端一致的预校验
  const file: File = options.file;
  if (file.size > MAX_UPLOAD_BYTES) {
    ocrError.value = "图片超过 5MB 上限，请压缩后重试";
    return;
  }
  if (file.type && file.type !== "image/jpeg" && file.type !== "image/png") {
    ocrError.value = "仅支持 JPG/PNG 图片";
    return;
  }
  originalPhoto.value = URL.createObjectURL(file);
  parsing.value = true;
  try {
    const data = await uploadOcrImage(file);
    if (seq === uploadSeq) pollTask(data.taskId, seq);
  } catch {
    if (seq !== uploadSeq) return;
    parsing.value = false;
    ocrError.value = "上传失败，请手动录入题干";
  }
};

const percent = (value: number) => `${Math.round(value * 100)}%`;
const sourceKey = (source: SourceRef) =>
  `${source.kpId}|${source.textbookPage ?? ""}|${source.title ?? ""}`;
const layerLabel = (layer: string) => LAYER_LABELS[layer] ?? layer;
const shortText = (text?: string | null) => {
  const value = (text ?? "").replace(/\s+/g, " ").trim();
  return value.length > 24 ? `${value.slice(0, 24)}…` : value || "（无题干）";
};
let linkedSeq = 0;
/** 选定知识点后拉该点题库题目；高置信唯一匹配时自动选中，失败只清空候选 */
const loadLinkedQuestions = async () => {
  const kp = selectedKpId.value;
  linkedQId.value = "";
  linkedQuestions.value = [];
  const seq = ++linkedSeq;
  if (!kp) {
    linkedLoading.value = false;
    return;
  }
  linkedLoading.value = true;
  try {
    const data = await listQuestionsByKp(kp, 20);
    if (seq !== linkedSeq || logId.value) return;
    linkedQuestions.value = data ?? [];
    const target = questionText.value.trim();
    if (target.length >= 10) {
      // 前缀相同的数值、SQL 引号内的空格和换行都可能改变题意。
      const matches = linkedQuestions.value.filter(item => item.questionText?.trim() === target);
      if (matches.length === 1) {
        linkedQId.value = matches[0].qId ?? "";
      }
    }
  } catch {
    if (seq === linkedSeq) linkedQuestions.value = [];
  } finally {
    if (seq === linkedSeq) linkedLoading.value = false;
  }
};
let pendingLink = Promise.resolve();
watch(selectedKpId, () => {
  pendingLink = loadLinkedQuestions();
});
// 降级标签用学生话术，不暴露 L2/L3 内部词；标签保留可读文本，释义放 tooltip。
// L3=本地教材知识卡（未调用大模型）；L2=备用模型完整产出或远程流中断仅返回部分正文，
// 两种情形都没有切换本地模板，文案不能写成“已切换备用模型”。
const degradeLabel = computed(() => {
  if (degradeLevel.value === "L3") return "本地教材知识卡";
  if (degradeLevel.value === "L4") return "暂未生成讲解";
  return "简化讲解";
});
const degradeTip = computed(() => {
  if (degradeLevel.value === "L3") return "显示本地课程资料和自查建议";
  if (degradeLevel.value === "L4") return "知识点原文缺失，暂无法生成讲解，请联系教师补全";
  if (degradeLevel.value === "L2") return "当前讲解由备用通道生成或只返回了部分内容，可重试获取完整讲解";
  return "当前讲解未完整返回，可重试获取完整讲解";
});

let recSeq = 0;
let explainQuerySeq = 0;
const resetExplainState = () => {
  recSeq += 1;
  explainQuerySeq += 1;
  recommendLoading.value = false;
  recommendFailed.value = false;
  explainText.value = "";
  sources.value = [];
  degraded.value = false;
  degradeLevel.value = "";
  blocked.value = false;
  explainId.value = "";
  completed.value = false;
  reviewResult.value = null;
  reviewComment.value = null;

  questions.value = [];
  errorMsg.value = "";
  doneSeen = false;
  authExpired = false;
};

const resetDiagnosis = () => {
  explainRunSeq += 1;
  // 先中止在途讲解流，避免旧流继续写入已清空的 explainText（竞态）
  controller?.abort();
  controller = null;
  explaining.value = false;
  resetExplainState();
  logId.value = "";
  draftLogId.value = draftToken = priorReturn.value = "";
  mapResult.value = null;
  selectedKpId.value = "";
};

const analyze = async () => {
  if (!questionText.value.trim()) {
    ElMessage.warning("请先输入题干");
    return;
  }
  if (answerKeyDetected.value) {
    ElMessage.warning("识别到答案页，请先换成题干页或手动输入题干");
    return;
  }
  resetDiagnosis();
  showOriginal.value = false;
  ocrFollowUp.value = "";
  const seq = uploadSeq;
  const text = questionText.value;
  matching.value = true;
  try {
    const data = await mapKnowledgePoint(text);
    if (seq !== uploadSeq || text !== questionText.value) return;
    mapResult.value = data;
    // 重新匹配只认本次结果。已确认记录和练习题由各自的载入逻辑还原。
    if (data.decision === "AUTO" && data.candidates.length) {
      selectedKpId.value = data.candidates[0].kpId;
    }
    if (data.decision === "FAILED") {
      ElMessage.warning("未匹配到可靠知识点，请手动选择或改写题干");
    }
  } catch (error) {
    if (seq !== uploadSeq) return;
    errorMsg.value = error instanceof Error ? error.message : "知识点映射失败";
  } finally {
    if (seq === uploadSeq) matching.value = false;
  }
};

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

/** SSE 事件分发：delta/source/degraded/done/error（error 含 60004 合规拦截） */
const handleFrame = (event: string, payload: Record<string, unknown>) => {
  switch (event) {
    case "meta":
      explainId.value = String(payload.explainId ?? "");
      break;
    case "source": {
      const source = payload as unknown as SourceRef;
      if (source.kpId && !sources.value.some((item) => sourceKey(item) === sourceKey(source))) {
        sources.value.push(source);
      }
      break;
    }
    case "delta":
      explainText.value += String(payload.text ?? "");
      // 流式长文自动跟随到底部（读屏由容器 aria-live 播报增量）
      void nextTick(() => {
        if (explainBox.value) explainBox.value.scrollTop = explainBox.value.scrollHeight;
      });
      break;
    case "degraded":
      degraded.value = true;
      degradeLevel.value = String(payload.level ?? "");
      break;
    case "done":
      doneSeen = true;
      completed.value = true;
      explainId.value = String(payload.explainId ?? explainId.value);

      void loadReviewState(explainId.value);
      break;
    case "error":
      // 契约 §2：60004 展示学术诚信提示，不展示讲解正文
      if (Number(payload.code) === 60004) {
        blocked.value = true;
        explainText.value = "";
      }
      explainId.value = "";

      errorMsg.value = String(payload.message ?? "讲解失败");
      break;
    default:
      // `: heartbeat` 注释帧在无 data 时已被跳过
      break;
  }
};

const redirectIfUnauthorized = (raw: unknown) => {
  const body = raw as { code?: number } | null;
  if (body?.code === 40100) {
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
    if (!doneSeen && !blocked.value && !errorMsg.value && !authExpired) {
      explainText.value = "";
      sources.value = [];
      explainId.value = "";

      errorMsg.value = "讲解生成中断，请重试";
    }
  } catch (error) {
    if (seq !== explainRunSeq || (error instanceof DOMException && error.name === "AbortError")) return;
    explainText.value = "";
    sources.value = [];
    explainId.value = "";

    errorMsg.value = error instanceof Error ? error.message : "讲解失败，请稍后重试";
  } finally {
    if (seq === explainRunSeq) explaining.value = false;
  }
};

let autoExplainSeq = 0;
// 旧练习链接仅预填。已确认的错题可从复盘或错题本直接生成讲解，复用同一记录。
watch(() => [route.query.record, route.query.autoExplain, route.query.qId] as const, async ([id, auto, qId]) => {
  const seq = ++autoExplainSeq;
  const saved = typeof id === "string" && !!id;
  if (route.query.explainId || (!saved && (auto !== "1" || typeof qId !== "string"))) return;
  practiceVisible.value = parsing.value = false;
  uploadSeq += 1;
  stopPolling();
  clearPhoto();
  clearReview();
  resetDiagnosis();
  clearCause();
  ocrFollowUp.value = ocrError.value = "";
  answerKeyDetected.value = false;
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
    await nextTick();
    await pendingLink;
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

const goErrorBook = () => router.push("/error-book");
const goPlan = () => router.push("/plan");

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

const openPractice = (question: Recommendation) => {
  practiceQId.value = question.qId;
  practiceRecommendationId.value = question.recommendationId ?? null;
  practiceVisible.value = true;
};

const onPracticeCompleted = async () => {
  practiceVisible.value = false;
  // 推荐列表由 useStudyDataRefresh 统一刷新（练习提交时已广播），此处只负责关闭抽屉
};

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
  logId.value = "";
  draftLogId.value = draftToken = priorReturn.value = "";
  if (clearLinkedQuestion) {
    linkedQId.value = "";
  }
  if (explaining.value || completed.value || explainText.value || questions.value.length || recommendLoading.value || recommendFailed.value) {
    explainRunSeq += 1;
    controller?.abort();
    controller = null;
    explaining.value = false;
    resetExplainState();
  }
};
watch([questionText, selectedKpId], () => {
  clearCause();
  resetForChange(true);
});
watch(errorType, () => resetForChange(false));
watch(linkedQId, () => { if (!logId.value && draftToken) resetForChange(false); });

/** 用户在题干框手动输入 / 粘贴：视为完成人工核对，解除低置信禁止 */
const onManualInput = () => {
  autoExplainSeq += 1;
  matching.value = false;
  clearCause();
  if (mapResult.value || selectedKpId.value || explainText.value) resetDiagnosis();
  // 只消除已处理的疑点。改一处不应让其他行的数字、引号等提醒随之消失。
  if (needsReview.value) reviewHints.value = ocrReviewHints(questionText.value);
  lowConfidence.value = false;
  // 用户改写了文本，不再按答案页拦截；改错后仍可在映射结果里人工调整
  answerKeyDetected.value = false;
  if (originalPhoto.value) ocrFollowUp.value = needsReview.value
    ? "还有待核对的内容，点击提示可定位到题干"
    : "题干已更新，请点击匹配知识点";
};

/** 低置信度不要求改写题干；显式确认“已核对”即可继续，符合契约人工核对要求 */
const acknowledgeLowConfidence = () => {
  clearReview();
  ocrError.value = "";
  showOriginal.value = false;
  // 仅撤掉核对提示，答案页和空题干仍需提示用户换图或补录。
  if (!answerKeyDetected.value && questionText.value.trim()) ocrFollowUp.value = "";
};

/** 错题本“去诊断”带入原文（含选项）；长文本走 sessionStorage，不占 URL */
onMounted(() => {
  let prefill = "";
  try {
    prefill = (sessionStorage.getItem(DIAGNOSIS_PREFILL_KEY) || "")
      .slice(0, MAX_MAPPING_TEXT_CHARS);
    if (prefill) sessionStorage.removeItem(DIAGNOSIS_PREFILL_KEY);
  } catch {
    // 隐私模式/存储被禁用：按未预填处理，不阻断诊断
    prefill = "";
  }
  if (route.query.record || route.query.autoExplain || !prefill) return;
  if (!questionText.value.trim()) {
    questionText.value = prefill;
    answerKeyDetected.value = isAnswerKeyText(prefill);
    if (answerKeyDetected.value) {
      ocrFollowUp.value = "带入的原文像答案页，请改成题干后再匹配";
    }
  }
});

onBeforeUnmount(() => {
  clearPhoto();
  uploadSeq += 1;
  autoExplainSeq += 1;
  explainRunSeq += 1;
  explainQuerySeq += 1;
  controller?.abort();
  stopPolling();
});

/** 练习/打卡完成后推荐层应重排（服务端按采纳与掌握度重新生成） */
useStudyDataRefresh(() => {
  if (logId.value) void loadRecommend();
});
</script>

<style scoped>
.diagnosis { --gap: clamp(16px, 1.65vw, 26px); }
.diagnosis .page-head { align-items: center; margin-bottom: var(--gap); }
.steps, .steps li, .card-head, .actions, .head-actions, .explain-done, .q-head, .done-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.steps {
  margin: 0 0 var(--gap);
  padding: 16px var(--gap);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-lg);
  background: var(--app-glass);
  list-style: none;
  font-size: var(--app-fs-sm);
  color: var(--app-text-secondary);
}
.steps li:not(:last-child) { flex: 1; }
.steps li:not(:last-child)::after {
  content: "";
  height: 1px;
  flex: 1;
  margin: 0 10px;
  background: var(--app-border-strong);
}
.steps span {
  display: grid;
  place-items: center;
  border: 1px solid var(--app-border-strong);
  border-radius: 50%;
  width: 28px;
  height: 28px;
  font-weight: 600;
}
.steps [aria-current], .steps .done { color: var(--app-primary); font-weight: 600; }
.steps [aria-current] span { color: white; background: var(--app-primary-strong); border-color: transparent; }
.steps .done span { background: var(--app-primary-soft); border-color: transparent; }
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
  .steps { justify-content: space-between; gap: 4px; padding: 12px 8px; font-size: var(--app-fs-xs); }
  .steps li { flex: 1; flex-direction: column; gap: 6px; white-space: nowrap; }
  .steps li:not(:last-child)::after { display: none; }
  .cause-check select { min-height: 44px; }
  .actions :deep(.el-button), .match-card :deep(.generate) { width: 100%; height: 44px; }
  .ocr-upload :deep(.el-upload-dragger) { padding: 16px 6px; }
  .match-empty .brand-mark { width: 58px; height: 58px; }
  .match-empty strong { margin-top: 12px; }
}
</style>
