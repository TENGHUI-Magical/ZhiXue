<template>
  <img
    v-if="tone === 'solid'"
    class="brand-mark"
    :width="size"
    :height="size"
    src="/favicon.svg#day"
    :alt="label"
  />
  <span
    v-else
    class="brand-mark single"
    :style="{ width: size + 'px', height: size + 'px' }"
    :class="{ outline: tone === 'outline' }"
    :role="label ? 'img' : undefined"
    :aria-label="label || undefined"
    :aria-hidden="label ? undefined : 'true'"
  />
</template>

<script setup lang="ts">
withDefaults(defineProps<{
  size?: number;
  tone?: "solid" | "outline" | "mono";
  label?: string;
}>(), { size: 36, tone: "solid", label: "" });
</script>

<style scoped>
.brand-mark {
  display: block;
  flex: none;
}
html[data-theme="glass-dark"] img.brand-mark {
  content: url("/favicon.svg#night");
}
.single {
  background: currentColor;
  mask: url("/favicon.svg") center / contain no-repeat;
}
.outline { color: var(--app-primary); }
</style>
