import { ref } from "vue";

/** 切换对象时清空详情。原对象翻页、重试保持已有数据，旧响应不能覆盖新结果。 */
export function useDetailQuery<Args extends unknown[], T>(
  query: (...args: Args) => Promise<T>, fallback: string, missing?: string
) {
  const drawerVisible = ref(false);
  const detail = ref<T | null>(null);
  const detailLoading = ref(false);
  const detailError = ref("");
  let latest = 0;

  async function loadDetail(...args: Args) {
    const seq = ++latest;
    detailLoading.value = true;
    detailError.value = "";
    try {
      const data = await query(...args);
      if (seq !== latest) return;
      if (missing && !data) throw new Error(missing);
      detail.value = data;
    } catch (e) {
      if (seq === latest) detailError.value = (e as Error)?.message || fallback;
    } finally {
      if (seq === latest) detailLoading.value = false;
    }
  }

  function openDetail(...args: Args) {
    detail.value = null;
    drawerVisible.value = true;
    return loadDetail(...args);
  }

  return { drawerVisible, detail, detailLoading, detailError, loadDetail, openDetail };
}
