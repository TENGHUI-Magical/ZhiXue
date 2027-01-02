import { ref } from "vue";

/** 下载层处理错误提示，页面只在文件保存成功后提示完成。 */
export function useCsvExport(download: () => Promise<void>, onSuccess: () => void) {
  const exporting = ref(false);
  async function onExport() {
    exporting.value = true;
    try {
      await download();
    } catch {
      return;
    } finally {
      exporting.value = false;
    }
    onSuccess();
  }
  return { exporting, onExport };
}
