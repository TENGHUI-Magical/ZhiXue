<template>
  <div class="brand-empty" role="status">
    <p class="be-desc">{{ description }}</p>
    <div v-if="$slots.default" class="be-action">
      <slot />
    </div>
  </div>
</template>

<script setup lang="ts">
withDefaults(
  defineProps<{
    description?: string;
  }>(),
  {
    description: "暂无数据"
  }
);
</script>

<style scoped>
.brand-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 18px 12px;
  text-align: center;
}
.be-desc {
  margin: 0;
  max-width: 420px;
  color: var(--app-text-muted);
  font-size: var(--app-fs-sm);
  line-height: 1.65;
}
.be-action {
  margin-top: 14px;
}
</style>
