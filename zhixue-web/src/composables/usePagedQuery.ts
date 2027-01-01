import { useLatestQuery } from "./useLatestQuery.ts";
import { ref } from "vue";
import type { PageResult } from "../api/request";

export const LIST_PAGE_SIZE = 10;

type Page = { page: number; size: number };

/** 各列表独立持有请求序号。旧响应不能修改新页，也不能提前撤销加载提示。 */
export function usePagedQuery<T>(
  query: (params: Page) => Promise<PageResult<T>>,
  fallback: string,
  { backtrack = false } = {}
) {
  const page = ref(1);
  const records = ref<T[]>([]);
  const total = ref(0);
  const { loading, error, run } = useLatestQuery(fallback);

  function load(): Promise<void> {
    return run(() => query({ page: page.value, size: LIST_PAGE_SIZE }), result => {
      records.value = result.records ?? [];
      total.value = result.total ?? 0;
      // 多人评阅可能一次清空多页。按服务端总数直达末页，若总数滞后仍保证页码递减。
      if (backtrack && !records.value.length && page.value > 1) {
        const last = Math.max(1, Math.ceil(total.value / LIST_PAGE_SIZE));
        page.value = Math.min(page.value - 1, last);
        return load();
      }
    });
  }

  return { page, records, total, loading, error, load };
}
