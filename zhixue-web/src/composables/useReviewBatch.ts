import { ref } from "vue";
import { ElMessage, ElMessageBox, type TableInstance } from "element-plus";
import { ApiError } from "../api/request";
import { describeError } from "../api/errors";
import { submitReview, type ReviewItem } from "../api/review";
import { reportError } from "../utils/telemetry";

export const completeEvidence = (row?: ReviewItem | null) =>
  !!row?.content?.trim() && !!row.questionText?.trim() && !!row.correctAnswer?.trim();

export const actionLabel = (action: BatchAction) => action === "PASS" ? "通过" : "退回";

export async function confirmReview(message: string, title: string) {
  try {
    await ElMessageBox.confirm(message, title, {
      confirmButtonText: "确认提交", cancelButtonText: "再检查一下", type: "warning"
    });
    return true;
  } catch {
    return false;
  }
}

type BatchAction = "PASS" | "RETURN";
/** 批量通过没有逐条打分入口，统一记 5 分并在确认文案里说明 */
const BATCH_SCORE = 5;
const BATCH_COMMENT_MAX = 200;

/** 收集共同评语；取消返回 null，方便和“提交失败”区分 */
const askBatchComment = async (action: BatchAction, count: number): Promise<string | null> => {
  try {
    const { value } = await ElMessageBox.prompt(
      `这 ${count} 条讲解会共用一条评语，学生会在评阅结果里看到。`,
      `批量${actionLabel(action)} · 填写共同评语`,
      {
        confirmButtonText: "下一步",
        cancelButtonText: "取消",
        inputType: "textarea",
        inputPlaceholder: "例如：讲解准确，证据充分。",
        inputValidator: (val: string) => {
          const text = (val ?? "").trim();
          if (!text) return "请先填写共同评语";
          if (text.length > BATCH_COMMENT_MAX) return `评语不能超过 ${BATCH_COMMENT_MAX} 字`;
          return true;
        }
      }
    );
    return value.trim();
  } catch {
    return null;
  }
};

export function useReviewBatch(load: () => Promise<void>) {
  /** 批量评阅：仅桌面表格可勾选，已评阅行由 selectable 排除 */
  const tableRef = ref<TableInstance>();
  const selectedRows = ref<ReviewItem[]>([]);
  const batchRunning = ref(false);
  const batchProgress = ref("");

  const onSelectionChange = (rows: ReviewItem[]) => {
    selectedRows.value = rows;
  };

  /** 已评阅的行不参与批量，也避免“重新提交”触发 40900 */
  const canSelectRow = (row: ReviewItem) =>
    row.reviewStatus === "PENDING" && !row.reviewResult && typeof row.logPk === "number";

  const clearSelection = () => {
    tableRef.value?.clearSelection();
    selectedRows.value = [];
  };

  /** 批量评阅：无批量端点，只能逐条串行提交 */
  const runBatch = async (action: BatchAction) => {
    if (batchRunning.value) return;
    const rows = selectedRows.value.filter(
      (row): row is ReviewItem & { logPk: number } => typeof row.logPk === "number"
    );
    if (!rows.length) {
      ElMessage.warning("请先勾选待评阅的讲解");
      return;
    }
    // 逐条评阅里“证据不全不能通过”，批量同样不能绕过
    if (action === "PASS") {
      const incomplete = rows.filter(row => !completeEvidence(row));
      if (incomplete.length) {
        ElMessage.warning(
          `所选 ${rows.length} 条中有 ${incomplete.length} 条缺少题干、参考答案或讲解正文，不能批量通过；请改用「批量退回」，或单条打开评阅说明原因。`
        );
        return;
      }
    }
    const sharedComment = await askBatchComment(action, selectedRows.value.length);
    if (sharedComment == null) return;
    const confirmed = await confirmReview(
      action === "PASS"
        ? `将逐条提交 ${rows.length} 条「通过」。批量通过统一记 ${BATCH_SCORE} 分，可在单条评阅中调整；通过后学生立即可见结果，提交后不能修改或撤销。`
        : `将逐条提交 ${rows.length} 条「退回」。退回后学生需重新生成讲解；提交后不能修改或撤销。`,
      `确认批量${actionLabel(action)}？`
    );
    if (!confirmed) return;

    let ok = 0;
    let skipped = 0;
    let failed = 0;
    const failureSamples: string[] = [];
    batchRunning.value = true;
    try {
      for (const [index, row] of rows.entries()) {
        batchProgress.value = `正在提交 ${index + 1}/${rows.length}`;
        try {
          await submitReview(row.logPk, {
            score: BATCH_SCORE,
            comment: sharedComment,
            result: action
          });
          ok += 1;
        } catch (e) {
          if (e instanceof ApiError && e.code === 40900) {
            // 已被他人评阅：请求层已统一提示，这里只计数，不重复刷屏
            skipped += 1;
            continue;
          }
          failed += 1;
          reportError(e, "teacher-reviews.batch");
          if (failureSamples.length < 3) {
            failureSamples.push(`${row.userName || "学生"}：${describeError(e, "提交失败")}`);
          }
        }
      }
    } finally {
      batchRunning.value = false;
      batchProgress.value = "";
    }
    const summary = `成功 ${ok} 条，跳过 ${skipped} 条，失败 ${failed} 条`;
    ElMessage.success(failureSamples.length ? `${summary}；失败原因：${failureSamples.join("；")}` : summary);
    await load();
    clearSelection();
  };

  return { tableRef, selectedRows, batchRunning, batchProgress, onSelectionChange, canSelectRow, clearSelection, runBatch };
}
