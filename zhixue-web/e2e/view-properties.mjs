/** 每组使用独立的路由拦截和模拟响应，避免污染原有的用户操作流程。 */
export async function viewProperties({ browser, newContext, open, check, plans, portrait, errorPage, reviewsPage }) {
  const viewport = { width: 1440, height: 900 }
  const student = await newContext(browser, 'STUDENT', 'glass', viewport)
  const teacher = await newContext(browser, 'TEACHER', 'glass-dark', viewport)
  const json = (route, data) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify({ code: 0, data })
  })
  try {
    await checkListLayouts({ student, teacher, open, check })
    await checkPracticePage(teacher, open, check, json)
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
