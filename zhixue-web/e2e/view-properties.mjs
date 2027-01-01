/** 每组使用独立的路由拦截和模拟响应，避免污染原有的用户操作流程。 */
export async function viewProperties({ browser, newContext, open, check, plans, portrait, errorPage, reviewsPage }) {
  const viewport = { width: 1440, height: 900 }
  const student = await newContext(browser, 'STUDENT', 'glass', viewport)
  const teacher = await newContext(browser, 'TEACHER', 'glass-dark', viewport)
  const json = (route, data) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ code: 0, data })
  })
  try {
    await checkWeekSwitch(student, open, check, json, plans)
    await checkListLayouts({ student, teacher, open, check })
    await checkPracticePage(teacher, open, check, json)
    await checkBatchReview(teacher, open, check, json, reviewsPage)
    await checkGraphPractice(student, open, check, json)
    await checkPracticeSources(student, open, check)
    const page = await student.newPage()
    const dashboard = await teacher.newPage()
    for (const [p, paths, home] of [[page, ['/teacher', '/teacher/reviews', '/teacher/class'], '/today'],
      [dashboard, ['/today', '/practice', '/plan', '/portrait'], '/teacher']]) {
      for (const path of paths) {
        await open(p, path)
        check('跨角色路由 ' + path, new URL(p.url()).pathname === home, p.url())
      }
    }
    await dashboard.locator('.error-row').nth(4).waitFor()
    for (const height of [900, 1080, 900]) {
      await dashboard.setViewportSize({ width: 1440, height })
      const layout = await dashboard.evaluate(async () => {
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
        // 首次进入路由时页面会从下方向上移动。等入场结束后再测最后一行的真实边界。
        await document.fonts.ready
        const animations = document.querySelector('.main > .page').getAnimations()
        await Promise.all(animations.filter(a => a.animationName === 'app-page-in').map(a => a.finished))
        const rows = Array.from(document.querySelectorAll('.error-row'))
        return {
          cards: document.querySelectorAll('.stat-card').length,
          visible: rows.filter(row => row.getBoundingClientRect().height > 0).length,
          bottom: rows.at(-1)?.getBoundingClientRect().bottom
        }
      })
      check('教学概览调整高度 ' + height, layout.cards === 4 && layout.visible === 5 &&
        layout.bottom <= height, JSON.stringify(layout))
    }
    const classes = await dashboard.evaluate(async () => {
      const { getClassPortrait } = await import('/src/api/portrait.ts')
      return Promise.all([1, 3, 19].map(id => getClassPortrait(id)))
    })
    check('班级画像接口返回可用的班级指标', classes.every(row => row.studentCount === 2 && row.weakestKpTop.length > 0))

    // 扣住画像，确认图谱不必等画像返回。超时也释放，避免阻塞后续检查。
    const graphPage = await student.newPage()
    let releasePortrait
    const portraitGate = new Promise(resolve => { releasePortrait = resolve })
    await graphPage.route('**/api/portraits/me', async route => {
      await portraitGate
      await json(route, portrait)
    })
    const graphStarted = graphPage.waitForRequest('**/api/courses/1/knowledge-graph', { timeout: 12000 })
      .then(() => true, () => false).finally(releasePortrait)
    try {
      await open(graphPage, '/knowledge-graph')
      check('图谱：画像返回前就启动图谱请求', await graphStarted)
    } finally {
      releasePortrait()
    }
    await graphPage.locator('.graph-node').first().waitFor()
    await graphPage.close()

    // 改变主键顺序与教材章号，仍须按章号显示。
    let chapters = []
    await page.route('**/api/courses/1/chapters', route => json(route, chapters))
    for (const first of [1, 2, 7]) {
      chapters = [{ chapterId: 2, chapterNo: first+1, title: '后章' },
        { chapterId: 3, chapterNo: first, title: '前章' }]
      if (first % 2) chapters.reverse()
      await open(page, '/knowledge-graph')
      const select = page.locator('.el-select').filter({ has: page.locator('input[aria-label="按章节筛选知识点"]') })
      await select.click()
      const options = page.locator('.el-select-dropdown__item:visible')
      await options.nth(1).waitFor()
      const labels = await options.allTextContents()
      check('教材章号排序 ' + first, labels[0].startsWith('第 ' + first + ' 章 · 前章') &&
        labels[1].startsWith('第 ' + (first+1) + ' 章 · 后章'), JSON.stringify(labels))
      await page.keyboard.press('Escape')
    }

    let feedback
    await page.route('**/api/diagnosis/explain/FEEDBACK', route => json(route, feedback))
    for (const result of ['PASS', 'RETURN', null]) {
      for (const comment of result === 'RETURN' ? ['请补充', '请复核'.repeat(30)] : [null, '', '请复核']) {
        feedback = { explainId: 'FEEDBACK', sources: [], content: '正文', degraded: false,
          reviewResult: result, reviewComment: comment }
        await open(page, '/diagnosis?explainId=FEEDBACK')
        await page.locator('.explain-text').waitFor({ timeout: 6000 })
        const status = await page.locator('.explain-detail .review-status').allTextContents()
        const expected = result === 'PASS' ? '老师已复核这条讲解' + (comment ? '：' + comment : '')
          : result === 'RETURN' ? '需要补充：' + comment : ''
        check('评语显示 ' + result + '/' + (comment === null ? '缺省' : comment.length),
          result ? status.length === 1 && status[0].trim() === expected : status.length === 0, JSON.stringify(status))
      }
    }

    let title
    await page.route('**/api/error/records*', route => json(route, { ...errorPage, total: 1,
      records: [{ ...errorPage.records[1], correctedText: title, ocrText: '识别原文' }] }))
    for (const stem of ['诊断第一题', '关系代数与 SQL', '题'.repeat(3001)]) {
      title = stem
      await open(page, '/error-book')
      await page.getByText('待关联题目', { exact: true }).first().waitFor({ state: 'attached' })
      await page.getByRole('button', { name: '去诊断' }).first().click()
      await page.locator('#question-stem').waitFor()
      check('未关联题目按修订原文进入诊断 ' + stem.length,
        await page.locator('#question-stem').inputValue() === stem.slice(0, 3000)
        && new URL(page.url()).searchParams.get('kpId') === 'KP0006' && !page.url().includes(encodeURIComponent(stem)))
    }

    // 计划和复习故意等待推荐请求，确保推荐只依赖最近错题和画像。
    const overlap = await student.newPage()
    let release
    const gate = new Promise(resolve => { release = resolve })
    const requests = []
    let timedOut = false
    await overlap.route('**/api/plans?*', async route => { await gate; await json(route, plans) })
    await overlap.route('**/api/plans/due-reviews*', async route => { await gate; await json(route, []) })
    await overlap.route('**/api/recommendations*', async route => {
      requests.push(new URL(route.request().url()).searchParams)
      release()
      await json(route, [])
    })
    const deadline = setTimeout(() => { timedOut = true; release() }, 8000)
    try {
      await open(overlap, '/today')
      await overlap.locator('.hero-title').first().waitFor()
      check('今日推荐不等待计划或复习，错题与薄弱点不一致时只请求薄弱点',
        !timedOut && requests.length === 1 && requests[0].get('kpId') === portrait.weakestKps[0].kpId
          && !requests[0].has('logId'))
    } finally {
      clearTimeout(deadline)
      release()
      await overlap.close()
    }

    const statuses = await student.newPage()
    let failure = 0
    const endpoints = [['**/api/plans?*', plans], ['**/api/portraits/me', portrait],
      ['**/api/error/records*', errorPage]]
    for (const [index, [url, data]] of endpoints.entries()) {
      await statuses.route(url, route => failure & (1 << index)
        ? route.fulfill({ status: 200, contentType: 'application/json',
          body: JSON.stringify({ code: 50000, message: '模拟失败' + index }) })
        : json(route, data))
    }
    for (failure = 0; failure < 8; failure++) {
      await open(statuses, '/today')
      await statuses.locator('.el-skeleton').first().waitFor({ state: 'hidden' })
      const warning = (await statuses.locator('.partial-alert').allTextContents()).join('')
      const fatal = await statuses.locator('.fatal-state').isVisible()
      const complete = endpoints.every((_, i) => warning.includes('模拟失败' + i) === Boolean(failure & (1 << i)))
      check('今日数据失败组合 ' + failure, complete && fatal === ((failure & 3) === 3), JSON.stringify({ warning, fatal }))
    }

    // 打卡接口没有返回错因时，错误结果应当有明确引导。此页单独拦截写请求，保持共享计划不变。
    const grading = await student.newPage()
    let correct
    await grading.route('**/api/plans/*/checkin', route => json(route, { practiceId: 91, duplicate: false,
      gradingMode: 'AUTO', isCorrect: correct, verified: true }))
    for (correct of [false, true]) {
      await open(grading, '/plan')
      await grading.locator('.day-card').nth(4).getByRole('button', { name: '去打卡' }).first().click()
      await grading.locator('.practice-drawer .el-radio').first().click()
      await grading.getByRole('button', { name: '查看参考答案' }).click()
      await grading.getByRole('button', { name: '提交本题（系统判分）' }).click()
      const reason = await grading.locator('.submission-result .result-reason').innerText()
      check('打卡结果匹配服务端判分 ' + correct, reason.includes(correct ? '正确' : '错题本') &&
        !/待接口返回|待接入|TODO|占位/.test(reason), reason)
    }

    const review = await teacher.newPage()
    let row
    await review.route('**/api/teacher/reviews?*', route => json(route, { ...reviewsPage, total: 1, records: [row] }))
    for (const width of [390, 1280]) {
      await review.setViewportSize({ width, height: 844 })
      for (const mask of [0, 1, 2, 3]) {
        row = { ...reviewsPage.records[0], questionText: mask & 1 ? '题干' : null, correctAnswer: mask & 2 ? 'A' : '' }
        await open(review, '/teacher/reviews')
        const region = width < 768 ? '.mobile-list' : '.el-table'
        await review.locator(region).getByRole('button', { name: '评阅', exact: true }).first().click()
        const pass = review.locator('.review-drawer .el-radio-button').first()
        await pass.waitFor()
        const disabled = await pass.evaluate(el => el.classList.contains('is-disabled'))
        check('通过评阅需完整证据 ' + width + '/' + mask, disabled === (mask !== 3))
        await review.keyboard.press('Escape')
      }
    }
  } finally {
    await student.close()
    await teacher.close()
  }
}

/** 同一列表在断点两侧只能呈现一次，表格不能挤到手机卡片上方。 */
async function checkListLayouts({ student, teacher, open, check }) {
  for (const [ctx, route] of [[student, '/error-book'], [teacher, '/teacher/class'], [teacher, '/teacher/reviews']]) {
    const page = await ctx.newPage()
    try {
      await open(page, route)
      for (const width of [1025, 1024, 390, 1366]) {
        await page.setViewportSize({ width, height: 844 })
        const table = await page.locator('.table-card.desktop-only').isVisible()
        const cards = await page.locator('.mobile-list.mobile-only').isVisible()
        check('表格与卡片互斥 ' + route + ' ' + width, table === (width > 1024) && cards === !table,
          JSON.stringify({ table, cards }))
      }
    } finally {
      await page.close()
    }
  }
}

/** 详情有独立页码，第二页请求必须先收到新页码，并保持每页十条。 */
async function checkPracticePage(teacher, open, check, json) {
  const page = await teacher.newPage()
  const calls = []
  const items = Array.from({ length: 11 }, (_, i) => ({ practiceId: i + 1, questionText: '练习记录第' + (i + 1) + '题' }))
  try {
    await page.route('**/api/teacher/students/*/learning-records?*', route => {
      const search = new URL(route.request().url()).searchParams
      const current = Number(search.get('page'))
      const size = Number(search.get('size'))
      calls.push([current, size])
      return json(route, {
        summary: { displayName: '测试学生' }, errors: [], kpMastery: [],
        practices: { page: current, size, total: items.length, records: items.slice((current - 1) * size, current * size) }
      })
    })
    await open(page, '/teacher/class')
    await page.getByRole('button', { name: '学习记录' }).first().click()
    const drawer = page.locator('.student-drawer')
    await drawer.locator('.el-pager').getByText('2', { exact: true }).click()
    await drawer.locator('.desktop-only').getByText('练习记录第11题', { exact: true }).waitFor()
    check('班级详情翻页使用独立页码及固定页长',
      JSON.stringify(calls) === '[[1,10],[2,10]]' && await drawer.locator('.el-table__row').count() === 1,
      JSON.stringify(calls))
  } finally {
    await page.close()
  }
}

/** 模拟并发评阅冲突和部分失败，不写真实评阅数据。 */
async function checkBatchReview(teacher, open, check, json, reviewsPage) {
  const page = await teacher.newPage()
  const calls = []
  let busy = 0
  let maxBusy = 0
  const rows = Array.from({ length: 6 }, (_, i) => ({
    ...reviewsPage.records[i === 1 ? 1 : 0], logPk: i + 1, userName: '样本' + (i + 1)
  }))
  try {
    await page.route('**/api/teacher/reviews?*', route =>
      json(route, { ...reviewsPage, total: rows.length, records: rows }))
    await page.route('**/api/teacher/reviews/*', async route => {
      const request = route.request()
      const id = Number(new URL(request.url()).pathname.split('/').pop())
      calls.push({ id, ...request.postDataJSON() })
      maxBusy = Math.max(maxBusy, ++busy)
      await new Promise(resolve => setTimeout(resolve, 40))
      busy--
      const code = id === 1 ? 0 : id === 2 ? 40900 : 40000
      await route.fulfill({ status: 200, contentType: 'application/json',
        body: JSON.stringify({ code, data: null, message: '模拟反馈' }) })
    })
    await open(page, '/teacher/reviews')
    await page.locator('.el-table__header-wrapper .el-checkbox').first().click()
    await page.getByRole('button', { name: '批量通过' }).click()
    await page.locator('.el-message').filter({ hasText: '不能批量通过' }).waitFor()
    check('批量通过缺证据时整批不写入', !calls.length && !await page.locator('.el-message-box').isVisible())
    await page.getByRole('button', { name: '批量退回' }).click()
    const box = page.locator('.el-message-box:visible')
    await box.locator('textarea').fill('  请重新核对  ')
    await box.getByRole('button', { name: '下一步' }).click()
    await box.getByRole('button', { name: '确认提交' }).click()
    const summary = await page.locator('.el-message').filter({ hasText: '成功 1 条，跳过 1 条，失败 4 条' }).innerText()
    check('批量退回逐条串行且共用去空格评语', maxBusy === 1 && calls.length === rows.length &&
      calls.every((c, i) => c.id === i + 1 && c.comment === '请重新核对' && c.score === 5 && c.result === 'RETURN'))
    check('批量评阅跳过冲突且只列前三个失败样本', ['样本3', '样本4', '样本5'].every(n => summary.includes(n)) &&
      !summary.includes('样本2') && !summary.includes('样本6'), summary)
    await page.locator('.batch-bar').waitFor({ state: 'hidden' })
  } finally {
    await page.close()
  }
}

/** 推荐比知识点详情返回得晚，不能把用户拉回上一个知识点。 */
async function checkGraphPractice(student, open, check, json) {
  for (const change of ['切到先修点', '关闭详情', '关闭动画中']) {
    const page = await student.newPage()
    let release
    const pending = new Promise(resolve => { release = resolve })
    try {
      await page.route('**/api/recommendations?*', async route => {
        await pending
        await json(route, [{ qId: 'Q_0301', recommendationId: 901 }])
      })
      await open(page, '/knowledge-graph?kpId=KP0009')
      const drawer = page.locator('.kp-drawer')
      const requested = page.waitForRequest('**/api/recommendations?*')
      await drawer.locator('.kp-practice').click()
      await requested
      if (change === '切到先修点') {
        await drawer.getByRole('button', { name: '函数依赖' }).click()
        await drawer.locator('.kp-title').filter({ hasText: 'KP0006' }).waitFor()
      } else {
        await page.keyboard.press('Escape')
        if (change === '关闭详情') await drawer.waitFor({ state: 'hidden' })
      }
      const response = page.waitForResponse('**/api/recommendations?*')
      release()
      await (await response).finished()
      await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
      if (change === '关闭动画中') await drawer.waitFor({ state: 'hidden' })
      const switched = change === '切到先修点'
      check('图谱旧推荐失效 ' + change, !await page.locator('.practice-drawer.open').isVisible() &&
        await drawer.isVisible() === switched && (!switched || await drawer.locator('.kp-practice').isEnabled()))
      if (switched) {
        await drawer.locator('.kp-practice').click()
        await page.locator('.practice-drawer.open').waitFor()
        check('新知识点仍可打开推荐练习', await page.locator('.practice-drawer.open').isVisible())
      }
    } finally {
      release()
      await page.close()
    }
  }
}

/** 复习使用自主练习来源，只有实际推荐题可以携带采纳编号。 */
async function checkPracticeSources(student, open, check) {
  const page = await student.newPage()
  try {
    for (const [card, source, id] of [['.rec-card', 'RECOMMEND', 901], ['.hero-actions', 'SELF', null]]) {
      await open(page, '/today')
      await page.locator(card).first().getByRole('button', { name: source === 'SELF' ? /先复习/ : '开始练习' }).click()
      const drawer = page.locator('.practice-drawer.open')
      await drawer.locator('.el-radio').first().click()
      await drawer.getByRole('button', { name: '查看参考答案' }).click()
      const submitted = page.waitForRequest('**/api/practices')
      await drawer.getByRole('button', { name: '提交本题（系统判分）' }).click()
      const data = (await submitted).postDataJSON()
      await drawer.locator('.submission-result').waitFor()
      check('首页提交来源 ' + source, data.source === source && data.recommendationId === id &&
        data.qId === (source === 'SELF' ? 'Q_0306' : 'Q_0301'))
    }
  } finally {
    await page.close()
  }
}

/** 写入旧周可以成功，但返回的计划不能替换用户刚切到的新周。 */
async function checkWeekSwitch(student, open, check, json, plans) {
  const page = await student.newPage()
  let release
  const pending = new Promise(resolve => { release = resolve })
  let loads = 0
  try {
    let firstWeek
    await page.route('**/api/plans?*', route => {
      const from = new URL(route.request().url()).searchParams.get('from')
      firstWeek ??= from
      loads++
      return json(route, from === firstWeek ? [] : [plans[0]])
    })
    await page.route('**/api/plans/generate', async route => {
      await pending
      await json(route, plans)
    })
    await open(page, '/plan')
    const beforeSwitch = loads
    const posted = page.waitForRequest('**/api/plans/generate')
    await page.getByRole('button', { name: '生成本周计划' }).first().click()
    await posted
    await page.getByRole('button', { name: '下一周' }).click()
    await page.locator('.day-card').first().waitFor()
    release()
    await page.locator('.el-message--success').waitFor()
    const count = await page.locator('.day-card').count()
    check('切周后忽略旧周生成结果', count === 1 && loads === beforeSwitch + 1, JSON.stringify({ count, loads }))
  } finally {
    release()
    await page.close()
  }
}
