/** 练习、打卡和错题变更只广播信号，由订阅页按需重新读取。 */
import { onScopeDispose } from "vue";

export type StudyChangeType = "practice" | "checkin" | "plan" | "error-record";

export interface StudyChange {
  type: StudyChangeType;
  /** 本次涉及的知识点：页面可据此做局部高亮或只刷新相关区块 */
  kpId?: string;
  /** 本次作答结果（仅 practice/checkin） */
  isCorrect?: boolean;
}

const subscribers = new Set<(change: StudyChange) => void>();

/** 写操作成功后调用（练习提交、打卡、生成计划、确认错题） */
export const notifyStudyDataChanged = (change: StudyChange): void => {
  // 每次通知保留自己的事件。派发前已卸载的组件和刚订阅的组件都不接收旧事件。
  const snapshot = [...subscribers];
  queueMicrotask(() => {
    for (const handler of snapshot) {
      if (subscribers.has(handler)) handler(change);
    }
  });
};

/**
 * 在组件内订阅学习数据变更；组件卸载时自动停止。
 * handler 里通常只做一次轻量重拉（列表/画像），不要在这里做写操作。
 */
export const useStudyDataRefresh = (handler: (change: StudyChange) => void): void => {
  subscribers.add(handler);
  onScopeDispose(() => {
    subscribers.delete(handler);
  });
};
