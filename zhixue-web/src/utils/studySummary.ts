import type { Chapter } from "../api/course";
import type { StudyPlan } from "../api/plan";

export function remaining(plan?: StudyPlan | null) {
  return Math.max(0, (plan?.planCount ?? 0) - (plan?.doneCount ?? 0));
}

/** 调用方先限定统计周。首页额外回看的逾期题不参与本周完成率。 */
export function weekProgress(plans: StudyPlan[]) {
  const done = plans.reduce((sum, plan) => sum + (plan.doneCount ?? 0), 0);
  const total = plans.reduce((sum, plan) => sum + (plan.planCount ?? 0), 0);
  return { done, total, percent: total === 0 ? 0 : Math.round((done / total) * 100) };
}

/** 主键只用于关联，教材章号来自 chapterNo。 */
export function chapterIndex(chapters: Chapter[]) {
  const index = new Map<number, Chapter>();
  for (const chapter of chapters) {
    if (typeof chapter.chapterId === "number") index.set(chapter.chapterId, chapter);
  }
  return index;
}
