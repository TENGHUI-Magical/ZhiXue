/** CI 的就绪探测，允许匿名与需登录的部署。调用方提供地址和凭证，不在这里启动服务。 */
export async function waitBackendHealthy({ backend, username, password, log, sleep, request = fetch }) {
  // /api/system/health 是编排探针，默认匿名可达（SaTokenConfigure 白名单）。
  // 优先匿名探测，避免健康等待被演示账号登录状态绑架；若部署重新收紧为需登录
  // （返回 40100），再登录换 token 重试，兼容两种口径。窗口 180s 与 db/redis=UP
  // 断言强度不变。生产 profile 可能隐藏组件明细，此时按 status 判定（见下）。
  const deadline = Date.now() + 180000
  let health = null
  let token = null
  let last = ''
  while (Date.now() < deadline) {
    try {
      const headers = token ? { satoken: token } : {}
      const res = await request(`${backend}/api/system/health`, {
        headers,
        signal: AbortSignal.timeout(5000)
      })
      const body = await res.text()
      let json = null
      try { json = JSON.parse(body) } catch { /* 非 JSON：按未就绪重试 */ }
      if (json?.code === 40100 && !token) {
        // 该部署把 health 收紧为需登录：用公开登录接口换 token 后重试
        const lr = await request(`${backend}/api/auth/login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ username, password }),
          signal: AbortSignal.timeout(5000)
        })
        const lj = await lr.json().catch(() => null)
        if (lj?.code === 0 && lj?.data?.token) {
          token = lj.data.token
        } else {
          last = `health=40100 且登录失败 HTTP ${lr.status}: ${JSON.stringify(lj)?.slice(0, 160)}`
        }
      } else if (json?.code === 40100) {
        token = null // token 失效，下轮匿名重试 / 重新登录
        last = `HTTP ${res.status}: ${body.slice(0, 200)}`
      } else if (json?.code === 0 && json.data?.db === 'UP' && json.data?.redis === 'UP') {
        health = json.data
        break
      } else if (json?.code === 0 && json.data?.status === 'UP') {
        // prod 收敛了组件明细（db/redis/ai = HIDDEN）：status=UP 即可判定依赖健康
        health = json.data
        break
      } else {
        last = `HTTP ${res.status}: ${body.slice(0, 200)}`
      }
    } catch (e) {
      last = e.message
    }
    await sleep(500)
  }
  if (!health) throw new Error(`后端健康检查 等待超时（180s），最后状态：${last}`)
  log(`  健康检查通过：status=${health.status} db=${health.db} redis=${health.redis} ai=${health.ai}`)
  return health
}
