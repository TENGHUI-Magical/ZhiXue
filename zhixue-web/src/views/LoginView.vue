<template>
  <div class="login-page">
    <main class="login-shell">
      <div class="login-brand">
        <BrandMark :size="36" />
        <h1>智学领航</h1>
      </div>
      <el-card class="login-card" shadow="never">
        <h2>登录课程账号</h2>
        <p class="course">数据库系统概论</p>
        <form @submit.prevent="submit">
          <label for="account">学号或工号</label>
          <el-input id="account" v-model="username" autocomplete="username" placeholder="请输入学号或工号" />
          <label for="password">密码</label>
          <el-input
            id="password"
            v-model="password"
            type="password"
            show-password
            autocomplete="current-password"
            placeholder="请输入密码"
            @keyup.enter="submit"
          />
          <el-button type="primary" class="login-btn" :loading="loading" @click="submit">
            登录
          </el-button>
        </form>
        <p class="login-notice">账号由课程教师分配，忘记密码请联系教师。</p>
      </el-card>
    </main>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import BrandMark from "../components/BrandMark.vue";
import type { MeUser } from "../types/me";
import { api } from "../api/request";
import { saveSession, saveUser } from "../utils/authSession";

/** openapi LoginResult：token + userId + username + role 平铺 */
interface LoginResult {
  token: string;
  userId: number;
  username: string;
  role: string;
}

const router = useRouter();
const route = useRoute();
const username = ref("");
const password = ref("");
const loading = ref(false);

/** 登录后回跳：仅接受站内相对路径，防止开放重定向；否则回角色首页。 */
const resolveRedirect = (role: string) => {
  const raw = route.query.redirect;
  const target = Array.isArray(raw) ? raw[0] : raw;
  if (typeof target === "string" && target.startsWith("/") && !target.startsWith("//")
      && !target.startsWith("/login")) {
    return target;
  }
  return role === "TEACHER" ? "/teacher" : "/today";
};

const submit = async () => {
  if (loading.value) return;
  const account = username.value.trim();
  if (!account || !password.value) {
    ElMessage.warning("请输入账号和密码");
    return;
  }
  loading.value = true;
  try {
    const data = await api.post<LoginResult>(
      "/api/auth/login",
      { username: account, password: password.value },
      // 40100（账号或密码错误）由本页 catch 内联提示，请求层不再重复 toast
      { silent: true }
    );
    saveSession(data.token, null);
    // /me 仅补全昵称等资料，失败时仍使用登录响应进入对应首页。
    const me = await api.get<MeUser>("/api/auth/me", undefined, { silent: true }).catch(() => null);
    saveUser({
      userId: me?.userId ?? data.userId,
      username: me?.username ?? data.username ?? account,
      realName: me?.realName ?? data.username ?? account,
      role: me?.role ?? data.role ?? ""
    });
    await router.replace(resolveRedirect(data.role));
  } catch (e) {
    ElMessage.error((e as Error).message || "登录失败");
  } finally {
    loading.value = false;
  }
};
</script>

<style scoped>
.login-page {
  display: grid;
  place-items: center;
  min-height: 100vh;
  min-height: 100dvh;
  padding: 24px 16px;
}
.login-shell { width: min(100%, 400px); }
.login-brand {
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 10px;
  margin-bottom: 24px;
}
h1 { margin: 0; font-size: var(--app-fs-xl); }
h2 { margin: 0; font-size: 20px; }
.course, .login-notice {
  font-size: var(--app-fs-sm);
  color: var(--app-text-muted);
  line-height: 1.6;
}
.course { margin: 6px 0 22px; }
.login-page .login-card :deep(.el-card__body) { padding: clamp(20px, 5vw, 32px); }
form label {
  display: block;
  width: fit-content;
  margin-bottom: 8px;
  color: var(--app-text-secondary);
  font-size: var(--app-fs-xs);
  font-weight: 600;
  line-height: 22px;
}
form .el-input { display: flex; margin-bottom: 18px; }
.login-card :deep(.el-input__wrapper) { min-height: 44px; border-radius: var(--app-radius-md); }
.login-page .login-card .login-btn { width: 100%; height: 44px; margin-top: 8px; font-size: var(--app-fs-md); }
.login-notice { margin: 18px 0 0; font-size: 13px; }
</style>
