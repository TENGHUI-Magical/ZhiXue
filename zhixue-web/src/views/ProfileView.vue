<template>
  <div class="page">
    <div class="page-head"><h2>个人中心</h2></div>
    <PageState :loading="loading" :error="error" :empty="false" @retry="load">
      <div class="profile-grid">
        <el-card shadow="never">
          <div class="identity">
            <h3>{{ profile.realName || profile.username || "未登录" }}</h3>
            <span>{{ roleLabel }} · 已登录</span>
          </div>
          <dl class="account">
            <div><dt>账号</dt><dd>{{ profile.username || "—" }}</dd></div>
            <div><dt>用户编号</dt><dd>{{ profile.userId ?? "—" }}</dd></div>
          </dl>
          <p>重置密码或更改身份请联系课程管理员。使用公共设备后请及时退出。</p>
          <div class="identity-actions">
            <el-button type="primary" @click="goHome">进入工作台</el-button>
            <el-button @click="logout">退出登录</el-button>
          </div>
        </el-card>

        <el-card v-if="isStudent" class="learning-card" shadow="never">
          <div class="card-head">
            <h3>学习概览</h3>
            <span class="card-sub">{{ portrait?.statDate }}</span>
          </div>
          <el-alert v-if="portraitError" type="warning" :title="portraitError" :closable="false" show-icon />
          <template v-else>
            <p>{{ learningTitle }}</p>
            <dl v-if="portrait" class="learning-stats">
              <div><dt>练习次数</dt><dd>{{ portrait.totalPractice ?? 0 }}</dd></div>
              <div><dt>整体掌握度</dt><dd>{{ masteryText }}</dd></div>
              <div><dt>已确认错题</dt><dd>{{ portrait.totalError ?? 0 }}</dd></div>
            </dl>
          </template>
          <div class="learning-actions">
            <el-button link type="primary" @click="router.push('/portrait')">查看画像</el-button>
            <el-button link type="primary" @click="router.push('/plan')">去周计划</el-button>
          </div>
        </el-card>

        <el-card class="appearance-card" shadow="never">
          <h3>外观</h3>
          <ThemeSwitcher labelled />
        </el-card>

        <el-card class="quick-card" shadow="never">
          <h3>快捷入口</h3>
          <div class="quick-links">
            <el-button v-for="link in shortcuts" :key="link.path" @click="router.push(link.path)">
              {{ link.label }}
            </el-button>
          </div>
        </el-card>
      </div>
    </PageState>
  </div>
</template>

<script setup lang="ts">
import { useLatestQuery } from "../composables/useLatestQuery";
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import PageState from "../components/PageState.vue";
import ThemeSwitcher from "../components/ThemeSwitcher.vue";
import { api } from "../api/request";
import { clearSession, getUser, saveUser } from "../utils/authSession";
import { getPortrait, type Portrait } from "../api/portrait";
import { reportError } from "../utils/telemetry";
import { pct } from "../utils/format";
import type { MeUser } from "../types/me";

const router = useRouter();
const { loading, error, run } = useLatestQuery("账号信息加载失败");
const portraitError = ref("");
const profile = ref<MeUser>({ userId: 0, username: "", realName: "", role: "" });
const portrait = ref<Portrait | null>(null);

const isStudent = computed(() => profile.value.role === "STUDENT");
const overallMastery = computed(() => {
  const values = Object.values(portrait.value?.dimensionScores ?? {}).filter(
    (value): value is number => typeof value === "number"
  );
  if (!values.length) return null;
  return values.reduce((sum, value) => sum + value, 0) / values.length;
});
const masteryText = computed(() => pct(overallMastery.value));
const weakest = computed(() => portrait.value?.weakestKps?.[0] ?? null);
const learningTitle = computed(() => {
  const name = weakest.value?.name || weakest.value?.kpId;
  if (name) return "建议复习「" + name + "」";
  return portrait.value ? "练习记录还不足以判断薄弱点。" : "完成第一次练习后，在这里查看学习情况。";
});
const shortcuts = computed(() => profile.value.role === "TEACHER" ? [
  { path: "/teacher", label: "教学概览" },
  { path: "/teacher/reviews", label: "教师评阅" },
  { path: "/teacher/class", label: "班级学情" }
] : [
  { path: "/today", label: "今日工作台" },
  { path: "/portrait", label: "学情画像" },
  { path: "/plan", label: "周计划" }
]);
const roleLabel = computed(() => {
  if (profile.value.role === "TEACHER") return "教师";
  if (profile.value.role === "STUDENT") return "学生";
  return "未分配";
});

const cacheProfile = () => {
  const cached = getUser();
  // 缓存同时给 userId/username/realName/role，缺字段的旧缓存不直接渲染
  if (cached && cached.role && cached.userId) profile.value = cached as MeUser;
};

const load = () => {
  portraitError.value = "";
  return run(async current => {
    const me = await api.get<MeUser>("/api/auth/me", undefined, { silent: true });
    if (!current()) return null;
    profile.value = me;
    saveUser(me);
    // 画像不可用时账号仍可操作，错误只显示在概览卡内。
    if (me.role !== "STUDENT") return null;
    return getPortrait({ silent: true }).catch(e => {
      if (current()) {
        reportError(e, "profile.loadPortrait");
        portraitError.value = (e as Error).message || "学习概览加载失败，可稍后重试";
      }
      return null;
    });
  }, data => { portrait.value = data; });
};

const goHome = () => {
  router.push(profile.value.role === "TEACHER" ? "/teacher" : "/today");
};

const logout = async () => {
  try {
    await api.post("/api/auth/logout");
  } catch {
    // 登出失败也要清本地态
  } finally {
    clearSession();
    await router.replace("/login");
  }
};

onMounted(() => {
  cacheProfile();
  load();
});
</script>

<style scoped>
.page { max-width: 960px; }
.profile-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}
.profile-grid :deep(.el-card__body) {
  display: flex;
  flex-direction: column;
  gap: 16px;
  height: 100%;
}
.identity, .account, .learning-stats, .quick-links, .learning-actions {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
h3, p, dl, dd { margin: 0; }
h3 { font-size: var(--app-fs-lg); overflow-wrap: anywhere; }
dt, .identity span, p {
  color: var(--app-text-secondary);
  font-size: var(--app-fs-sm);
  line-height: 1.6;
}
.account, .learning-stats { justify-content: space-between; }
.account > div { min-width: 0; }
dd { margin-top: 4px; overflow-wrap: anywhere; }
.learning-stats dd { font-size: var(--app-fs-lg); font-weight: 600; }
.identity-actions, .learning-actions { margin-top: auto; }
.quick-links { gap: 8px; }
.quick-links :deep(.el-button), .learning-actions :deep(.el-button) { margin: 0; }
@media (max-width: 820px) {
  .profile-grid { grid-template-columns: 1fr; }
  .learning-stats { gap: 8px; }
}
</style>
