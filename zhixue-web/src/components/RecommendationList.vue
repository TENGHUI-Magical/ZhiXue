<template>
  <ul class="recommendations">
    <li v-for="item in items" :key="item.qId + '-' + item.layer" class="rec-card">
      <div class="question">
        <div class="rec-meta">
          <strong>{{ layerLabel(item.layer) }}</strong>
          <span v-if="item.difficulty != null">难度 {{ item.difficulty }}</span>
          <span>{{ item.qId }}</span>
        </div>
        <p>{{ item.questionText }}</p>
        <span v-if="item.reason" class="reason">{{ item.reason }}</span>
      </div>
      <el-button size="small" @click="emit('practice', item)">开始练习</el-button>
    </li>
  </ul>
</template>

<script setup lang="ts">
import type { Recommendation } from "../api/diagnosis";
import { layerLabel } from "../utils/format";

defineProps<{ items: Recommendation[] }>();
// 传回原始推荐对象，保留采用记录所需的推荐编号。
const emit = defineEmits<{ practice: [item: Recommendation] }>();
</script>

<style scoped>
.recommendations { padding: 0; margin: 0; list-style: none; }
.rec-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 0;
}
.rec-card + .rec-card { border-top: 1px solid var(--app-divider); }
.rec-card:first-child { padding-top: 0; }
.rec-card:last-child { padding-bottom: 0; }
.question { min-width: 0; overflow-wrap: anywhere; }
.rec-meta, .reason { color: var(--app-text-muted); font-size: var(--app-fs-xs); }
.rec-meta { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 12px; }
.rec-meta strong { color: var(--app-text-secondary); font-size: var(--app-fs-sm); }
p {
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
  margin: 4px 0;
  font-size: var(--app-fs-md);
  line-height: 1.55;
}
@media (max-width: 480px) {
  .rec-card { align-items: flex-start; flex-direction: column; gap: 6px; }
  .rec-card :deep(.el-button) { align-self: flex-end; }
}
</style>
