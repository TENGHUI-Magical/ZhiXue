import { ref } from "vue";
import type { OcrTask } from "../api/diagnosis";

/** 与后端 zhixue.ocr.max-image-bytes 对齐，拖入文件也要检查。 */
const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;

/** 只管理单张图片的生命周期，不参与题目确认。换图后旧上传、查询和自动匹配都失效。 */
export function useOcrTask(
  send: (file: File) => Promise<{ taskId: string }>,
  query: (id: string) => Promise<OcrTask>,
  accept: (task: OcrTask, text: string) => Promise<void>
) {
  const parsing = ref(false);
  const ocrError = ref("");
  const originalPhoto = ref("");
  let timer: number | null = null;
  let generation = 0;

  function finish(error = "") {
    if (timer !== null) window.clearInterval(timer);
    timer = null;
    parsing.value = false;
    ocrError.value = error;
  }

  function cancelUpload() {
    generation++;
    if (parsing.value) finish();
  }

  function resetUpload() {
    cancelUpload();
    ocrError.value = "";
    if (originalPhoto.value) URL.revokeObjectURL(originalPhoto.value);
    originalPhoto.value = "";
  }

  function poll(taskId: string, seq: number, replacement?: File) {
    let attempts = 0;
    let busy = false;
    timer = window.setInterval(async () => {
      if (seq !== generation || busy) return;
      if (++attempts > 30) return finish("识别超时，请手动录入题干");
      busy = true;
      try {
        const task = await query(taskId);
        if (seq !== generation) return;
        if (task.status === "FAILED") finish(task.errorMessage || "OCR 识别失败，请手动录入题干");
        if (task.status === "SUCCESS") {
          // 新图返回有效题干时才替换原图，失败或空结果仍可核对原题。
          const text = task.fields?.stem || task.fields?.rawText || "";
          if (replacement && text) {
            URL.revokeObjectURL(originalPhoto.value);
            originalPhoto.value = URL.createObjectURL(replacement);
          }
          finish();
          await accept(task, text);
        }
      } catch {
        if (seq === generation) finish("识别状态查询失败，请手动录入题干");
      } finally {
        busy = false;
      }
    }, 2000);
  }

  async function upload(file: File) {
    cancelUpload();
    ocrError.value = "";
    const seq = generation;
    if (file.size > MAX_UPLOAD_BYTES) return finish("图片超过 5MB 上限，请压缩后重试");
    if (file.type && file.type !== "image/jpeg" && file.type !== "image/png") return finish("仅支持 JPG/PNG 图片");
    const replacement = originalPhoto.value ? file : undefined;
    if (!replacement) originalPhoto.value = URL.createObjectURL(file);
    parsing.value = true;
    try {
      const data = await send(file);
      if (seq === generation) poll(data.taskId, seq, replacement);
    } catch {
      if (seq === generation) finish("上传失败，请手动录入题干");
    }
  }

  return { parsing, ocrError, originalPhoto, upload, resetUpload, cancelUpload };
}
