<template>
  <div class="login-page">
    <svg class="landscape" viewBox="0 0 1440 450" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id="mist" x2="0" y2="1">
          <stop stop-color="currentColor" stop-opacity=".17" />
          <stop offset="1" stop-color="currentColor" stop-opacity="0" />
        </linearGradient>
      </defs>
      <g fill="url(#mist)">
        <path d="M0 64Q48 89 75 80T136 108Q167 98 206 131T270 155Q308 168 379 196Q434 206 504 187T615 191L710 244H0Z" />
        <path d="M0 99Q54 116 87 151T176 186Q211 181 237 205L326 231H0Z" />
        <path d="M1440 36Q1398 82 1362 78T1275 122T1173 145Q1090 210 1006 183L793 233H1440Z" />
        <path d="M1440 117Q1408 138 1378 133T1297 180Q1264 180 1168 232H1440Z" />
      </g>
      <path fill="currentColor" opacity=".1" d="M0 231L430 230L0 235M210 253L670 252L421 255M53 276H342L184 279M1180 245L1440 242V247Z" />
    </svg>
    <div class="login-shell">
      <section class="login-story">
        <BrandMark :size="144" />
        <h1>智学领航</h1>
        <p class="course">数据库系统概论 · 课程学情诊断</p>
      </section>
      <el-card class="login-card">
        <h2>登录课程账号</h2>
        <el-form label-position="top" @submit.prevent="submit">
          <el-form-item label="学号或工号">
            <el-input v-model="username" autocomplete="username" placeholder="请输入学号或工号" />
          </el-form-item>
          <el-form-item label="密码">
            <el-input
              v-model="password"
              type="password"
              show-password
              autocomplete="current-password"
              placeholder="请输入密码"
              @keyup.enter="submit"
            />
          </el-form-item>
          <el-button type="primary" class="login-btn" :loading="loading" @click="submit">
            登录
          </el-button>
        </el-form>
        <p class="login-notice">账号由课程教师分配。登录遇到问题请联系教师。</p>
      </el-card>
    </div>
    <p class="login-foot">智学领航 · 校级大学生创新创业训练计划项目 GSD2026225</p>
  </div>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import BrandMark from "../components/BrandMark.vue";
import { api } from "../api/request";
import { saveSession, saveUser } from "../utils/authSession";

/** openapi LoginResult：token + userId + username + role 平铺 */
interface LoginResult {
  token: string;
  userId: number;
  username: string;
  role: string;
}

/** openapi UserInfo（/api/auth/me） */
interface MeUser {
  userId: number;
  username: string;
  realName: string;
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
    try {
      // 登录响应按 openapi 只含 userId/username/role；昵称从 me 补齐
      const me = await api.get<MeUser>("/api/auth/me", undefined, { silent: true });
      saveUser({
        userId: me.userId ?? data.userId,
        username: me.username ?? data.username ?? account,
        realName: me.realName ?? data.username ?? account,
        role: me.role ?? data.role ?? ""
      });
    } catch {
      // /me 失败不阻断登录，用登录返回字段兜底
      saveUser({
        userId: data.userId,
        username: data.username ?? account,
        realName: data.username ?? account,
        role: data.role ?? ""
      });
    }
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
  position: relative;
  display: grid;
  place-items: center;
  min-height: 100vh;
  min-height: 100dvh;
  padding: 56px 6vw 90px;
  background: radial-gradient(ellipse at 42% 52%, var(--app-surface) 0%, transparent 63%),
    linear-gradient(165deg, var(--app-primary-soft), transparent 48%, var(--app-primary-soft)), var(--app-bg);
}
.landscape {
  position: absolute;
  inset: auto 0 0;
  width: 100%;
  height: 53%;
  color: var(--app-primary);
  pointer-events: none;
}
.login-shell {
  position: relative;
  display: grid;
  grid-template-columns: 1fr minmax(350px, 410px);
  width: min(100%, 960px);
  align-items: center;
  gap: 8%;
}
.login-story { text-align: center; }
.login-story .brand-mark { margin: auto; }
h1 {
  font-family: "STKaiti", "KaiTi", "Songti SC", "SimSun", serif;
  font-size: clamp(42px, 4vw, 58px);
  margin: 16px 0;
  letter-spacing: .14em;
  text-indent: .14em;
}
.course {
  margin: 0;
  color: var(--app-text-secondary);
  font-size: var(--app-fs-md);
  letter-spacing: .14em;
}
.login-page .login-card :deep(.el-card__body) { padding: clamp(24px, 3vw, 40px); }
h2 { font-size: var(--app-fs-xl); margin: 0 0 26px; }
.login-card :deep(.el-input__wrapper) { min-height: 44px; border-radius: var(--app-radius-md); }
.login-page .login-card .login-btn { width: 100%; height: 44px; margin-top: 8px; font-size: var(--app-fs-md); }
.login-notice, .login-foot {
  color: var(--app-text-muted);
  font-size: var(--app-fs-xs);
  text-align: center;
  line-height: 1.7;
}
.login-notice { margin: 20px 0 0; }
.login-foot { position: absolute; bottom: 20px; margin: 0; padding: 0 20px; letter-spacing: .07em; }
@media (max-width: 760px) {
  .login-page { padding: 32px 18px 84px; }
  .login-shell { grid-template-columns: minmax(0, 414px); gap: 30px; justify-content: center; }
  .login-story .brand-mark { width: 74px; height: 74px; }
  h1 { margin: 4px 0 8px; font-size: 34px; }
  h2 { font-size: var(--app-fs-lg); margin-bottom: 18px; }
  .course { font-size: var(--app-fs-xs); }
}
</style>
