import type { Recommendation } from "../api/diagnosis";
import type { WeakestKp } from "../api/portrait";
import type { DueReviewItem } from "../api/plan";

/** 首页结论和按钮遵循同一优先级。到期复习独立于推荐，不写推荐采纳。 */
export function todayAdvice(
  reviews: DueReviewItem[], overdue: number, weak: WeakestKp | null,
  left: number, hasError: boolean, recommendations: Recommendation[]
) {
  if (reviews.length) {
    return { title: `今天先复习 ${reviews.length} 个知识点`, label: `先复习（${reviews.length} 项）`, due: reviews[0] };
  }
  if (overdue > 0) {
    return { title: `先补上逾期的 ${overdue} 道计划题`, label: `继续计划（${overdue} 题）`, to: "/plan" };
  }
  if (weak) {
    const title = `最该补的是「${weak.name || weak.kpId}」`;
    const rec = recommendations.find(item => item.layer === "CONSOLIDATE");
    return rec
      ? { title, label: "开始练习", rec }
      : { title, label: "查看薄弱知识点", to: "/knowledge-graph?kpId=" + encodeURIComponent(weak.kpId ?? "") };
  }
  if (left > 0) {
    return { title: `今天还有 ${left} 道计划题`, label: `完成今日 ${left} 题`, to: "/plan" };
  }
  if (hasError) {
    return { title: "再练一次最近的错题", label: "去练这道错题", to: "/error-book?status=CONFIRMED" };
  }
  return { title: "今天没有紧急任务，保持节奏就好" };
}
