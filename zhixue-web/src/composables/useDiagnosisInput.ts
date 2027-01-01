import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch, type Ref } from "vue";
import { useRoute } from "vue-router";
import { ElMessage, type UploadRequestOptions } from "element-plus";
import { listQuestionsByKp, type QuestionBrief } from "../api/course";
import {
  getOcrTask, LOW_CONFIDENCE_THRESHOLD, mapKnowledgePoint, uploadOcrImage,
  type MapResult, type OcrTask
} from "../api/diagnosis";
import { DIAGNOSIS_PREFILL_KEY, MAX_MAPPING_TEXT_CHARS, isAnswerKeyText } from "../utils/diagnosisText";
import { ocrReviewHints, type ReviewHint } from "../utils/ocrReview";
import { useOcrTask } from "./useOcrTask";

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

const shortText = (text?: string | null) => {
  const value = (text ?? "").replace(/\s+/g, " ").trim();
  return value.length > 24 ? `${value.slice(0, 24)}…` : value || "（无题干）";
};

/** 负责录入、人工核对、匹配和关联。工作台保留错题写入、讲解和评阅回流。 */
export function useDiagnosisInput(
  logId: Ref<string>, errorMsg: Ref<string>, explainText: Ref<string>,
  onEdit: () => void, resetResult: () => void
) {
  const route = useRoute();
  const questionText = ref("");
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
  const decisions = {
    AUTO: { label: "自动匹配", type: "success" },
    CONFIRM: { label: "待人工确认", type: "warning" },
    FAILED: { label: "未匹配", type: "danger" }
  } as const;
  const decision = computed(() => mapResult.value && decisions[mapResult.value.decision]);

  const { parsing, ocrError, originalPhoto, upload, resetUpload, cancelUpload } =
    useOcrTask(uploadOcrImage, getOcrTask, acceptOcr);
  const showOriginal = ref(false);
  const ocrFollowUp = ref("");
  const lowConfidence = ref(false);
  const reviewHints = ref<ReviewHint[]>([]);
  const needsReview = computed(() => lowConfidence.value || reviewHints.value.length > 0);
  const answerKeyDetected = ref(false);
  const clearReview = () => {
    lowConfidence.value = false;
    reviewHints.value = [];
  };

  let matchSeq = 0;
  function resetInput() {
    matchSeq++;
    resetUpload();
    resetReview();
  }

  function resetReview() {
    clearReview();
    showOriginal.value = false;
    answerKeyDetected.value = false;
    ocrFollowUp.value = "";
  }

  function resetDiagnosis() {
    resetResult();
    mapResult.value = null;
    selectedKpId.value = "";
  }

  function beginEdit() {
    matchSeq++;
    onEdit();
    matching.value = false;
  }

  function handleUpload({ file }: UploadRequestOptions) {
    beginEdit();
    if (!answerKeyDetected.value && !needsReview.value) ocrFollowUp.value = "";
    return upload(file);
  }

  async function acceptOcr(task: OcrTask, text: string) {
    // 空结果不能把上一题的低置信或答案页标记冲掉。
    if (!text) ocrFollowUp.value = "未识别到题干，请手动输入后匹配知识点";
    if (!text && questionText.value) return;
    if (text) resetReview();
    const lines = task.fields?.lines;
    const weak = Array.isArray(lines)
      ? lines.findIndex(line => typeof line?.score === "number" && line.score < LOW_CONFIDENCE_THRESHOLD)
      : -1;
    lowConfidence.value = (task.confidence ?? 0) < LOW_CONFIDENCE_THRESHOLD || weak >= 0;
    answerKeyDetected.value = isAnswerKeyText(text);
    if (!text) return;
    // 新图即使需要先核对，也不能沿用上一题的候选或讲解。
    resetDiagnosis();
    questionText.value = text;
    if (answerKeyDetected.value) {
      ocrFollowUp.value = "识别到答案页/答案区，请上传题干页或手动输入题干";
      return;
    }
    reviewHints.value = ocrReviewHints(text, lines);
    const rows = text.split(/\r?\n/);
    if (weak >= 0 && lines?.length === rows.length && rows[weak] && !reviewHints.value.some(h => h.row === weak + 1)) {
      reviewHints.value.unshift({ row: weak + 1, title: `第${weak + 1}行 · 识别分数较低，点击定位`, target: rows[weak] });
    }
    if (needsReview.value) {
      showOriginal.value = true;
      ocrFollowUp.value = "识别完成。请先核对题干，再点击匹配知识点";
      return;
    }
    await matchOcr(text);
  }

  /** 自动流程止于核对关联题目。选择错因后仍需本人点击生成。 */
  async function matchOcr(text: string) {
    ocrFollowUp.value = "识别完成，正在自动匹配知识点…";
    const seq = await analyze();
    const current = () => seq === matchSeq && questionText.value === text;
    if (!current()) return;
    const chosen = selectedKpId.value;
    if (errorMsg.value) {
      ocrFollowUp.value = "自动匹配未完成，请调整题干后重试";
    } else if (mapResult.value?.decision === "CONFIRM") {
      ocrFollowUp.value = "识别完成。请确认知识点并选择错因";
    } else if (mapResult.value?.decision !== "AUTO" || !chosen) {
      ocrFollowUp.value = "未匹配到可靠知识点，请改写题干后重试";
    } else {
      ocrFollowUp.value = "正在核对关联题目…";
      await waitForLink();
      if (!current() || selectedKpId.value !== chosen) return;
      const linked = linkedQuestions.value.find(q => q.qId === linkedQId.value);
      ocrFollowUp.value = linkedQId.value && linked?.questionText?.trim() === text.trim()
        ? "已关联题库题目，请核对知识点并选择错因"
        : "题干未能完整匹配唯一题目，请核对题干和知识点后再生成讲解";
    }
  }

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

  // 复用选定知识点时触发的请求，不能再查一次或提前覆盖题号。
  async function waitForLink() {
    await nextTick();
    await pendingLink;
  }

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
    const seq = ++matchSeq;
    const text = questionText.value;
    matching.value = true;
    try {
      const data = await mapKnowledgePoint(text);
      if (seq !== matchSeq || text !== questionText.value) return;
      mapResult.value = data;
      // 重新匹配只认本次结果。已确认记录和练习题由各自的载入逻辑还原。
      if (data.decision === "AUTO" && data.candidates.length) {
        selectedKpId.value = data.candidates[0].kpId;
      }
      if (data.decision === "FAILED") {
        ElMessage.warning("未匹配到可靠知识点，请手动选择或改写题干");
      }
    } catch (error) {
      if (seq !== matchSeq) return;
      errorMsg.value = error instanceof Error ? error.message : "知识点映射失败";
    } finally {
      if (seq === matchSeq) matching.value = false;
    }
    return seq;
  };

  /** 用户在题干框手动输入 / 粘贴：视为完成人工核对，解除低置信禁止 */
  const onManualInput = () => {
    beginEdit();
    cancelUpload();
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

  onBeforeUnmount(resetInput);

  return {
    questionText, matching, selectedKpId, linkedQId, linkedQuestions, linkedLoading,
    candidates, otherCandidates, otherKpId, decision, shortText, waitForLink,
    parsing, originalPhoto, showOriginal, ocrError, ocrFollowUp, lowConfidence, reviewHints,
    needsReview, answerKeyDetected, locateHint, acknowledgeLowConfidence,
    handleUpload, onManualInput, analyze, resetInput, resetDiagnosis
  };
}
