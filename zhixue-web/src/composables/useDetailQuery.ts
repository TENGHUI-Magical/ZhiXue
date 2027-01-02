import { useLatestQuery } from "./useLatestQuery.ts";
import { ref } from "vue";

/** 切换对象时清空详情。原对象翻页、重试保持已有数据，旧响应不能覆盖新结果。 */
export function useDetailQuery<Args extends unknown[], T>(
  query: (...args: Args) => Promise<T>, fallback: string, missing?: string
) {
  const drawerVisible = ref(false);
  const detail = ref<T | null>(null);
  const { loading: detailLoading, error: detailError, run } = useLatestQuery(fallback);

  function loadDetail(...args: Args) {
    return run(() => query(...args), data => {
      if (missing && !data) throw new Error(missing);
      detail.value = data;
    });
  }

  function openDetail(...args: Args) {
    detail.value = null;
    drawerVisible.value = true;
    return loadDetail(...args);
  }

  return { drawerVisible, detail, detailLoading, detailError, loadDetail, openDetail };
}
