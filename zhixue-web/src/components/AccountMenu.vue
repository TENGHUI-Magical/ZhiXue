<template>
  <div ref="userRoot" class="user-switch">
    <button
      ref="userTrigger"
      type="button"
      class="user-trigger"
      aria-label="打开用户菜单"
      :aria-expanded="userMenuOpen"
      aria-haspopup="menu"
      @click="userMenuOpen ? closeMenu() : openMenu()"
      @keydown.down.prevent="openMenu()"
      @keydown.up.prevent="openMenu(-1)"
    >
      <span class="avatar" aria-hidden="true">{{ avatarText }}</span>
      <span class="user-meta">
        <b>{{ userName }}</b>
        <small>{{ roleLabel }}</small>
      </span>
      <svg class="caret" viewBox="0 0 24 24" width="14" height="14" aria-hidden="true">
        <path d="m6 9 6 6 6-6" fill="none" stroke="currentColor" stroke-width="2"
              stroke-linecap="round" stroke-linejoin="round" />
      </svg>
    </button>
    <div
      v-if="userMenuOpen"
      class="user-menu"
      role="menu"
      aria-label="账号菜单"
      @keydown="onUserMenuKeydown"
    >
      <div class="user-menu-head" role="presentation">
        <strong>{{ userName }}</strong>
        <span>{{ roleLabel }}<template v-if="user?.username"> · {{ user.username }}</template></span>
      </div>
      <button type="button" role="menuitem" tabindex="-1" class="user-menu-item" @click="closeMenu(); emit('profile')">
        个人中心
      </button>
      <button type="button" role="menuitem" tabindex="-1" class="user-menu-item danger" @click="closeMenu(); emit('logout')">
        退出登录
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import type { MeUser } from "../types/me";

const props = defineProps<{ user: MeUser | null }>();
const emit = defineEmits<{ profile: []; logout: [] }>();
const route = useRoute();
const userName = computed(() => props.user ? props.user.realName || props.user.username : "未登录");
const roleLabel = computed(() => {
  if (props.user?.role === "TEACHER") return "教师";
  if (props.user?.role === "STUDENT") return "学生";
  return "访客";
});
const avatarText = computed(() => (userName.value || "访").slice(0, 1));
const userMenuOpen = ref(false);
const userRoot = ref<HTMLElement | null>(null);
const userTrigger = ref<HTMLButtonElement | null>(null);

const menuItems = () =>
  Array.from(userRoot.value?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? []);

function focusItem(index: number, items = menuItems()) {
  if (items.length) items[(index + items.length) % items.length].focus();
}

function openMenu(index = 0) {
  userMenuOpen.value = true;
  void nextTick(() => focusItem(index));
}

function closeMenu() {
  userMenuOpen.value = false;
}

function onUserMenuKeydown(event: KeyboardEvent) {
  // Tab 交还浏览器处理。Esc 关闭后把焦点还给触发按钮。
  if (event.key === "Tab") return closeMenu();
  if (event.key === "Escape") {
    event.preventDefault();
    return escapeMenu(event);
  }
  const items = menuItems();
  const index = items.indexOf(document.activeElement as HTMLButtonElement);
  let target: number;
  switch (event.key) {
    case "ArrowDown": target = index + 1; break;
    case "ArrowUp": target = index - 1; break;
    case "Home": target = 0; break;
    case "End": target = -1; break;
    default: return;
  }
  event.preventDefault();
  focusItem(target, items);
}

function escapeMenu(event: KeyboardEvent) {
  if (event.key !== "Escape" || !userMenuOpen.value) return;
  closeMenu();
  userTrigger.value?.focus();
}

function onDocClick(event: MouseEvent) {
  if (userRoot.value && !userRoot.value.contains(event.target as Node)) closeMenu();
}

watch(() => route.path, closeMenu);
onMounted(() => {
  document.addEventListener("click", onDocClick);
  document.addEventListener("keydown", escapeMenu);
});
onBeforeUnmount(() => {
  document.removeEventListener("click", onDocClick);
  document.removeEventListener("keydown", escapeMenu);
});
</script>

<style scoped>
.user-switch {
  position: relative;
}
.user-trigger {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 36px;
  padding: 0 8px 0 4px;
  border: 1px solid transparent;
  border-radius: var(--app-radius-full);
  background: transparent;
  color: var(--app-text);
  font: inherit;
  cursor: pointer;
  transition: background-color var(--app-dur-fast) var(--app-ease-standard),
    border-color var(--app-dur-fast) var(--app-ease-standard);
}
.user-trigger:hover,
.user-trigger[aria-expanded="true"] {
  border-color: var(--app-border);
  background: var(--app-surface);
}
.user-trigger:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: 2px;
}
.avatar {
  width: 28px;
  height: 28px;
  flex: none;
  border-radius: 50%;
  display: grid;
  place-items: center;
  color: #fff;
  /* 浅色主题顶色标 78% white 时白字仅约 3.5:1：深色描边 + 暗晕保证字母在整段渐变上 ≥4.5:1，
     不改令牌色值 / color-mix 比例；深色主题底色已压深，白字本身达标，下面撤销描边。 */
  -webkit-text-stroke: 0.6px color-mix(in srgb, var(--app-primary-strong) 70%, black);
  text-shadow: 0 0 1px color-mix(in srgb, var(--app-primary-strong) 70%, black);
  font-size: var(--app-fs-sm);
  font-weight: 600;
  background: linear-gradient(
    160deg,
    color-mix(in srgb, var(--app-primary) 78%, white),
    var(--app-primary-strong)
  );
  box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.32);
}
/* 深色主题下压深头像底色，保证白色首字母 ≥4.5:1（原 78% white 叠加仅约 1.4:1） */
html[data-theme="glass-dark"] .avatar {
  background: linear-gradient(
    160deg,
    var(--app-primary-strong),
    color-mix(in srgb, var(--app-primary-strong) 78%, black)
  );
  -webkit-text-stroke: 0;
  text-shadow: none;
}
.user-meta {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  line-height: 1.2;
  min-width: 0;
}
.user-meta b {
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: var(--app-fs-sm);
  font-weight: 600;
}
.user-meta small {
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
}
.caret {
  flex: none;
  opacity: 0.6;
}
.user-menu {
  position: absolute;
  top: calc(100% + 6px);
  right: 0;
  z-index: 30;
  display: flex;
  flex-direction: column;
  min-width: 200px;
  padding: 6px;
  background: var(--app-surface);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  box-shadow: var(--app-shadow-lg);
}
.user-menu-head {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 8px 10px 10px;
  border-bottom: 1px solid var(--app-divider);
  margin-bottom: 4px;
}
.user-menu-head strong {
  font-size: var(--app-fs-sm);
  font-weight: 600;
  color: var(--app-text);
}
.user-menu-head span {
  font-size: var(--app-fs-xs);
  color: var(--app-text-muted);
}
.user-menu-item {
  padding: 8px 10px;
  border: none;
  border-radius: var(--app-radius-sm);
  background: transparent;
  color: var(--app-text);
  font: inherit;
  font-size: var(--app-fs-sm);
  text-align: left;
  cursor: pointer;
}
.user-menu-item:hover {
  background: var(--app-surface-muted);
}
.user-menu-item.danger {
  color: var(--app-danger);
}
.user-menu-item:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: -2px;
}
/* 触控目标：粗指针设备（平板横屏、手机横屏）也要 ≥44px，不能只判宽度 */
@media (max-width: 768px), (pointer: coarse) {
  .user-trigger {
    min-width: 44px;
    height: 44px;
  }
}

@media (max-width: 767px) {
  .user-meta,
  .caret {
    display: none;
  }
  .user-trigger {
    padding: 0 2px;
  }
}
</style>
