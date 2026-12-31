<template>
  <el-drawer
    v-model="visible"
    title="题目练习"
    :size="isMobile ? '92%' : '480px'"
    :direction="isMobile ? 'btt' : 'rtl'"
    destroy-on-close
    class="practice-drawer"
    :class="{ 'glass-sheet': isMobile }"
    append-to-body
    @closed="onClosed"
  >
    <PageState :loading="loading" :error="error" retry-text="重新加载" @retry="load">
      <div v-if="submissionResult" class="submission-result">
        <el-result
          :icon="submissionResult.isCorrect ? 'success' : 'error'"
          :title="submissionResult.message"
        />
        <div class="answer-compare">
          <div>
            <span>你的答案</span>
            <strong>{{ firstAnswer || "未作答" }}</strong>
          </div>
          <div>
            <span>正确答案</span>
            <strong>{{ answer?.answerText || "暂无参考答案" }}</strong>
          </div>
        </div>
        <el-button v-if="!answer" link type="primary" :loading="answerLoading" @click="loadReference">重新获取参考答案</el-button>
        <p class="result-reason">{{ reasonText }}</p>
        <div v-if="showAnalysis" class="answer-panel explain-text" role="status">
          <strong>题库解析</strong>
          <p class="stem">{{ answer?.analysisText || "本题暂无解析，请对照参考答案复习知识点。" }}</p>
        </div>
        <PracticeReflection
          v-if="submissionResult.canReflect && answer && detail && (detail.kpId || props.kpId)"
          :key="currentQId"
          :q-id="currentQId"
          :kp-id="detail.kpId || props.kpId"
          :question="detail.questionText || ''"
          :answer="firstAnswer"
          :standard="answer?.answerText || ''"
          :type="detail.questionType || ''"
        />
        <p class="result-progress">{{ progressText }}</p>
        <div class="result-mastery" role="status" aria-live="polite">
          <template v-if="masteryLoading">正在查询学习记录…</template>
          <template v-else-if="masteryValue != null && statDate">
            截至 {{ statDate }}，该知识点的掌握度估计为 {{ pct(masteryValue) }}
          </template>
          <template v-else>{{ masteryUnavailable ? "暂时无法获取画像，可稍后刷新。" : "本次作答已保存，重复练习按同日同题合并统计。" }}</template>
        </div>
        <el-button class="result-link" link type="primary" @click="goPortrait">
          查看学情画像
        </el-button>
      </div>
      <template v-else-if="detail">
        <div class="meta">
          <el-tag size="small">{{ detail.questionType || "题目" }}</el-tag>
          <el-tag v-if="detail.difficulty" size="small" type="info">
            难度 {{ detail.difficulty }}
          </el-tag>
          <span class="kp">{{ detail.kpId }} {{ detail.kpName || "" }}</span>
        </div>

        <div class="stem">{{ detail.questionText }}</div>

        <el-radio-group
          v-if="(detail.questionType === '单选' || isJudge) && detail.options?.length"
          v-model="selectedOption"
          :disabled="answerLoading || revealed"
          class="options"
        >
          <el-radio
            v-for="option in detail.options"
            :key="option.key"
            :value="option.key"
            border
            class="option"
          >
            {{ option.key }}. {{ option.text }}
          </el-radio>
        </el-radio-group>

        <el-checkbox-group
          v-else-if="detail.questionType === '多选' && detail.options?.length"
          v-model="selectedOptions"
          :disabled="answerLoading || revealed"
          class="options"
        >
          <el-checkbox
            v-for="option in detail.options"
            :key="option.key"
            :value="option.key"
            border
            class="option"
          >
            {{ option.key }}. {{ option.text }}
          </el-checkbox>
        </el-checkbox-group>

        <el-radio-group
          v-else-if="isJudge"
          v-model="selectedOption"
          :disabled="answerLoading || revealed"
          class="options"
        >
          <el-radio value="对" border class="option">对</el-radio>
          <el-radio value="错" border class="option">错</el-radio>
        </el-radio-group>

        <el-input
          v-else
          v-model="myAnswer"
          :readonly="answerLoading || revealed"
          type="textarea"
          :rows="6"
          maxlength="3000"
          show-word-limit
          placeholder="先完整写下你的答案或解题思路，再查看参考答案"
        />

        <el-alert
          v-if="!revealed"
          class="tip"
          type="info"
          :closable="false"
          show-icon
          :title="isObjective ? '先核对首答，提交成功后展示参考答案。' : '查看参考答案后锁定首答，请据实自评。'"
        />

        <div v-if="revealed && isObjective" class="answer-panel">
          <strong>本次首答为 {{ firstAnswer }}</strong>
          <p>提交后显示判分和参考答案。</p>
        </div>
        <div v-else-if="revealed && answer" class="answer-panel">
          <el-divider content-position="left">参考答案</el-divider>
          <div class="answer">{{ answer.answerText || "暂无参考答案" }}</div>
          <div v-if="answer.analysisText" class="analysis">
            <strong>解析：</strong>{{ answer.analysisText }}
          </div>
          <el-divider content-position="left">自评</el-divider>
          <el-select
            v-model="selfErrorType"
            class="error-type"
            clearable
            placeholder="错因（可选，默认未归类）"
          >
            <el-option
              v-for="item in ERROR_TYPE_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
          <div class="hint">
            按自评记录，错因可以暂不确定。
          </div>
        </div>
      </template>
    </PageState>
    <template #footer>
      <div v-if="submissionResult" class="actions drawer-footer-actions">
        <el-button
          type="primary"
          :disabled="mode !== 'plan' && !nextQuestion"
          @click="goNext"
        >
          下一题
        </el-button>
        <el-button :aria-expanded="showAnalysis" @click="showAnalysis = !showAnalysis">
          {{ showAnalysis ? "收起本题讲解" : "查看本题讲解" }}
        </el-button>
        <el-button text @click="visible = false">完成</el-button>
      </div>
      <div v-else-if="detail && !revealed" class="actions drawer-footer-actions">
        <el-button
          type="primary"
          :loading="answerLoading"
          :disabled="!canReveal"
          @click="reveal"
        >
          {{ isObjective ? "核对首答，提交后查看参考答案" : "查看参考答案" }}
        </el-button>
        <span v-if="!canReveal" class="hint">先作答或写下思路，再查看答案</span>
        <template v-if="mode === 'plan'">
          <el-button :loading="submitting" @click="recordOnly">仅记录进度（未作答）</el-button>
          <span class="hint">不计正确率、不入可信闭环</span>
        </template>
      </div>
      <div v-else-if="detail && revealed && (isObjective || answer)" class="actions drawer-footer-actions">
        <el-button
          v-if="isObjective"
          type="primary"
          :loading="submitting"
          @click="submit()"
        >
          提交本题（系统判分）
        </el-button>
        <template v-else>
          <el-button type="success" :loading="submitting" @click="submit(true)">
            我答对了（自评）
          </el-button>
          <el-button type="warning" :loading="submitting" @click="submit(false)">
            我答错了（自评）
          </el-button>
        </template>
        <el-button v-if="isObjective && !submitting && !sent" @click="revealed = false">返回修改</el-button>
      </div>
    </template>
  </el-drawer>
</template>

<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import PageState from "./PageState.vue";
import PracticeReflection from "./PracticeReflection.vue";
import { ERROR_TYPE_OPTIONS } from "../utils/practiceReflection";
import {
  getQuestionDetail,
  getQuestionAnswer,
  type QuestionAnswer,
  type QuestionDetail
} from "../api/questions";
import {
  DEFAULT_COURSE_ID,
  getRecommendations,
  newClientToken,
  startPractice,
  submitPractice,
  type Recommendation
} from "../api/diagnosis";
import { getPortrait } from "../api/portrait";
import { describeError, isGloballyNotified } from "../api/errors";
import { notifyStudyDataChanged } from "../composables/useStudyData";
import { useIsMobile } from "../composables/useBreakpoint";
import { reportError } from "../utils/telemetry";
import { pct } from "../utils/format";
import { checkinPlan } from "../api/plan";

interface Props {
  modelValue: boolean;
  qId: string;
  kpId: string;
  recommendationId?: number | null;
  mode?: "practice" | "plan";
  planId?: number | null;
}
const props = withDefaults(defineProps<Props>(), {
  recommendationId: null,
  mode: "practice",
  planId: null
});
const router = useRouter();
/** 手机（<768）：抽屉改为底部上滑 Sheet，方向/尺寸随断点切换 */
const isMobile = useIsMobile();
const emit = defineEmits<{
  (e: "update:modelValue", value: boolean): void;
  (e: "completed", payload: { isCorrect: boolean; practiceId?: number; verified?: boolean }): void;
  (e: "next"): void;
}>();
const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit("update:modelValue", value)
});
const loading = ref(false);
const answerLoading = ref(false);
const submitting = ref(false);
const error = ref("");
const detail = ref<QuestionDetail | null>(null);
const answer = ref<QuestionAnswer | null>(null);
const currentQId = ref(props.qId);
const currentRecommendationId = ref<number | null>(props.recommendationId ?? null);
const nextQuestion = ref<Recommendation | null>(null);
const nextLoading = ref(false);
const timingUnavailable = ref(false);
const selectedOption = ref("");
const selectedOptions = ref<string[]>([]);
const myAnswer = ref("");
const revealed = ref(false);
const firstAnswer = ref("");
const sent = ref(false);
const showAnalysis = ref(false);
const statDate = ref("");
const masteryUnavailable = ref(false);
/** 主观题自评错因；不选时后端落 UNCLASSIFIED，客观题由服务端规则推断 */
const selfErrorType = ref("");
type Completion = { isCorrect: boolean; practiceId?: number; verified?: boolean };
const completedResult = ref<Completion | null>(null);
const submissionResult = ref<(Completion & {
  message: string; canReflect: boolean; errorType?: string | null; costSeconds: number | null;
}) | null>(null);
/** 画像只返回入榜知识点，不能用未入榜推断分数 */
const masteryValue = ref<number | null>(null);
const masteryLoading = ref(false);
const isJudge = computed(() =>
  ["判断", "判断题"].includes(detail.value?.questionType ?? ""));
const canReveal = computed(() => {
  if (!detail.value) return false;
  if (detail.value.questionType === "单选" || isJudge.value) return !!selectedOption.value;
  if (detail.value.questionType === "多选") return selectedOptions.value.length > 0;
  return myAnswer.value.trim().length > 0;
});
const combinedAnswer = computed(() => {
  if (detail.value?.questionType === "单选" || isJudge.value) return selectedOption.value;
  if (detail.value?.questionType === "多选") return selectedOptions.value.join(",");
  return myAnswer.value.trim();
});

/** 单选/多选/判断由服务端判分；其余题型保留自评 */
const isObjective = computed(() =>
  ["单选", "多选", "判断", "判断题"].includes(detail.value?.questionType ?? ""));
const reasonText = computed(() => {
  const result = submissionResult.value;
  if (!result) return "";
  if (result.isCorrect) return isObjective.value ? "本次首答正确" : "已记录你的自评结果";
  const reason = ERROR_TYPE_OPTIONS.find((item) => item.value === result.errorType)?.label;
  return reason ? `错因：${reason}` : "可对照解析复盘，确认后再存入错题本。";
});
const progressText = computed(() => {
  const result = submissionResult.value;
  if (!result || result.costSeconds == null) {
    return timingUnavailable.value ? "本次作答已记录（服务端耗时不可用）" : "本次作答已记录";
  }
  return `本次用时 ${result.costSeconds} 秒（服务端计时）`;
});
const reset = () => {
  loadSeq += 1;
  clearFields();
};
const clearFields = () => {
  revealSeq += 1;
  loading.value = false;
  answerLoading.value = false;
  submitting.value = false;
  error.value = "";
  detail.value = null;
  answer.value = null;
  selectedOption.value = "";
  selectedOptions.value = [];
  myAnswer.value = "";
  revealed.value = false;
  firstAnswer.value = "";
  sent.value = false;
  showAnalysis.value = false;
  statDate.value = "";
  masteryUnavailable.value = false;
  selfErrorType.value = "";
  submissionResult.value = null;
  completedResult.value = null;
  masteryValue.value = null;
  masteryLoading.value = false;
  nextQuestion.value = null;
  nextLoading.value = false;
  timingUnavailable.value = false;
  submitToken = "";
  submitTokenKey = "";
  progressToken = "";
};

let loadSeq = 0;
let revealSeq = 0;
let submitToken = "";
let progressToken = "";
let submitTokenKey = "";
const onClosed = () => {
  // 提交后由学生主动关闭时再通知父页刷新，避免结果与讲解入口被提前卸载。
  if (!visible.value) {
    const completed = completedResult.value;
    completedResult.value = null;
    if (completed) {
      emit("completed", {
        isCorrect: completed.isCorrect,
        practiceId: completed.practiceId,
        verified: completed.verified
      });
    }
    reset();
  }
};
const loadMastery = async (kpId: string) => {
  const seq = loadSeq;
  masteryLoading.value = true;
  try {
    const portrait = await getPortrait({ silent: true });
    if (seq !== loadSeq) return;
    const hit = portrait?.weakestKps?.find(item => item.kpId === kpId);
    statDate.value = portrait?.statDate ?? "";
    masteryValue.value = typeof hit?.mastery === "number" ? hit.mastery : null;
  } catch (err) {
    if (seq === loadSeq) masteryUnavailable.value = true;
    reportError(err, "practice.portrait");
  } finally {
    if (seq === loadSeq) masteryLoading.value = false;
  }
};

/** 请求层已统一提示的码（40300/40900/42900/50000/网络）不再重复弹 toast */
const notifyFailure = (error: unknown, fallback: string) => {
  const code = (error as { code?: number } | null)?.code;
  if (typeof code === "number" && isGloballyNotified(code)) return;
  ElMessage.error(describeError(error, fallback));
};
const goPortrait = () => {
  visible.value = false;
  void router.push("/portrait");
};
const prepareNext = async (kpId: string) => {
  if (props.mode === "plan") return;
  const seq = loadSeq;
  nextLoading.value = true;
  try {
    const recommendations = await getRecommendations({ kpId, courseId: DEFAULT_COURSE_ID });
    if (seq !== loadSeq) return;
    nextQuestion.value = recommendations.find((item) => item.qId !== currentQId.value) ?? null;
  } catch (err) {
    if (seq === loadSeq) nextQuestion.value = null;
    reportError(err, "practice.next");
  } finally {
    if (seq === loadSeq) nextLoading.value = false;
  }
};
const goNext = async () => {
  if (props.mode === "plan") {
    emit("next");
    return;
  }
  const next = nextQuestion.value;
  if (!next) return;
  currentQId.value = next.qId;
  currentRecommendationId.value = next.recommendationId ?? null;
  reset();
  await load();
};
const tokenForCurrentQuestion = () => {
  const key = `${currentQId.value}:${currentRecommendationId.value ?? ""}`;
  if (submitTokenKey !== key || !submitToken) {
    submitTokenKey = key;
    submitToken = newClientToken();
  }
  return submitToken;
};
const load = async () => {
  const seq = ++loadSeq;
  clearFields();
  if (!currentQId.value) {
    error.value = "缺少题目编号";
    return;
  }
  loading.value = true;
  try {
    const data = await getQuestionDetail(currentQId.value);
    if (seq !== loadSeq) return; // 快速切题时丢弃旧响应
    if (props.mode !== "plan") {
      try {
        await startPractice({ qId: currentQId.value, clientToken: tokenForCurrentQuestion() });
      } catch {
        // 打点不可用不阻断作答，结果态只显示服务端耗时不可用，不用前端秒表顶替。
        timingUnavailable.value = true;
      }
    }
    if (seq !== loadSeq) return;
    detail.value = data;
  } catch (e) {
    if (seq !== loadSeq) return;
    error.value = (e as Error).message || "题目加载失败";
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
};
const reveal = async () => {
  if (!canReveal.value || answerLoading.value || revealed.value) return;
  const original = combinedAnswer.value;
  if (isObjective.value) {
    firstAnswer.value = original;
    revealed.value = true;
    return;
  }
  const seq = ++revealSeq;
  const qId = currentQId.value;
  answerLoading.value = true;
  try {
    const data = await getQuestionAnswer(qId);
    // 快速切题/关闭重开时丢弃旧响应，避免把上一题的答案写回当前抽屉
    if (seq !== revealSeq || qId !== currentQId.value) return;
    if (!data?.answerText?.trim()) throw new Error("参考答案缺失，本题暂不计分。");
    firstAnswer.value = original;
    answer.value = data;
    revealed.value = true;
  } catch (e) {
    if (seq !== revealSeq) return;
    notifyFailure(e, "参考答案加载失败");
  } finally {
    if (seq === revealSeq) answerLoading.value = false;
  }
};

// 客观题只有在收到服务端判分后才读答案。取答案失败只重试读取，不再次提交。
const loadReference = async () => {
  const seq = loadSeq;
  answerLoading.value = true;
  try {
    const data = await getQuestionAnswer(currentQId.value);
    if (seq === loadSeq) answer.value = data;
  } catch (err) {
    if (seq === loadSeq) notifyFailure(err, "首答已保存，请重试读取参考答案");
  } finally {
    if (seq === loadSeq) answerLoading.value = false;
  }
};
const submit = async (isCorrect?: boolean) => {
  if (!detail.value || submitting.value || submissionResult.value || !revealed.value || !firstAnswer.value) return;
  const seq = loadSeq;
  const kpId = detail.value.kpId || props.kpId;
  if (!kpId) {
    ElMessage.error("题目缺少知识点归属，无法提交");
    return;
  }
  submitting.value = sent.value = true;
  // 主观题自评错误时才提交错因；客观题由服务端按规则推断，前端不传
  const errorType = isCorrect === false && !isObjective.value
    ? (selfErrorType.value || null)
    : null;
  try {
    // 计划模式：打卡走 checkin（answered=true）；客观题由服务端判分，主观题自评
    if (props.mode === "plan" && props.planId != null) {
      const result = await checkinPlan(props.planId, {
        qId: currentQId.value,
        clientToken: tokenForCurrentQuestion(),
        answered: true,
        myAnswer: firstAnswer.value,
        isCorrect,
        errorType,
        // 计划打卡无服务端计时（契约不含 startToken），不信任前端自算耗时，置 null
        costSeconds: null
      });
      if (seq !== loadSeq) return;
      if (isObjective.value) await loadReference();
      if (seq !== loadSeq) return;
      submitToken = "";
      const actual = result.isCorrect ?? isCorrect ?? false;
      const mode = result.gradingMode ?? (isObjective.value ? "AUTO" : "SELF");
      const message = mode === "AUTO"
        ? (actual ? "已打卡：系统判分正确" : "已打卡：系统判分错误")
        : (actual ? "已打卡：自评正确" : "已打卡：自评错误");
      ElMessage.success(message);
      completedResult.value = { isCorrect: actual, practiceId: result.practiceId ?? undefined, verified: result.verified };
      submissionResult.value = { ...completedResult.value, message, canReflect: (result.isCorrect ?? isCorrect) === false,
        errorType, costSeconds: null };
      notifyStudyDataChanged({ type: "checkin", kpId, isCorrect: actual });
      void loadMastery(kpId);
      return;
    }
    const result = await submitPractice({
      qId: currentQId.value,
      kpId,
      isCorrect,
      myAnswer: firstAnswer.value,
      errorType,
      startToken: tokenForCurrentQuestion(),
      source: currentRecommendationId.value != null ? "RECOMMEND" : "SELF",
      recommendationId: currentRecommendationId.value,
      // 同一题复用 token：超时/连点重试不会写出两条作答
      clientToken: tokenForCurrentQuestion()
    });
    if (seq !== loadSeq) return;
    if (isObjective.value) await loadReference();
    if (seq !== loadSeq) return;
    submitToken = "";
    const actual = result.isCorrect ?? isCorrect ?? false;
    const mode = result.gradingMode ?? (isObjective.value ? "AUTO" : "SELF");
    const message = result.duplicate
      ? "已提交过，返回首次结果"
      : (mode === "AUTO"
        ? (actual ? "系统判分：正确" : "系统判分：错误")
        : (actual ? "已记录自评：正确" : "已记录自评：错误"));
    ElMessage.success(message);
    completedResult.value = { isCorrect: actual, practiceId: result.practiceId };
    submissionResult.value = { ...completedResult.value, message, canReflect: (result.isCorrect ?? isCorrect) === false,
      errorType, costSeconds: result.costSeconds ?? null };
    // 掌握度 / 错题本 / 今日建议 / 周计划都由服务端聚合，写完广播一次让订阅页重拉
    notifyStudyDataChanged({ type: "practice", kpId, isCorrect: actual });
    void loadMastery(kpId);
    void prepareNext(kpId);
  } catch (e) {
    if (seq === loadSeq) notifyFailure(e, "提交失败");
  } finally {
    if (seq === loadSeq) submitting.value = false;
  }
};

/** 仅记录进度（计划模式）：不写 practice_record，不计正确率/不入可信闭环 */
const recordOnly = async () => {
  if (submitting.value) return;
  if (props.mode !== "plan" || props.planId == null) return;
  const seq = loadSeq;
  try {
    await ElMessageBox.confirm(
      "未作答仅记录进度：不计正确率、不计入可信闭环。确认？",
      "仅记录进度",
      { type: "warning", confirmButtonText: "仅记录", cancelButtonText: "去作答" }
    );
  } catch {
    return;
  }
  if (seq !== loadSeq || submitting.value) return;
  submitting.value = true;
  try {
    await checkinPlan(props.planId, {
      qId: currentQId.value,
      clientToken: progressToken ||= newClientToken(),
      answered: false
    });
    if (seq !== loadSeq) return;
    progressToken = "";
    ElMessage.success("已记录进度（未验证）");
    notifyStudyDataChanged({ type: "checkin", kpId: detail.value?.kpId || props.kpId });
    emit("completed", { isCorrect: false, verified: false });
    visible.value = false;
  } catch (e) {
    if (seq === loadSeq) notifyFailure(e, "记录失败");
  } finally {
    if (seq === loadSeq) submitting.value = false;
  }
};

watch(
  () => [props.modelValue, props.qId, props.recommendationId, props.planId] as const,
  ([open]) => {
    if (!open) { loadSeq += 1; revealSeq += 1; return; }
    currentQId.value = props.qId;
    currentRecommendationId.value = props.recommendationId ?? null;
    void load();
  },
  { immediate: true }
);
</script>

<style scoped>
.meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-bottom: 12px;
}
.kp {
  color: var(--app-text-muted);
  font-size: var(--app-fs-sm);
}
.stem {
  font-size: var(--app-fs-md);
  line-height: 1.7;
  color: var(--app-text);
  margin-bottom: 16px;
  white-space: pre-wrap;
}
.options {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 10px;
  margin-bottom: 16px;
}
.option {
  margin-right: 0;
  width: 100%;
  height: auto;
  min-height: 44px;
  padding: 10px 12px;
}
.tip {
  margin-top: 12px;
}
.actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 16px;
}
.error-type {
  width: 240px;
  max-width: 100%;
  margin-top: 8px;
}
.hint {
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
}
.submission-result .explain-text { width: 100%; text-align: left; overflow-wrap: anywhere; }
.submission-result {
  display: grid;
  place-items: center;
  min-height: 320px;
}
.answer-compare {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  width: 100%;
  margin-bottom: 12px;
}
.answer-compare > div {
  min-width: 0;
  padding: 12px;
  border-radius: var(--app-radius-sm);
  background: var(--app-surface-muted);
}
.answer-compare span,
.answer-compare strong {
  display: block;
}
.answer-compare span {
  margin-bottom: 4px;
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
}
.answer-compare strong {
  overflow-wrap: anywhere;
}
.result-reason,
.result-progress {
  margin: 4px 0;
  text-align: center;
}
.result-progress {
  color: var(--app-text-secondary);
  font-size: var(--app-fs-sm);
}
.result-mastery {
  margin-top: 6px;
  color: var(--app-text-secondary);
  font-size: var(--app-fs-sm);
  text-align: center;
}
.result-link { margin-top: 2px; }
.drawer-footer-actions {
  width: 100%;
  margin-top: 0;
}
:deep(.el-drawer__footer) {
  padding: 12px 20px;
  border-top: 1px solid var(--app-border);
  background: var(--app-surface);
}
.answer-panel { margin-top: 8px; }
.answer {
  font-size: var(--app-fs-md);
  line-height: 1.7;
  color: var(--app-text);
  white-space: pre-wrap;
  background: var(--app-surface-muted);
  border-radius: var(--app-radius-sm);
  padding: 12px;
}
.analysis {
  margin-top: 12px;
  line-height: 1.7;
  color: var(--app-text-secondary);
  white-space: pre-wrap;
}
:deep(.el-drawer) { max-width: 92vw; }
@media (max-width: 767px) {
  :deep(.el-drawer) {
    width: 92vw !important;
  }
  /* 底部 Sheet 必须全宽，不受上面的 92vw 兜底限制 */
  :deep(.el-drawer.glass-sheet) {
    width: 100% !important;
    max-width: 100vw !important;
  }
  .stem {
    font-size: 16px;
  }
  /* 手机输入字号 ≥16px：避免 iOS 聚焦自动放大 */
  :deep(.el-textarea__inner) {
    font-size: 16px;
  }
  :deep(.el-drawer__footer) {
    padding: 10px 16px 12px;
  }
}
</style>
