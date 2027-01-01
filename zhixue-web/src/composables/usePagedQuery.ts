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
  const loading = ref(false);
  const error = ref("");
  let latest = 0;

  async function load(): Promise<void> {
    const seq = ++latest;
    loading.value = true;
    error.value = "";
    try {
      const result = await query({ page: page.value, size: LIST_PAGE_SIZE });
      if (seq !== latest) return;
      records.value = result.records ?? [];
      total.value = result.total ?? 0;
      // 评阅完成后末页可能变空，此时分页器也会随空状态消失。
      if (backtrack && !records.value.length && page.value > 1) {
        page.value--;
        await load();
      }
    } catch (e) {
      if (seq === latest) error.value = (e as Error)?.message || fallback;
    } finally {
      if (seq === latest) loading.value = false;
    }
  }

  return { page, records, total, loading, error, load };
}
