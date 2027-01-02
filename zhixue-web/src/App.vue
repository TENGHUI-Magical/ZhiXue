<template>
  <el-config-provider :locale="zhCn">
    <router-view v-if="$route.path === '/login'" />

    <el-container v-else class="layout">
      <a class="skip-link" href="#main-content">跳到主要内容</a>
      <el-aside
        width="208px"
        class="aside"
        :class="{ 'is-collapsed': railCollapsed }"
        aria-label="主导航"
      >
        <div class="brand">
          <div class="brand-id">
            <BrandMark :size="32" />
            <span class="brand-text">智学领航</span>
          </div>
          <button
            v-if="!isTablet"
            type="button"
            class="side-toggle"
            :aria-label="railCollapsed ? '展开侧栏' : '收起侧栏'"
            :aria-expanded="!railCollapsed"
            :title="railCollapsed ? '展开侧栏' : '收起侧栏'"
            @click="toggleNav"
          >
            <PanelLeftOpen v-if="railCollapsed" :size="16" aria-hidden="true" />
            <PanelLeftClose v-else :size="16" aria-hidden="true" />
          </button>
        </div>
        <div class="menu-caption">{{ userRole === "TEACHER" ? "教学" : "学习" }}</div>
        <nav class="menu" aria-label="课程页面">
          <button
            v-for="item in menus"
            :key="item.path"
            type="button"
            class="menu-item"
            :aria-current="$route.path === item.path ? 'page' : undefined"
            @click="goPath(item.path)"
            :title="railCollapsed ? item.label : undefined"
            :aria-label="railCollapsed ? item.label : undefined"
          >
            <component :is="item.icon" class="menu-icon" :size="18" aria-hidden="true" />
            <span class="menu-label">{{ item.label }}</span>
          </button>
        </nav>
      </el-aside>

      <el-container class="content" direction="vertical">
        <el-header class="header">
          <div class="header-title">
            <BrandMark v-if="isMobile" :size="28" />
            {{ isMobile ? "智学领航" : "数据库系统概论" }}
          </div>
          <span class="user">
            <ThemeSwitcher />
            <AccountMenu :user="user" @profile="router.push('/profile')" @logout="logout" />
          </span>
        </el-header>
        <el-main class="main" id="main-content" tabindex="-1">
          <router-view />
        </el-main>
      </el-container>

      <!-- 仅手机使用底部导航 -->
      <nav v-if="isMobile" class="mobile-tabbar" aria-label="主导航">
        <button
          v-for="item in tabItems"
          :key="item.path"
          type="button"
          class="tab-item"
          :class="{ 'is-active': item.path ? route.path === item.path : moreOpen || moreItems.some(entry => entry.path === route.path) }"
          :aria-current="item.path && route.path === item.path ? 'page' : undefined"
          @click="onTabClick(item.path)"
        >
          <component :is="item.icon" :size="22" aria-hidden="true" />
          <span class="tab-label">{{ item.short }}</span>
        </button>
      </nav>

      <!-- 低频入口和主题设置放在“更多”中 -->
      <el-drawer
        v-model="moreOpen"
        direction="btt"
        size="auto"
        :with-header="false"
        class="glass-sheet more-sheet"
        append-to-body
      >
        <div class="sheet-grabber" aria-hidden="true"></div>
        <h3 class="sheet-title">更多</h3>
        <div class="more-grid">
          <button
            v-for="item in moreItems"
            :key="item.path"
            type="button"
            class="more-item"
            @click="goPath(item.path)"
          >
            <component :is="item.icon" :size="20" aria-hidden="true" />
            <span>{{ item.label }}</span>
          </button>
        </div>
        <div class="more-theme">
          <span class="more-theme-label">外观主题</span>
          <ThemeSwitcher />
        </div>
        <button type="button" class="more-item more-logout" @click="logout">退出登录</button>
      </el-drawer>
    </el-container>
  </el-config-provider>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { BookOpen, CalendarCheck, ClipboardCheck, Ellipsis, LayoutDashboard, Network, PanelLeftClose, PanelLeftOpen, Radar, Search, Stethoscope, User, Users } from "@lucide/vue";
import zhCn from "element-plus/es/locale/lang/zh-cn";
import type { MeUser } from "./types/me";
import { api } from "./api/request";
import AccountMenu from "./components/AccountMenu.vue";
import ThemeSwitcher from "./components/ThemeSwitcher.vue";
import BrandMark from "./components/BrandMark.vue";
import { useIsMobile, useIsTablet } from "./composables/useBreakpoint";
import {
  clearSession,
  getUser,
  hasSession,
  onSessionChange,
  saveUser
} from "./utils/authSession";

const router = useRouter();
const route = useRoute();
const user = ref<MeUser | null>(null);
const userRole = computed(() => user.value?.role || "");
/** 手机端“更多”底部 Sheet 开关；桌面/平板不渲染 TabBar */
const moreOpen = ref(false);
const isMobile = useIsMobile();
const isTablet = useIsTablet();
const NAV_STORAGE_KEY = "zhixue-nav-collapsed";
const readNavCollapsed = () => {
  try {
    return localStorage.getItem(NAV_STORAGE_KEY) === "1";
  } catch {
    return false;
  }
};
const navCollapsed = ref(readNavCollapsed());
/** 平板（768–1023）强制 72px 图标侧栏；桌面尊重用户收起偏好 */
const railCollapsed = computed(() => navCollapsed.value || isTablet.value);

const toggleNav = () => {
  navCollapsed.value = !navCollapsed.value;
  try {
    localStorage.setItem(NAV_STORAGE_KEY, navCollapsed.value ? "1" : "0");
  } catch {
    // 隐私模式下只对当前会话生效
  }
};

// 桌面和手机共用路径与图标，手机标签用短名称。
const studentTabs = [
  { path: "/today", label: "今日工作台", short: "今日", icon: LayoutDashboard },
  { path: "/diagnosis", label: "错题诊断", short: "诊断", icon: Stethoscope },
  { path: "/error-book", label: "我的错题本", short: "错题本", icon: BookOpen },
  { path: "/portrait", label: "学情画像", short: "画像", icon: Radar }
];
const studentTools = [
  { path: "/plan", label: "周计划与打卡", short: "周计划", icon: CalendarCheck },
  { path: "/knowledge-graph", label: "课程知识图谱", short: "知识图谱", icon: Network },
  { path: "/practice", label: "找题练习", short: "找题练习", icon: Search }
];
const teacherMenus = [
  { path: "/teacher", label: "教学概览", short: "概览", icon: LayoutDashboard },
  { path: "/teacher/reviews", label: "教师评阅", short: "评阅", icon: ClipboardCheck },
  { path: "/teacher/class", label: "班级学情", short: "班级", icon: Users }
];
const profile = { path: "/profile", label: "个人中心", short: "我的", icon: User };
const menus = computed(() => userRole.value === "TEACHER" ? teacherMenus : [...studentTabs, ...studentTools]);
const tabItems = computed(() => userRole.value === "TEACHER"
  ? [...teacherMenus, profile]
  : [...studentTabs, { path: "", short: "更多", icon: Ellipsis }]
);
const moreItems = [...studentTools.map(item => ({ ...item, label: item.short })), profile];

const onTabClick = (path: string) => {
  if (path) void router.push(path);
  else moreOpen.value = true;
};

const goPath = (path: string) => {
  moreOpen.value = false;
  void router.push(path);
};

/** /me 补到角色后，若当前页不属于该角色则纠正一次（清缓存后直接访问的场景） */
const enforceRoleRoute = (role: string) => {
  const roles = route.meta.roles as string[] | undefined;
  if (role && roles && !roles.includes(role)) {
    router.replace(role === "TEACHER" ? "/teacher" : "/today");
  }
};

/** 路由变化时刷新用户名；本地有 token 但缺 user 信息时回查 /api/auth/me */
const refreshUser = async () => {
  if (!hasSession()) {
    user.value = null;
    return;
  }
  const cached = getUser();
  // 角色缺失时不能直接信缓存，否则守卫无法分流
  if (cached?.role) {
    user.value = cached;
    // 路由解析完成后（App 首次挂载时 route 可能仍是 /）再校正角色落点
    enforceRoleRoute(cached.role);
    return;
  }
  try {
    const me = await api.get<MeUser>("/api/auth/me");
    saveUser(me);
    user.value = me;
    enforceRoleRoute(me.role);
  } catch {
    user.value = null;
  }
};

watch(() => route.path, refreshUser, { immediate: true });
/** 路由切换回到页首：`.main` 是常驻滚动容器，不重置会带着上一页的滚动位置进新页 */
watch(() => route.path, () => {
  document.getElementById("main-content")?.scrollTo({ top: 0 });
});

const logout = async () => {
  moreOpen.value = false;
  try {
    await api.post("/api/auth/logout");
  } catch {
    // 登出失败也要清本地态
  } finally {
    clearSession();
    user.value = null;
    await router.replace("/login");
  }
};

let stopSessionWatch: (() => void) | null = null;

onMounted(() => {
  // 刷新/直达时浏览器可能恢复上次滚动位置，首屏统一回到页首
  document.getElementById("main-content")?.scrollTo({ top: 0 });
  // 跨标签页登出：另一个标签页清掉 token 后，这里立即回到未登录态，避免继续显示旧身份
  stopSessionWatch = onSessionChange((loggedIn) => {
    if (loggedIn) {
      void refreshUser();
      return;
    }
    clearSession();
    user.value = null;
    void router.replace("/login");
  });
});
onBeforeUnmount(() => {
  stopSessionWatch?.();
});
</script>

<style scoped>
.layout {
  height: 100vh;
  height: 100dvh;
  background: var(--app-bg);
}
.skip-link {
  position: absolute;
  top: -48px;
  left: 12px;
  z-index: 100;
  min-height: 44px;
  display: inline-flex;
  align-items: center;
  padding: 13px 14px;
  border-radius: var(--app-radius-sm);
  background: var(--app-surface);
  color: var(--app-text);
  box-shadow: var(--app-shadow);
  font-size: var(--app-fs-sm);
  text-decoration: none;
}
.skip-link:focus {
  top: 12px;
  outline: 2px solid var(--app-primary);
  outline-offset: 2px;
}
.aside {
  background: var(--app-surface);
  border-right: 1px solid var(--app-border);
  padding: 14px 10px;
  overflow: hidden auto;
  transition: width 220ms var(--app-ease-standard),
    flex-basis 220ms var(--app-ease-standard), padding 220ms var(--app-ease-standard);
}
.aside.is-collapsed {
  width: 72px !important;
  flex: 0 0 72px !important;
  padding: 14px 8px !important;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 0 8px 22px;
}
.brand-id {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}
.side-toggle {
  width: 28px;
  height: 28px;
  flex: none;
  margin-left: auto;
  display: grid;
  place-items: center;
  padding: 0;
  border: 0;
  border-radius: var(--app-radius-sm);
  background: transparent;
  color: var(--app-text-secondary);
  cursor: pointer;
  transition: background-color var(--app-dur-fast) var(--app-ease-standard),
    border-color var(--app-dur-fast) var(--app-ease-standard),
    color var(--app-dur-fast) var(--app-ease-standard);
}
.side-toggle:hover {
  background: var(--app-surface);
  border-color: var(--app-border-strong);
  color: var(--app-text);
}
.side-toggle:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: 2px;
}
.side-toggle svg {
  display: block;
}
.brand-text {
  color: var(--app-text);
  font-size: var(--app-fs-lg);
  font-weight: 700;
  letter-spacing: -0.01em;
  white-space: nowrap;
}
.aside.is-collapsed .brand {
  flex-direction: column;
  gap: 8px;
  padding: 2px 0 14px;
}
.aside.is-collapsed .brand-text {
  display: none;
}
.aside.is-collapsed .side-toggle {
  margin-left: 0;
}
.menu-caption {
  padding: 2px 10px 8px;
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
  font-weight: 500;
  letter-spacing: 0.14em;
}
.menu {
  padding: 0 4px;
}
.menu-icon {
  margin-right: 10px;
  flex: none;
}
.menu-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.aside.is-collapsed .menu {
  padding: 0;
}
.aside.is-collapsed .menu-caption {
  display: none;
}
.aside.is-collapsed .menu-icon {
  margin-right: 0;
}
.aside.is-collapsed .menu-label {
  display: none;
}
.menu-item {
  display: flex;
  align-items: center;
  width: 100%;
  height: 44px;
  padding: 0 14px;
  margin: 2px 0;
  border: 0;
  border-radius: var(--app-radius-md);
  color: var(--app-text-secondary);
  background: transparent;
  font-family: inherit;
  font-size: var(--app-fs-md);
  font-weight: 500;
  cursor: pointer;
  transition: background-color var(--app-dur-fast) var(--app-ease-standard),
    color var(--app-dur-fast) var(--app-ease-standard);
}
.aside.is-collapsed .menu-item { justify-content: center; padding: 0; }
.menu-item:hover { color: var(--app-text); background: var(--app-surface-muted); }
.menu-item[aria-current] {
  color: var(--app-primary);
  font-weight: 600;
  background: var(--app-primary-soft);
}
.content {
  min-width: 0;
  overflow: hidden;
}
.header, .header-title, .user {
  display: flex;
  align-items: center;
  gap: 10px;
}
.header {
  justify-content: space-between;
  height: 56px;
  padding: 0 var(--gutter);
  border-bottom: 1px solid var(--app-border);
  background: var(--app-surface);
}
.header-title { font-size: var(--app-fs-md); font-weight: 600; }
.layout { --gutter: clamp(20px, 3vw, 44px); }
.main {
  padding: 24px var(--gutter) 36px;
  overflow-y: auto;
  /* 刷新数据和重绘图谱时保持滚动位置。 */
  overflow-anchor: none;
}
@media (min-width: 768px) and (max-height: 900px) {
  .main { padding-top: 16px; }
  .header { height: 52px; }
}

.mobile-tabbar {
  display: none;
  position: fixed;
  inset: auto 0 0;
  z-index: 90;
  padding: 5px 8px calc(5px + env(safe-area-inset-bottom, 0px));
  border-top: 1px solid var(--app-border);
  background: var(--app-surface);
}
.tab-item {
  flex: 1 1 0;
  min-width: 44px;
  min-height: 44px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  padding: 0;
  border: 0;
  border-radius: var(--app-radius-sm);
  background: transparent;
  color: var(--app-text-muted);
  font: inherit;
  font-size: var(--app-fs-xs);
  font-weight: 500;
  cursor: pointer;
  touch-action: manipulation;
  transition: background-color var(--app-dur-fast) var(--app-ease-standard),
    color var(--app-dur-fast) var(--app-ease-standard);
}
.tab-item.is-active {
  color: var(--app-primary);
  font-weight: 600;
}
.tab-item:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: 2px;
}
.tab-label {
  line-height: 1.1;
}

/* ---------- “更多”底部 Sheet：Grabber + 双列入口 + 外观主题 ---------- */
.more-sheet {
  max-height: 92dvh;
}
.more-sheet :deep(.el-drawer__body) {
  padding: 4px 16px 12px;
  overflow-y: auto;
}
.sheet-grabber {
  width: 36px;
  height: 4px;
  margin: 6px auto 10px;
  border-radius: var(--app-radius-full);
  background: color-mix(in srgb, var(--app-text) 22%, transparent);
}
.sheet-title {
  margin: 0 0 12px;
  color: var(--app-text);
  font-size: var(--app-fs-md);
  font-weight: 600;
}
.more-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}
.more-item {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 48px;
  padding: 0 14px;
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  background: var(--app-surface-muted);
  color: var(--app-text);
  font: inherit;
  font-size: var(--app-fs-sm);
  text-align: left;
  cursor: pointer;
  touch-action: manipulation;
}
.more-item:focus-visible {
  outline: 2px solid var(--app-primary);
  outline-offset: 2px;
}
.more-theme {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin: 12px 0;
  padding: 10px 14px;
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-md);
  background: var(--app-surface-muted);
}
.more-theme-label {
  color: var(--app-text-secondary);
  font-size: var(--app-fs-sm);
}
.more-logout {
  width: 100%;
  justify-content: center;
  color: var(--app-danger);
}

@media (max-width: 767px) {
  .aside {
    display: none;
  }
  .mobile-tabbar {
    display: flex;
    gap: 2px;
  }
  .header {
    padding: 0 12px;
  }
  /* 手机端外观主题收进“更多”Sheet，顶栏只保留标题与头像，避免 390px 挤压溢出 */
  .header :deep(.theme-seg) {
    display: none;
  }
  .user {
    gap: 6px;
  }
  .main {
    padding: 12px 12px calc(84px + env(safe-area-inset-bottom, 0px));
  }
}
</style>
