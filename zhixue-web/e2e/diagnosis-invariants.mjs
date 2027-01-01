/** 讲解首帧、空闲计时及同包取消。只替换当前页面的传输与定时器。 */
async function checkStream(page, check) {
  const results = await page.evaluate(async () => {
    const { streamExplain } = await import('/src/api/diagnosis.ts')
    const original = window.fetch
    const headers = { 'Content-Type': 'text/event-stream', 'X-Trace-Id': 't-property' }
    const outcomes = []
    try {
      // 不等待真实的十秒。只接管讲解请求的定时器，精确检查被解除和重置的时机。
      const schedule = window.setTimeout
      const clear = window.clearTimeout
      const timers = new Map()
      let id = -1
      try {
        window.setTimeout = (fn, delay, ...args) => {
          if (![10000, 30000].includes(delay)) return schedule(fn, delay, ...args)
          timers.set(--id, { delay, fn })
          return id
        }
        window.clearTimeout = key => {
          if (!timers.delete(key)) clear(key)
        }
        for (const phase of ['before', 'after', 'abort']) {
          let writer, cancelled = false, initial
          const controller = new AbortController()
          window.fetch = async () => {
            initial = [...timers.keys()][0]
            return new Response(new ReadableStream({
              start(c) { writer = c },
              cancel() { cancelled = true }
            }), { headers })
          }
          const frames = []
          const pending = streamExplain({}, e => frames.push(e), controller.signal, () => false)
            .then(() => ({}), err => ({ code: err.code, name: err.name, trace: err.traceId }))
          const send = async text => {
            writer.enqueue(new TextEncoder().encode(text))
            await new Promise(resolve => schedule(resolve, 0))
          }
          await send(': heartbeat\n\nevent:meta\ndata:bad\n\nevent:meta\ndata:{}\n\nevent:meta\ndata:{"explainId":"E"}\r\n\r')
          const same = timers.size === 1 && timers.get(initial)?.delay === 10000
          if (phase === 'after') await send('\n')
          const [key, active] = [...timers][0] ?? []
          const idle = phase !== 'after' || (key !== initial && active?.delay === 30000 && frames.at(0) === 'meta')
          if (phase === 'abort') controller.abort()
          else if (active) active.fn()
          // 旧实现可能一直等待读取，用原始时钟给测试兜底。
          const answer = await Promise.race([pending, new Promise(resolve => schedule(() => resolve({ stuck: true }), 100))])
          const expected = phase === 'abort' ? answer.name === 'AbortError'
            : answer.code === 60001 && answer.trace === 't-property'
          const pass = same && idle && cancelled && expected && !timers.size
          outcomes.push(['讲解截止时间 ' + phase, pass ? null : { same, idle, cancelled, answer, frames }])
          if (!cancelled) writer.close()
          await pending
          timers.clear()
        }
      } finally {
        window.setTimeout = schedule
        window.clearTimeout = clear
      }
      const stop = new AbortController()
      window.fetch = async () => new Response(
        'event:meta\ndata:{"explainId":"EX"}\n\nevent:delta\ndata:{"text":"已取消"}\n\nevent:done\ndata:{}\n\n', { headers })
      const delivered = []
      const stopped = await streamExplain({}, event => {
        delivered.push(event)
        stop.abort()
      }, stop.signal, () => false).then(() => '', error => error.name)
      outcomes.push(['同包取消后停止派发', stopped === 'AbortError' && delivered.join() === 'meta'
        ? null : { stopped, delivered }])
    } finally {
      window.fetch = original
    }
    return outcomes
  })
  for (const [name, failure] of results) check(name, failure === null, JSON.stringify(failure))
}

export async function diagnosisProperties(page, check, open) {
  await open(page, '/diagnosis')
  await checkStream(page, check)
  const match = async () => {
    await page.locator('textarea').first().fill('请判断条件 Grade > 60 是否成立')
    await page.getByRole('button', { name: '匹配知识点' }).click()
    await page.locator('.match-item').first().waitFor()
  }
  const mapPath = '**/api/diagnosis/map'
  for (const decision of ['AUTO', 'CONFIRM', 'FAILED']) {
    const candidates = ['KP0001', 'KP0002'].map((kpId, i) => ({
      kpId, name: '候选' + i, score: (decision === 'FAILED' ? 0.3 : 0.9) - i * (decision === 'AUTO' ? 0.2 : 0.01)
    }))
    const respond = route => route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ code: 0, data: { decision, candidates } }) })
    await page.route(mapPath, respond)
    try {
      await open(page, '/diagnosis?kpId=KP0002')
      await match()
      const chosen = await page.locator('.match-item input:checked').evaluateAll(inputs => inputs.map(i => i.value))
      const expected = decision === 'AUTO' ? ['KP0001'] : []
      check('重新匹配忽略旧链接知识点 ' + decision, JSON.stringify(chosen) === JSON.stringify(expected)
        && await page.locator('.linked-question').isVisible() === !!expected.length, JSON.stringify(chosen))
    } finally {
      await page.unroute(mapPath, respond)
    }
  }

  const reviewPath = '**/api/diagnosis/explain/EXPAUTO'
  for (const [scenario, expected] of [['延迟落库', 3], ['持续缺失', 3], ['业务错误', 1], ['改写题干', 1]]) {
    let attempts = 0
    const respond = route => {
      attempts++
      const ready = scenario === '延迟落库' && attempts === 3
      const result = ready
        ? { code: 0, data: { explainId: 'EXPAUTO', reviewResult: 'PASS', reviewComment: '延迟可见' } }
        : { code: scenario === '业务错误' ? 40000 : 40400, message: '模拟复核查询失败' }
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(result) })
    }
    await page.route(reviewPath, respond)
    try {
      await open(page, '/diagnosis')
      await match()
      await page.locator('.cause-check select').selectOption('METHOD_MISSING')
      const first = page.waitForResponse(r => r.url().endsWith('/api/diagnosis/explain/EXPAUTO'))
      await page.getByRole('button', { name: '生成启发式讲解' }).click()
      await first
      if (scenario === '改写题干') await page.locator('textarea').first().fill('新题干')
      // 两次重试共等待半秒，覆盖最后一次调度后再核对请求次数。
      await page.waitForTimeout(1000)
      const reviewed = await page.locator('.review-status').allTextContents()
      const body = await page.locator('.explain-text').allTextContents()
      check('讲解后复核查询 ' + scenario, attempts === expected
        && (scenario === '延迟落库' ? reviewed.join('').includes('延迟可见') : !reviewed.length)
        && body.join('').includes('本题讲解') === (scenario !== '改写题干'), JSON.stringify({ attempts, reviewed }))
    } finally {
      await page.unroute(reviewPath, respond)
    }
  }
}
