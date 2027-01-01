import { computed, nextTick, ref, type Ref } from "vue";
import type { SourceRef } from "../api/diagnosis";

const sourceKey = (source: SourceRef) =>
  `${source.kpId}|${source.textbookPage ?? ""}|${source.title ?? ""}`;

/** 只管理当前讲解的展示。请求序号、取消与错题确认由工作台掌握。 */
export function useExplainStream(errorMsg: Ref<string>, onDone: (id: string) => void) {
  const explainText = ref("");
  const explainBox = ref<HTMLElement | null>(null);
  const sources = ref<SourceRef[]>([]);
  const degraded = ref(false);
  const degradeLevel = ref("");
  const blocked = ref(false);
  const explainId = ref("");
  /** 仅收到 SSE done 才置 true：用户主动停止/中断不显示“已完成” */
  const completed = ref(false);
  let ended = false;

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

  const clearContent = () => {
    explainText.value = "";
    sources.value = [];
    explainId.value = "";
  };

  const resetStream = () => {
    ended = false;
    clearContent();
    degraded.value = false;
    degradeLevel.value = "";
    blocked.value = false;
    completed.value = false;
    errorMsg.value = "";
  };

  /** SSE 事件分发：delta/source/degraded/done/error（error 含 60004 合规拦截） */
  const handleFrame = (event: string, payload: Record<string, unknown>) => {
    // 同一个网络包可能含多帧。终态后忽略迟到帧，避免再次显示被拦截的内容或重复请求评阅。
    if (ended) return;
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
        ended = true;
        completed.value = true;
        explainId.value = String(payload.explainId ?? explainId.value);

        onDone(explainId.value);
        break;
      case "error":
        ended = true;
        // 契约 §2：60004 展示学术诚信提示，不展示讲解正文
        if (Number(payload.code) === 60004) {
          blocked.value = true;
          clearContent();
        }
        explainId.value = "";
        errorMsg.value = String(payload.message ?? "讲解失败");
        break;
      default:
        // `: heartbeat` 注释帧在无 data 时已被跳过
        break;
    }
  };

  return {
    explainText, explainBox, sources, sourceKey, degraded, degradeLevel, degradeLabel,
    degradeTip, blocked, explainId, completed, handleFrame, clearContent, resetStream
  };
}
