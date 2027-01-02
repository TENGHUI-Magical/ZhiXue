<template>
  <div class="pager">
    <el-pagination
      :current-page="page"
      :page-size="LIST_PAGE_SIZE"
      :total="total"
      layout="total, prev, pager, next"
      @update:current-page="emit('update:page', $event)"
      @current-change="emit('change')"
    />
  </div>
</template>

<script setup lang="ts">
import { LIST_PAGE_SIZE } from "../composables/usePagedQuery";

defineProps<{ page: number; total: number }>();
const emit = defineEmits<{ "update:page": [page: number]; change: [] }>();
</script>

<style scoped>
.pager {
  display: flex;
  justify-content: flex-end;
  padding-top: 14px;
}
</style>
