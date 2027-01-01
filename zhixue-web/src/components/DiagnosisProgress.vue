<template>
  <ol class="steps" aria-label="诊断进度" aria-live="polite">
    <li
      v-for="(step, index) in steps" :key="index"
      :class="{ done: index < stage }" :aria-current="index === stage ? 'step' : undefined"
    >
      <span><Check v-if="index < stage" :size="16" aria-hidden="true" /><template v-else>{{ index + 1 }}</template></span>
      {{ step }}
    </li>
  </ol>
</template>

<script setup lang="ts">
import { Check } from "@lucide/vue";

defineProps<{ steps: string[]; stage: number }>();
</script>

<style scoped>
.steps, .steps li {
  display: flex;
  align-items: center;
  gap: 10px;
}
.steps {
  margin: 0 0 var(--gap);
  padding: 16px var(--gap);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-lg);
  background: var(--app-glass);
  list-style: none;
  font-size: var(--app-fs-sm);
  color: var(--app-text-secondary);
}
.steps li:not(:last-child) { flex: 1; }
.steps li:not(:last-child)::after {
  content: "";
  height: 1px;
  flex: 1;
  margin: 0 10px;
  background: var(--app-border-strong);
}
.steps span {
  display: grid;
  place-items: center;
  border: 1px solid var(--app-border-strong);
  border-radius: 50%;
  width: 28px;
  height: 28px;
  font-weight: 600;
}
.steps [aria-current], .steps .done { color: var(--app-primary); font-weight: 600; }
.steps [aria-current] span { color: white; background: var(--app-primary-strong); border-color: transparent; }
.steps .done span { background: var(--app-primary-soft); border-color: transparent; }
@media (max-width: 767px) {
  .steps { justify-content: space-between; gap: 4px; padding: 12px 8px; font-size: var(--app-fs-xs); }
  .steps li { flex: 1; flex-direction: column; gap: 6px; white-space: nowrap; }
  .steps li:not(:last-child)::after { display: none; }
}
</style>
