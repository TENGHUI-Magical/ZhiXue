import { ref } from "vue";
import type { Recommendation } from "../api/diagnosis";

/** 每次打开都替换整组参数。到期复习和错题自练不能沿用上一题的推荐编号。 */
export function usePracticeDrawer() {
  const practiceVisible = ref(false);
  const practice = ref({ qId: "", kpId: "", recommendationId: null as number | null });

  function openPractice({ qId, recommendationId }: Pick<Recommendation, "qId" | "recommendationId">, kpId = "") {
    practice.value = { qId, kpId, recommendationId: recommendationId ?? null };
    practiceVisible.value = true;
  }

  return { practice, practiceVisible, openPractice };
}
