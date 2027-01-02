import { ref } from "vue";

/**
 * 每组独立展示的数据共用一个序号。过期查询的结果、异常和结束通知一并丢弃。
 * 多段读取在发起后续请求前用 current 检查时效。写操作仍须等待服务端回执。
 */
export function useLatestQuery(fallback: string, initiallyLoading = false) {
  const loading = ref(initiallyLoading);
  const error = ref("");
  let latest = 0;

  async function run<T>(
    query: (current: () => boolean) => Promise<T>,
    apply: (value: T) => void | Promise<void>,
    silent = false
  ) {
    const seq = ++latest;
    const current = () => seq === latest;
    if (!silent) loading.value = true;
    error.value = "";
    try {
      const value = await query(current);
      if (current()) await apply(value);
    } catch (e) {
      if (current()) error.value = (e as Error)?.message || fallback;
    } finally {
      if (current()) loading.value = false;
    }
  }

  /** 写操作已提供新快照，之前启动的读取即使稍后返回也不能覆盖它。 */
  function invalidate() {
    latest++;
    loading.value = false;
    error.value = "";
  }

  return { loading, error, run, invalidate };
}
