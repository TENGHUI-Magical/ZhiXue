/** 在 Vite 提供的真实模块上重放字节流。仅在本页替换传输，保留正式解析、超时与错误映射。 */
export async function transportProperties(page, check) {
  const results = await page.evaluate(async () => {
    const { streamExplain } = await import('/src/api/diagnosis.ts')
    const original = window.fetch
    const headers = { 'Content-Type': 'text/event-stream', 'X-Trace-Id': 't-property' }
    const outcomes = []
    try {
      for (const eol of ['\n', '\r\n']) {
        const raw = ['event:meta', 'data:{"id":1}', '', ': heartbeat', '',
          'event:delta', 'data:bad', '', 'event:delta', 'data:{"text":"关系模型"}', '',
          'event:done', 'data:{"id":2}', '', ''].join(eol)
        const data = new TextEncoder().encode(raw)
        let failure = null
        // 包括 UTF-8 多字节字符、CR 与 LF 之间、两帧交界和逐字节交付。
        for (let cut = -1; cut <= data.length; cut++) {
          const chunks = cut === -1 ? Array.from(data, byte => Uint8Array.of(byte))
            : [data.slice(0, cut), data.slice(cut)]
          window.fetch = async () => new Response(new ReadableStream({
            start(controller) {
              chunks.forEach(chunk => controller.enqueue(chunk))
              controller.close()
            }
          }), { headers })
          const seen = []
          try {
            await streamExplain({}, (event, body) => {
              seen.push([event, body.id ?? body.text])
              if (event === 'meta') throw new Error('模拟观察者异常')
            }, new AbortController().signal, () => false)
          } catch (err) {
            failure = { cut, seen, error: String(err) }
            break
          }
          if (JSON.stringify(seen) !== JSON.stringify([['meta', 1], ['delta', '关系模型'], ['done', 2]])) {
            failure = { cut, seen }
            break
          }
        }
        outcomes.push(['SSE 分帧不变性 ' + JSON.stringify(eol), failure, data.length + 2])
      }

      for (const eol of ['\n', '\r\n']) {
        const last = ['event:delta', 'data:{"text":"未带空行的最后一帧"}'].join(eol)
        window.fetch = async () => new Response(last, { headers })
        let calls = 0
        await streamExplain({}, () => {
          calls++
          throw new Error('最后一帧的消费者异常')
        }, new AbortController().signal, () => false)
        outcomes.push(['SSE 尾帧只送达一次 ' + JSON.stringify(eol), calls === 1 ? null : { calls }, 1])
      }
      for (const status of [200, 400, 500]) for (const code of [40000, 40900, 60004]) {
        window.fetch = async () => new Response(JSON.stringify({ code, message: '模拟业务失败' }),
          { status, headers: { 'Content-Type': 'application/json', 'X-Trace-Id': 't-test' } })
        const seen = []
        const error = await streamExplain({}, e => seen.push(e), new AbortController().signal, () => false)
          .then(() => null, e => ({ code: e.code, trace: e.traceId }))
        outcomes.push(['SSE 业务错误 ' + status + '/' + code,
          error?.code === code && error.trace === 't-test' && !seen.length ? null : { error, seen }, 1])
      }
    } finally {
      window.fetch = original
    }
    return outcomes
  })
  for (const [name, failure, cases] of results) check(name, failure === null, JSON.stringify(failure ?? { cases }))
}

/** 接口失败应保留诊断信息。重试只能补拉推荐，不能重做讲解。 */
export async function requestProperties(page, check, open) {
  const tokens = await page.evaluate(async () => {
    const { newClientToken } = await import('/src/api/diagnosis.ts')
    const results = []
    const original = Object.getOwnPropertyDescriptor(window, 'crypto')
    try {
      for (const provider of [window.crypto, { getRandomValues: window.crypto.getRandomValues.bind(window.crypto) }, undefined]) {
        Object.defineProperty(window, 'crypto', { value: provider, configurable: true })
        const values = Array.from({ length: 100 }, newClientToken)
        results.push(new Set(values).size === 100 && values.every(t => t.length > 0 && t.length <= 64))
      }
    } finally {
      Object.defineProperty(window, 'crypto', original)
    }
    return results
  })
  check('不同浏览器能力下均生成独立的请求令牌', tokens.every(Boolean))
  await page.route('**/api/probe/*', route => {
    const status = Number(route.request().url().split('/').pop())
    return route.fulfill({ status, headers: { 'X-Trace-Id': 't-' + status, 'Retry-After': '2.1' },
      contentType: 'text/html', body: '<p>gateway</p>' })
  })
  const statuses = [[400, 40000], [403, 40300], [404, 40400], [429, 42900], [500, 50000], [502, 50000], [504, 50000]]
  const mapped = await page.evaluate(async pairs => {
    const { api } = await import('/src/api/request.ts')
    return Promise.all(pairs.map(async ([status]) => {
      try {
        await api.get('/api/probe/' + status, {}, { silent: true })
        return null
      } catch (e) {
        return [e.code, e.traceId, e.retryAfterSeconds]
      }
    }))
  }, statuses)
  check('网关错误保持业务码、追踪号和重试时间', statuses.every(([s, code], i) =>
    mapped[i]?.[0] === code && mapped[i][1] === 't-' + s && mapped[i][2] === 3), JSON.stringify(mapped))

  let remaining = 0
  let explanations = 0
  page.on('request', req => {
    if (new URL(req.url()).pathname === '/api/diagnosis/explain') explanations++
  })
  await page.route('**/api/recommendations*', route => {
    if (remaining > 0) {
      remaining--
      return route.fulfill({ status: 200, contentType: 'application/json',
        body: JSON.stringify({ code: 50000, message: '模拟推荐失败' }) })
    }
    return route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ code: 0, data: [{ qId: 'Q_0301', layer: 'CONSOLIDATE', questionText: '已恢复' }] }) })
  })
  for (const count of [1, 2]) {
    remaining = count
    await open(page, '/diagnosis')
    const before = explanations
    await page.getByPlaceholder('粘贴或手动输入题干').fill('请判断条件 Grade > 60 是否成立')
    await page.getByRole('button', { name: '匹配知识点' }).click()
    await page.getByRole('button', { name: '生成启发式讲解' }).click()
    for (let i = 0; i < count; i++) {
      const retry = page.locator('.recommend-retry')
      await retry.waitFor({ timeout: 10000 })
      await Promise.all([
        page.waitForResponse(r => new URL(r.url()).pathname === '/api/recommendations'),
        retry.click()
      ])
    }
    await page.locator('.recommend-card .question').first().waitFor({ timeout: 10000 })
    check('推荐失败 ' + count + ' 次后可单独重试', remaining === 0 && explanations === before + 1)
  }

  await page.route('**/api/diagnosis/explain/LEVEL*', route => {
    const level = route.request().url().slice(-2)
    return route.fulfill({ status: 200, contentType: 'application/json',
      body: JSON.stringify({ code: 0, data: { explainId: 'LEVEL' + level, sources: [],
        degraded: true, degradeLevel: level, content: '教材内容', blocked: false } }) })
  })
  for (const [level, label] of [['L2', '简化讲解'], ['L3', '本地教材知识卡'], ['L4', '暂未生成讲解']]) {
    await open(page, '/diagnosis?explainId=LEVEL' + level)
    // 模拟讲解编号本身包含级别，只检查实际面向学生的标签。
    const text = await page.locator('.explain-detail .head-actions .el-tag').innerText({ timeout: 6000 })
    check('学生视角降级说明 ' + level, text.trim() === label, text)
  }

  await page.route('**/api/property-export*', route => route.fulfill({
    status: 200, contentType: 'text/csv', body: '编号,标题\r\n1,讲解\r\n'
  }))
  const saved = await page.evaluate(async () => {
    const { downloadCsv } = await import('/src/api/request.ts')
    const clicked = []
    const prevent = e => {
      if (e.target instanceof HTMLAnchorElement && e.target.download) {
        e.preventDefault()
        clicked.push(e.target)
      }
    }
    document.addEventListener('click', prevent, true)
    try {
      for (const file of ['中文.csv', 'a b.csv', 'review-123.csv']) {
        await downloadCsv('/api/property-export', {}, file)
      }
      const available = await Promise.all(clicked.map(async a => {
        const response = await fetch(a.href)
        return a.isConnected && (await response.text()).includes('讲解')
      }))
      await new Promise(resolve => setTimeout(resolve, 1200))
      return { available, released: clicked.every(a => !a.isConnected) }
    } finally {
      document.removeEventListener('click', prevent, true)
    }
  })
  check('导出链接点击后仍可读取，随后清理', saved.available.length === 3 &&
    saved.available.every(Boolean) && saved.released, JSON.stringify(saved))
}

async function graphProperties(page, check, theme) {
  const failures = await page.evaluate(async () => {
    const svg = document.querySelector('.graph-svg')
    const box = svg.getBoundingClientRect()
    const read = () => Number(document.querySelector('.graph-viewport').getAttribute('transform')
      .match(/scale\(([^)]+)\)/)?.[1] ?? 1)
    const bad = []
    for (const sign of [-1, 1, -1]) for (let i = 0; i < 17; i++) {
      const before = read()
      const event = new WheelEvent('wheel', { deltaY: sign * (1 + i * 10), cancelable: true, bubbles: true,
        clientX: box.left + box.width * (i+1) / 19, clientY: box.top + box.height/2 })
      svg.dispatchEvent(event)
      await new Promise(resolve => requestAnimationFrame(resolve))
      const after = read()
      const boundary = sign < 0 ? before === 2.5 : before === 0.6
      if (after < 0.6 || after > 2.5 || event.defaultPrevented === boundary ||
          (boundary ? after !== before : sign * (after - before) >= 0)) bad.push({ before, after, sign })
    }
    return bad
  })
  check('图谱只在缩放到边界时放行滚轮 ' + theme, !failures.length, JSON.stringify(failures))
}

/** 切换视口而不重新装载页面，检查断点往返、非空内容及抽屉边界。 */
export async function layoutProperties({ page, open, check, theme }) {
  for (const [path, selector] of [['/portrait', '.metric-bar'], ['/plan', '.day-card'], ['/knowledge-graph', '.graph-node']]) {
    await open(page, path)
    await page.locator(selector).first().waitFor({ state: 'attached' })
    if (path === '/portrait') {
      const trigger = page.locator('.user-trigger')
      for (const key of ['ArrowDown', 'ArrowUp']) {
        await trigger.press(key)
        await page.locator('.user-menu').waitFor()
        const focus = await page.evaluate(() => [...document.querySelectorAll('.user-menu-item')].indexOf(document.activeElement))
        await page.keyboard.press('Escape')
        check('菜单焦点归还 ' + theme + '/' + key, focus === (key === 'ArrowDown' ? 0 : 1)
          && await trigger.evaluate(el => document.activeElement === el && el.getAttribute('aria-expanded') === 'false'))
      }
    }
    for (const width of [375, 768, 1023, 1024, 1280, 390]) {
      await page.setViewportSize({ width, height: 844 })
      const info = await page.evaluate(async ({ selector, path }) => {
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        const visible = Array.from(document.querySelectorAll(selector)).filter(el => el.getBoundingClientRect().width > 0)
        const small = path === '/knowledge-graph' && [...document.querySelectorAll('.graph-node text')]
          .some(el => el.getBoundingClientRect().width && parseFloat(getComputedStyle(el).fontSize) < 12)
        const cards = Array.from(document.querySelectorAll('.day-card')).map(el => el.getBoundingClientRect())
        const overlap = cards.some((a, i) => cards.slice(i+1).some(b =>
          Math.min(a.right,b.right) > Math.max(a.left,b.left) + 1 && Math.min(a.bottom,b.bottom) > Math.max(a.top,b.top) + 1))
        const tracks = [...document.querySelectorAll('.baseline-row .mb-track')]
        const markers = tracks.filter(el => el.querySelector('.mb-target'))
        const metric = path !== '/portrait' || (tracks.length === 3 && markers.length === 2 && markers.every(el => {
          const mark = el.querySelector('.mb-target').getBoundingClientRect()
          const label = el.querySelector('.mb-target-label').getBoundingClientRect()
          return mark.width > 0 && mark.height > 0 && label.width > 0 && label.bottom <= mark.top + 1 &&
            Math.abs(mark.left - (label.left + label.right)/2) < 2 && getComputedStyle(el).backgroundColor !== 'rgba(0, 0, 0, 0)'
        }))
        return { count: visible.length, small, overlap, metric, overflow: document.documentElement.scrollWidth - innerWidth }
      }, { selector, path })
      check('布局 ' + theme + path + '/' + width,
        info.overflow <= 1 && !info.small && !info.overlap && info.metric && (path === '/plan' ? info.count === 7 : info.count > 0),
        JSON.stringify(info))
    }
    if (path === '/knowledge-graph') await graphProperties(page, check, theme)
    if (path !== '/plan') continue
    await page.getByRole('button', { name: '去打卡' }).first().click()
    const drawer = page.locator('.practice-drawer.open')
    await drawer.locator('.stem').waitFor()
    for (const width of [375, 430, 768, 1024]) {
      await page.setViewportSize({ width, height: 844 })
      const settled = await page.waitForFunction(() => {
        const r = document.querySelector('.practice-drawer.open')?.getBoundingClientRect()
        return r && Math.abs(r.bottom - innerHeight) < 1 && Math.abs(r.right - innerWidth) < 1
          && Math.abs(r.height - innerHeight * (innerWidth < 768 ? 0.92 : 1)) < 1
      }, null, { timeout: 2500 }).then(() => true, () => false)
      const r = await drawer.boundingBox()
      check('练习抽屉 ' + theme + '/' + width, settled && r && r.x >= -1 && r.x + r.width <= width + 1
        && r.y >= -1 && r.y + r.height <= 845, JSON.stringify(r))
    }
    await page.keyboard.press('Escape')
    await drawer.waitFor({ state: 'hidden' })
  }
}
