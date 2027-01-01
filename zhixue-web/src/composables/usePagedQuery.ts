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
      // 评阅完成后末页可能变空，此时分页器也会随空状态消失。
      if (backtrack && !records.value.length && page.value > 1) {
        page.value--;
        return load();
      }
    });
  }

  return { page, records, total, loading, error, load };
}
