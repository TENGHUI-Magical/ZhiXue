/**
 * 智学领航前端验收脚本（本地可重复）
 *
 * 用法：
 *   npm run e2e
 *   或 BASE=http://localhost:5174 npm run e2e
 *
 * 依赖：playwright-core + axe-core（devDependencies，不进 bundle）；本机需安装 Edge。
 * 脚本会在 5174 未启动时自动拉起 Vite，结束后关闭。
 */
import { chromium } from 'playwright-core'
import { transportProperties, layoutProperties, requestProperties } from './regression-properties.mjs'
import { prewarmTargets, recordLoad, reportReloads } from './monitor.mjs'
import { diagnosisProperties } from './diagnosis-invariants.mjs'
import { viewProperties } from './view-properties.mjs'
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import path from 'node:path'

const PORT = process.env.E2E_PORT || '5174'
const BASE = process.env.BASE || `http://localhost:${PORT}`
const OUT = process.env.E2E_OUT || path.resolve('../../spark-output/qa/2026-10-31-e2e')
fs.mkdirSync(OUT, { recursive: true })
const axeSource = fs.readFileSync(path.resolve('node_modules/axe-core/axe.min.js'), 'utf8')

// ---------------- mock 数据（契约形状） ----------------
const courses = [{ courseId: 1, courseName: '数据库系统概论', dimensionConfig: [
  { key: 'concept', name: '概念理解' }, { key: 'sql', name: 'SQL 应用' },
  { key: 'schema', name: '模式设计' }, { key: 'transaction', name: '事务与并发' },
  { key: 'boundary', name: '边界与异常' }
] }]
const kpNames = ['关系模型基本概念','关系代数','元组关系演算','关系完整性','规范化初步','函数依赖','范式判定','模式分解','视图与索引','关系模型小结','SQL 概述','连接查询']
const nodes = kpNames.map((name, i) => ({ id: 'KP' + String(i + 1).padStart(4, '0'), name, chapterId: i < 6 ? 2 : 3 }))
const edges = nodes.slice(1).map((n, i) => ({ source: nodes[i].id, target: n.id, relation: 'PREREQ' }))
// misconception 故意使用字面 \n（反斜杠+n 两个字符），与种子实际形态一致：
// seed-kp-ch05.sql 的 KP0501 在 SQL 里写 '\\n'，MySQL 转义后入库即字面 \n，显示层必须归一化
const kpDetail = { kpId: 'KP0012', courseId: 1, chapterId: 3, chapterName: 'SQL', name: '连接查询', conceptText: '连接查询把多张表按连接条件组合。'.repeat(80), misconception: '把笛卡儿积当连接\\n第二段仍应可见', textbookPage: 'P88', dimensionKey: 'sql' }
const portrait = { statDate: '2026-10-29', dimensionScores: { concept: 0.72, sql: 0.55, schema: 0.61, transaction: 0.48, boundary: 0.66 }, weakestKps: [{ kpId: 'KP0012', name: '连接查询', mastery: 0.32, sampleCount: 6 }, { kpId: 'KP0006', name: '函数依赖', mastery: 0.41, sampleCount: 8 }], errorDist: { CONCEPT_CONFUSION: 4, METHOD_MISSING: 3 }, totalPractice: 18, totalError: 12 }
const errorPage = { page: 1, size: 10, total: 3, records: [
  { logId: 'LOG001', qId: 'Q_0201', kpId: 'KP0001', kpName: '关系模型基本概念', status: 'CONFIRMED', errorType: 'CONCEPT_CONFUSION', correctedText: '关系模型由数据结构、关系操作、完整性约束组成', createdAt: '2026-10-29T10:12:00', reviewResult: 'PASS', reviewComment: '讲解准确，可继续练习', reviewedAt: '2026-11-03 09:00:00' },
  { logId: 'LOG002', qId: null, kpId: 'KP0006', kpName: '函数依赖', status: 'DRAFT', errorType: 'STEP_OMISSION', createdAt: '2026-10-28T19:00:00', reviewResult: 'RETURN', reviewComment: '请补充连接条件的书写', reviewedAt: '2026-11-03 09:10:00' },
  { logId: 'LOG003', qId: 'Q_0303', kpId: 'KP0003', kpName: '连接查询', status: 'CONFIRMED', errorType: 'CONCEPT_CONFUSION', correctedText: '题干 3', createdAt: '2026-10-28T18:00:00', reviewResult: null, reviewComment: null, reviewedAt: null }
] }
const explainLogs = {
  EXP001: { explainId: 'EXP001', traceId: 'T001', model: 'deepseek', degraded: false, degradeLevel: null, content: '讲解正文一', sources: [{ kpId: 'KP0001', textbookPage: 'P34', title: '关系模型' }], blocked: false, createdAt: '2026-11-01 08:00:00', reviewResult: 'PASS', reviewComment: '讲解准确，可继续练习', reviewedAt: '2026-11-03 09:00:00' },
  EXP002: { explainId: 'EXP002', traceId: 'T002', model: 'deepseek', degraded: false, degradeLevel: null, content: '讲解正文二', sources: [{ kpId: 'KP0006', textbookPage: 'P88', title: '函数依赖' }], blocked: false, createdAt: '2026-11-01 08:05:00', reviewResult: 'RETURN', reviewComment: '请补充连接条件的书写', reviewedAt: '2026-11-03 09:10:00' },
  EXP003: { explainId: 'EXP003', traceId: 'T003', model: 'deepseek', degraded: false, degradeLevel: null, content: '讲解正文三', sources: [], blocked: false, createdAt: '2026-11-01 08:10:00', reviewResult: null, reviewComment: null, reviewedAt: null },
  // PASS 但无评语：ReviewStatus 不应渲染冒号（回归基线）
  EXP004: { explainId: 'EXP004', traceId: 'T004', model: 'deepseek', degraded: false, degradeLevel: null, content: '讲解正文四', sources: [], blocked: false, createdAt: '2026-11-01 08:15:00', reviewResult: 'PASS', reviewComment: null, reviewedAt: '2026-11-03 09:20:00' },
  EXP501: { explainId: 'EXP501', traceId: 'T501', model: 'deepseek', degraded: false, degradeLevel: null, content: '待评阅讲解一', sources: [], blocked: false, createdAt: '2026-11-01 08:20:00', reviewResult: null, reviewComment: null, reviewedAt: null },
  EXP502: { explainId: 'EXP502', traceId: 'T502', model: 'deepseek', degraded: false, degradeLevel: null, content: '待评阅讲解二', sources: [], blocked: false, createdAt: '2026-11-01 08:25:00', reviewResult: null, reviewComment: null, reviewedAt: null }
}
const fmtDate = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const monday = (() => {
  const d = new Date()
  d.setHours(0, 0, 0, 0)
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7))
  return d
})()
// 用真实当周生成计划，避免跨天后“本周指标”断言失真
const week = Array.from({ length: 7 }, (_, i) => {
  const d = new Date(monday)
  d.setDate(monday.getDate() + i)
  return fmtDate(d)
})
const plans = week.map((d, i) => ({ planId: 100 + i, planDate: d, planCount: 3, doneCount: [3,3,2,1,0,0,0][i], status: i < 2 ? 'DONE' : 'PENDING', items: [1,2,3].map(k => ({ itemId: 1000 + i * 10 + k, qId: 'Q_030' + k, kpId: 'KP000' + k, sortNo: k, isDone: k <= [3,3,2,1,0,0,0][i] })) }))
const recs = [1,2,3].map(i => ({ recommendationId: 900 + i, qId: 'Q_030' + i, layer: ['CONSOLIDATE','VARIANT','ADVANCE'][i-1], reason: '理由', difficulty: i, isAdopted: false, questionText: '题干 ' + i }))
const reviewsPage = { page: 1, size: 10, total: 4, records: [
  { logPk: 501, explainId: 'EXP501', userName: '张*', kpId: 'KP0012', errorType: 'METHOD_MISSING', model: 'bge', degraded: false, content: '讲解正文……', sources: [{ kpId: 'KP0012', textbookPage: 'P88', title: '连接查询' }], createdAt: '2026-10-29T09:20:00', questionText: '下列连接查询中，能保留左表全部行的是（ ）。', questionType: '单选', options: [{key:'A',text:'INNER JOIN'},{key:'B',text:'LEFT JOIN'},{key:'C',text:'CROSS JOIN'},{key:'D',text:'NATURAL JOIN'}], correctAnswer: 'B', analysisText: 'LEFT JOIN 保留左表全部行。', studentNote: '记错连接类型', waitingSeconds: 5400, reviewStatus: 'PENDING' },
  { logPk: 502, explainId: 'EXP502', userName: '李*', kpId: 'KP0006', errorType: 'CONCEPT_CONFUSION', model: 'fallback', degraded: true, content: '保底讲解……', sources: [], createdAt: '2026-10-29T08:05:00', questionText: null, questionType: null, options: [], correctAnswer: null, analysisText: null, studentNote: null, waitingSeconds: 18000, reviewStatus: 'PENDING' },
  { logPk: 503, explainId: 'EXP001', userName: '王同学', kpId: 'KP0001', errorType: 'CONCEPT_CONFUSION', model: 'deepseek', degraded: false, content: '已通过讲解', sources: [], createdAt: '2026-10-28T08:00:00', questionText: '题干 1', questionType: '单选', options: [], correctAnswer: 'A', analysisText: '解析', studentNote: null, waitingSeconds: 1200, reviewStatus: 'REVIEWED', reviewResult: 'PASS' },
  { logPk: 504, explainId: 'EXP002', userName: '赵同学', kpId: 'KP0006', errorType: 'CONCEPT_CONFUSION', model: 'deepseek', degraded: false, content: '被退回讲解', sources: [], createdAt: '2026-10-28T09:00:00', questionText: '题干 2', questionType: '单选', options: [], correctAnswer: 'B', analysisText: '解析', studentNote: null, waitingSeconds: 2400, reviewStatus: 'REVIEWED', reviewResult: 'RETURN' }
] }
const teacherStudents = { page: 1, size: 20, total: 2, records: [
  { userId: 2, displayName: '张*', practiceCount: 18, correctRate: 0.55, avgCostSeconds: 52, avgMastery: 0.6, errorCount: 6, planDone: 5, planTotal: 21, lastActiveAt: '2026-10-30 21:10:00' },
  { userId: 3, displayName: '李*', practiceCount: 6, correctRate: null, avgCostSeconds: 35, avgMastery: null, errorCount: 2, planDone: 1, planTotal: 21, lastActiveAt: '2026-10-28 12:00:00' }
] }
const studentLearning = { summary: teacherStudents.records[0], practices: { page: 1, size: 10, total: 1, records: [{ practiceId: 1, qId: 'Q_0301', questionText: '题干', kpId: 'KP0001', kpName: '概念', isCorrect: true, myAnswer: 'B', correctAnswer: 'B', costSeconds: 45, errorType: null, source: 'PLAN', createdAt: '2026-10-30 21:10:00' }] }, errors: [], kpMastery: [{ kpId: 'KP0012', name: '连接查询', mastery: 0.32, sampleCount: 6, errorCount: 4 }] }
const questionDetail = { qId: 'Q_0301', courseId: 1, kpId: 'KP0001', kpName: '概念', questionType: '单选', questionText: '题干', options: [{key:'A',text:'A'},{key:'B',text:'B'},{key:'C',text:'C'},{key:'D',text:'D'}], difficulty: 1 }
const answer = { qId: 'Q_0301', answerText: 'A', analysisText: '解析' }
const nextQuestionDetail = { ...questionDetail, qId: 'Q_0302', questionText: '题干 2' }
const nextAnswer = { qId: 'Q_0302', answerText: 'B', analysisText: '解析 2' }
const thirdQuestionDetail = { ...questionDetail, qId: 'Q_0303', questionText: '题干 3' }
const thirdAnswer = { qId: 'Q_0303', answerText: 'C', analysisText: '解析 3' }
const ocrStem = '请判断条件 Grade > 60 是否成立'
const defaultDueReviews = [{ source: 'DUE_REVIEW', kpId: 'KP0006', kpName: '函数依赖', qId: 'Q_0306', questionText: '题干 6', difficulty: 2, daysSinceLastCorrect: 41, mastery: 0.44, sampleCount: 5, reason: '距上次答对 41 天，已过半衰期 + 概念混淆型错误' }]
let dueReviewsMock = defaultDueReviews
let explainRequestCount = 0
let mapRequestCount = 0
let ocrInput = ocrStem
let ocrConfidence = 0.95
let ocrLines
let unlinkedOcr = false
let recommendationDelayMs = 0
// 打卡判分开关：回归“判错结果态不得出现内部占位文案”时置 false
let checkinIsCorrect = true
let lastPracticePayload = null
let lastStartPayload = null
let lastErrorRecordPayload = null
// 门禁断言用的观测/故障开关（默认全关，不影响既有用例）
let portraitRequestCount = 0
let plansRequestCount = 0
let questionsFailKp = ''
let learningRecordsDelayUserId = 0
let ocrTaskDelayMs = 0
let ocrTaskInFlight = 0
let ocrTaskMaxConcurrent = 0
let ocrTaskRequestCount = 0

function reply(method, pathname, role, search = '') {
  if (method === 'POST' && pathname === '/api/practices/start') {
    return { code: 0, data: { clientToken: 'mock-start', startedAt: '2026-11-03 12:00:00' }, timestamp: Date.now() }
  }
  if (method === 'POST' && pathname === '/api/practices') {
    return { code: 0, data: { practiceId: 777, duplicate: false, gradingMode: 'AUTO', isCorrect: true, costSeconds: 42 }, timestamp: Date.now() }
  }
  if (method === 'POST' && /^\/api\/plans\/\d+\/checkin$/.test(pathname)) {
    return { code: 0, data: { practiceId: 778, duplicate: false, gradingMode: 'AUTO', isCorrect: checkinIsCorrect, verified: true }, timestamp: Date.now() }
  }
  if (method === 'POST' && pathname === '/api/error/upload') {
    return { code: 0, data: { taskId: 'OCR1' }, timestamp: Date.now() }
  }
  if (method === 'GET' && pathname === '/api/error/tasks/OCR1') {
    return { code: 0, data: { taskId: 'OCR1', status: 'SUCCESS', confidence: ocrConfidence, fields: { stem: ocrInput, lines: ocrLines } }, timestamp: Date.now() }
  }
  if (method === 'POST' && pathname === '/api/diagnosis/map') {
    mapRequestCount += 1
    if (unlinkedOcr) {
      const candidates = ['KP0002', 'KP0003', 'KP0004', 'KP0001'].map((kpId, i) => ({
        kpId, name: '测试知识点' + kpId, score: 0.92 - i * 0.15, channel: 'FUSED'
      }))
      return { code: 0, data: { decision: 'AUTO', candidates }, timestamp: Date.now() }
    }
    return { code: 0, data: { decision: 'AUTO', candidates: [{ kpId: 'KP0001', name: '概念', score: 0.9 }] }, timestamp: Date.now() }
  }
  if (method === 'POST' && pathname === '/api/error/records') {
    return { code: 0, data: { logId: 'LOGAUTO', status: 'DRAFT' }, timestamp: Date.now() }
  }
  if (method === 'PUT' && pathname === '/api/error/records/LOGAUTO/confirm') {
    return { code: 0, data: { logId: 'LOGAUTO', status: 'CONFIRMED' }, timestamp: Date.now() }
  }
  if (pathname === '/api/auth/login') {
    return { code: 0, data: { token: 'mock-login', userId: role === 'TEACHER' ? 1 : 2, username: role === 'TEACHER' ? 'T001' : '2023034743010', role }, timestamp: Date.now() }
  }
  if (method !== 'GET') return { code: 0, data: null, timestamp: Date.now() }
  if (pathname === '/api/auth/me') return { code: 0, data: { userId: role === 'TEACHER' ? 1 : 2, username: 'u', realName: role === 'TEACHER' ? '王老师' : '朱同学', role }, timestamp: Date.now() }
  if (pathname === '/api/courses') return { code: 0, data: courses, timestamp: Date.now() }
  if (/^\/api\/courses\/\d+\/knowledge-graph$/.test(pathname)) return { code: 0, data: { nodes, edges }, timestamp: Date.now() }
  // 章节主键与教材章号故意逆序错位（3→第1章、2→第2章），用于回归“显示章号==教材章号”且选项按教材章号排序
  if (/^\/api\/courses\/\d+\/chapters$/.test(pathname)) return { code: 0, data: [
    { chapterId: 3, chapterNo: 1, title: '绪论' },
    { chapterId: 2, chapterNo: 2, title: '关系模型' }
  ], timestamp: Date.now() }
  if (pathname.startsWith('/api/course/kp/')) {
    const node = nodes.find(n => n.id === pathname.split('/').at(-1))
    const data = node && node.id !== kpDetail.kpId
      ? { ...kpDetail, kpId: node.id, name: node.name, chapterId: node.chapterId, conceptText: node.name }
      : kpDetail
    return { code: 0, data, timestamp: Date.now() }
  }
  if (pathname === '/api/portraits/me') {
    portraitRequestCount += 1
    return { code: 0, data: portrait, timestamp: Date.now() }
  }
  if (pathname === '/api/plans') {
    plansRequestCount += 1
    return { code: 0, data: plans, timestamp: Date.now() }
  }
  if (/^\/api\/portraits\/class\/\d+$/.test(pathname)) return { code: 0, data: { courseId: 1, studentCount: 2, weakestKpTop: [
    { kpId: 'KP0012', name: '连接查询', avgMastery: 0.32, errorCount: 4 },
    { kpId: 'KP0006', name: '函数依赖', avgMastery: 0.41, errorCount: 3 },
    { kpId: 'KP0003', name: '关系完整性', avgMastery: 0.46, errorCount: 2 },
    { kpId: 'KP0201', name: '关系模型', avgMastery: 0.52, errorCount: 2 },
    { kpId: 'KP0303', name: '事务并发', avgMastery: 0.58, errorCount: 1 }
  ], errorDist: { CONCEPT_CONFUSION: 4, METHOD_MISSING: 3, STEP_OMISSION: 2, CALCULATION_ERROR: 1, BOUNDARY_ERROR: 1 }, activeRate: 0.5 }, timestamp: Date.now() }
  if (pathname === '/api/error/records') {
    // 按 status 过滤（与真实接口一致）：不带 status 时保持原行为，既有用例不受影响
    const statusParam = new URLSearchParams(search).get('status')
    if (!statusParam) return { code: 0, data: errorPage, timestamp: Date.now() }
    const records = errorPage.records.filter((item) => item.status === statusParam)
    return { code: 0, data: { ...errorPage, total: records.length, records }, timestamp: Date.now() }
  }
  if (/^\/api\/error\/records\/[^/]+$/.test(pathname)) {
    const logId = decodeURIComponent(pathname.split('/').pop())
    return { code: 0, data: errorPage.records.find((item) => item.logId === logId) ?? null, timestamp: Date.now() }
  }
  if (/^\/api\/diagnosis\/explain\/[^/]+$/.test(pathname)) {
    const explainId = decodeURIComponent(pathname.split('/').pop())
    return { code: 0, data: explainLogs[explainId] ?? null, timestamp: Date.now() }
  }
  if (pathname === '/api/plans/due-reviews') return { code: 0, data: dueReviewsMock, timestamp: Date.now() }
  if (pathname === '/api/recommendations') return { code: 0, data: recs, timestamp: Date.now() }
  if (pathname === '/api/teacher/reviews') return { code: 0, data: reviewsPage, timestamp: Date.now() }
  if (pathname === '/api/teacher/students') return { code: 0, data: teacherStudents, timestamp: Date.now() }
  if (/^\/api\/teacher\/students\/\d+\/learning-records$/.test(pathname)) {
    // 按学生返回对应摘要，用于“快速切换只认最后一次”的竞态断言
    const userId = Number(pathname.split('/')[4])
    const summary = teacherStudents.records.find((item) => item.userId === userId) ?? teacherStudents.records[0]
    return { code: 0, data: { ...studentLearning, summary }, timestamp: Date.now() }
  }
  if (pathname === '/api/questions') {
    const kpId = new URLSearchParams(search).get('kpId') || ''
    if (kpId === 'KP0001') {
      return { code: 0, data: [{ ...questionDetail, questionText: ocrStem }], timestamp: Date.now() }
    }
    return { code: 0, data: [
      { qId: `Q_MOCK_${kpId}_1`, primaryKpId: kpId, questionType: '单选', questionText: `【mock】${kpId} 基础题题干`, difficulty: 1 },
      { qId: `Q_MOCK_${kpId}_2`, primaryKpId: kpId, questionType: '单选', questionText: `【mock】${kpId} 进阶题题干`, difficulty: 2 }
    ], timestamp: Date.now() }
  }
  if (/^\/api\/questions\/[^/]+\/answer$/.test(pathname)) {
    const qId = decodeURIComponent(pathname.split('/').at(-2))
    return { code: 0, data: qId === 'Q_0302' ? nextAnswer : qId === 'Q_0303' ? thirdAnswer : answer, timestamp: Date.now() }
  }
  if (/^\/api\/questions\/[^/]+$/.test(pathname)) {
    const qId = decodeURIComponent(pathname.split('/').pop())
    return { code: 0, data: qId === 'Q_0302' ? nextQuestionDetail : qId === 'Q_0303' ? thirdQuestionDetail : questionDetail, timestamp: Date.now() }
  }
  return { code: 0, data: null, timestamp: Date.now() }
}

const STUDENT = [['today','/today'],['diagnosis','/diagnosis'],['error-book','/error-book'],['portrait','/portrait'],['plan','/plan'],['knowledge-graph','/knowledge-graph'],['practice','/practice'],['profile','/profile']]
const TEACHER = [['teacher-reviews','/teacher/reviews'],['teacher-class','/teacher/class']]

// ---------------- 启动与断言 ----------------
// 只保留 Vite 依赖重优化相关行：首次挂载懒加载路由会触发整页 reload，是挂载超时的已知诱因
const viteNotices = []
const viteOutput = []
let lastViteNoticeAt = Date.now()
function recordViteOutput(chunk) {
  for (const line of String(chunk).split(/\r?\n/)) {
    const text = line.trim()
    if (text) viteOutput.push(text)
  }
  if (viteOutput.length > 60) viteOutput.splice(0, viteOutput.length - 60)
  captureViteNotice(chunk)
}
function captureViteNotice(chunk) {
  for (const line of String(chunk).split(/\r?\n/)) {
    const text = line.trim()
    if (!text) continue
    if (/new dependencies optimized|optimized dependencies changed|reloading/i.test(text)) {
      viteNotices.push(text)
      lastViteNoticeAt = Date.now()
      if (viteNotices.length > 30) viteNotices.shift()
    }
  }
}

/** 杀掉 shell 启动的子进程树：Windows 上 server.kill() 只杀 cmd，Vite 仍活着会让 npm run e2e 挂住 */
async function killTree(child) {
  if (!child || !child.pid || child.killed) return
  if (process.platform === 'win32') {
    await new Promise((resolve) => {
      const killer = spawn('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore' })
      killer.on('exit', resolve)
      killer.on('error', resolve)
    })
    return
  }
  try { child.kill('SIGKILL') } catch { /* 已退出 */ }
}

async function ensureServer() {
  try {
    const res = await fetch(BASE, { signal: AbortSignal.timeout(1500) })
    if (res.ok) {
      // 并行会话可能占用同一端口：复用后对方退出会让本脚本出现 ERR_CONNECTION_REFUSED。
      // 本地多次复跑用 E2E_PORT 指定独立端口；CI 是隔离 runner，默认端口可用。
      console.log(`检测到 ${BASE} 已有服务：复用该进程（未由本脚本启动），端口冲突会污染结果`)
      return null
    }
  } catch { /* not running */ }
  const child = spawn('npm', ['run', 'dev', '--', '--port', PORT, '--strictPort'], {
    cwd: process.cwd(), stdio: ['ignore', 'pipe', 'pipe'], shell: true
  })
  child.stdout?.on('data', (chunk) => recordViteOutput(chunk))
  child.stderr?.on('data', (chunk) => recordViteOutput(chunk))
  child.on('exit', (code, signal) => console.log(`VITE 进程退出：code=${code} signal=${signal}`))
  for (let i = 0; i < 60; i++) {
    await new Promise(r => setTimeout(r, 500))
    try {
      const res = await fetch(BASE, { signal: AbortSignal.timeout(1000) })
      if (res.ok) return child
    } catch { /* retry */ }
  }
  await killTree(child)
  throw new Error('Vite 未能在 30s 内启动')
}

// 冷启动依赖预构建预算：只在浏览器打开前预取入口模块用，不是断言超时。
// 冷缓存首访时 Vite 会阻塞模块请求直到依赖优化完成（负载高时可超过 Playwright 默认 30s 导航超时），
// 因此把这段等待放到 Node 侧、用独立预算吸收，避免它落进 page.goto 的导航超时。
const PREWARM_BUDGET_MS = Number(process.env.E2E_PREWARM_BUDGET_MS || 120000)
const prewarmLog = []
async function prewarmModules() {
  const started = Date.now()
  for (const target of prewarmTargets(fs.readdirSync('src/views'))) {
    const t0 = Date.now()
    try {
      const res = await fetch(BASE + target, { signal: AbortSignal.timeout(PREWARM_BUDGET_MS) })
      const body = await res.text()
      prewarmLog.push(`${target} status=${res.status} bytes=${body.length} 耗时=${Date.now() - t0}ms`)
    } catch (e) {
      prewarmLog.push(`${target} 失败：${e.message} 耗时=${Date.now() - t0}ms`)
    }
    console.log('冷启动预取：', prewarmLog[prewarmLog.length - 1])
  }
  // 依赖优化完成以 VITE 日志为准：出现新日志后再等静默 3s（最多 60s）
  const deadline = Date.now() + 60000
  let lastLen = viteNotices.length
  let lastChange = Date.now()
  while (Date.now() < deadline) {
    if (viteNotices.length !== lastLen) {
      lastLen = viteNotices.length
      lastChange = Date.now()
    }
    if (Date.now() - lastChange >= 3000) break
    await sleep(300)
  }
  console.log(`冷启动预取完成：总耗时 ${Date.now() - started}ms，VITE 依赖优化日志 ${viteNotices.length} 条`)
}

const results = []
function check(name, condition, detail = '') {
  results.push({ name, pass: !!condition, detail })
  if (!condition) console.log('FAIL:', name, detail)
}
const sleep = (ms) => new Promise(r => setTimeout(r, ms))

// ---------------- 整页 reload 监控与失败现场 ----------------
// load 只在文档级加载时触发，SPA 的 router.push 不会触发；用它区分“整页 reload”与普通路由跳转
const pageStates = []
const reloadEvents = []
let currentStage = '启动'
function setStage(name) {
  currentStage = name
  console.log('阶段：', name)
}

function watchPage(page, label) {
  const state = {
    page, label, loads: [], lastLoadAt: 0, lastNavAt: 0,
    watching: false, violations: [], consoleErrors: [], pageErrors: []
  }
  page.on('load', () => {
    const record = { at: Date.now(), iso: new Date().toISOString(), url: page.url(), phase: currentStage }
    recordLoad(state, record, reloadEvents)
    // 用 Navigation Timing 区分「整页 reload」与「普通导航」（同 URL 重新 goto 不算 reload）
    page.evaluate(() => {
      const nav = performance.getEntriesByType('navigation')[0]
      return nav ? nav.type : ''
    }).then((type) => { record.navType = type }).catch(() => {})
  })
  page.on('framenavigated', (frame) => {
    if (frame === page.mainFrame()) state.lastNavAt = Date.now()
  })
  page.on('console', (message) => {
    if (message.type() === 'error') state.consoleErrors.push(message.text())
  })
  page.on('pageerror', (error) => state.pageErrors.push(error.message))
  pageStates.push(state)
  return state
}

function pageStateOf(page) {
  return pageStates.find((state) => state.page === page) || watchPage(page, '未登记页面')
}

/** 断言期间发生整页 reload：该段直接判红（重试吸收不能当成没事） */
function finalizeReloadViolations() {
  reportReloads(pageStates, check)
}

async function capturePageState(page) {
  return page.evaluate(() => {
    const main = document.querySelector('#main-content')
    return {
      url: location.href,
      readyState: document.readyState,
      domNodes: document.querySelectorAll('*').length,
      mainChildren: main ? main.children.length : -1,
      skeleton: document.querySelectorAll('.el-skeleton').length,
      text: (document.body?.innerText || '').replace(/\s+/g, ' ').slice(0, 300)
    }
  }).catch((err) => ({ evalError: err.message }))
}

/** 失败也要留下现场：partial 报告 + failure.png + 卡住的路由/DOM/控制台/导航序列 */
// 从脚本自身抽取断言名，得到「未跑完的用例清单」（断言名是字面量，可直接静态收集）
const staticCaseNames = [...new Set([...fs.readFileSync(new URL(import.meta.url), 'utf8').matchAll(/check\('([^']+)'/g)].map((m) => m[1]))]
async function writeFailureArtifacts(error) {
  const pages = []
  for (const state of pageStates) {
    if (state.page.isClosed()) continue
    pages.push({
      label: state.label,
      ...(await capturePageState(state.page)),
      navigations: state.loads.map((r) => `${r.iso} ${r.url}（${r.phase}）`),
      reloadViolations: state.violations,
      consoleErrors: state.consoleErrors.slice(-10),
      pageErrors: state.pageErrors.slice(-10)
    })
  }
  const report = {
    base: BASE,
    partial: true,
    failedAt: new Date().toISOString(),
    stage: currentStage,
    error: String((error && error.stack) || error),
    completedChecks: results.map((r) => r.name),
    passedChecks: results.filter((r) => r.pass).map((r) => r.name),
    failedChecks: results.filter((r) => !r.pass),
    notRunChecks: staticCaseNames.filter((name) => !results.some((r) => r.name === name)),
    staticCaseCount: staticCaseNames.length,
    notRunNote: `阶段「${currentStage}」之后的断言未执行（以阶段标记为界；清单来自脚本内断言名静态收集）`,
    vite: { output: viteOutput.slice(-20), notices: viteNotices.slice(-20), prewarm: prewarmLog.slice(-5) },
    reloadViolations: reloadEvents.map((v) => `${v.iso} ${v.url}（${v.phase}）`),
    pages
  }
  fs.writeFileSync(path.join(OUT, 'e2e-report.json'), JSON.stringify(report, null, 2), 'utf8')
  const target = pageStates.map((state) => state.page).find((page) => !page.isClosed())
  if (target) {
    await target.screenshot({ path: path.join(OUT, 'failure.png'), fullPage: true })
      .catch(async () => target.screenshot({ path: path.join(OUT, 'failure.png') }).catch(() => {}))
  }
  console.log('FAIL-REPORT:', path.join(OUT, 'e2e-report.json'))
  console.log('FAIL-SHOT:', path.join(OUT, 'failure.png'))
}

// 兜底：任何一步卡死也要留下现场（CI 的 job 级超时不会产出 artifact）
// 预算必须小于 .github/workflows/ci.yml 中「前端 E2E」job 的 timeout-minutes（20），
// 留 2 分钟给写报告/截图/上传 artifact；调大 ci.yml 超时前不要只改这里。
// 本地可用 E2E_WATCHDOG_MS 覆盖（可上调，做故障演练时可下调）。
const WATCHDOG_MS = Number(process.env.E2E_WATCHDOG_MS || 18 * 60 * 1000)
setTimeout(() => {
  ;(async () => {
    console.error(`E2E 看门狗触发：${WATCHDOG_MS}ms 未结束，当前阶段=${currentStage}`)
    await writeFailureArtifacts(new Error(`看门狗超时：阶段「${currentStage}」卡住超过 ${WATCHDOG_MS}ms`)).catch(() => {})
    process.exit(1)
  })()
}, WATCHDOG_MS).unref?.()

/** 轮询等待条件成立：冷启动/首次编译时固定 sleep 不可靠 */
async function waitFor(fn, timeout = 12000, interval = 250) {
  const start = Date.now()
  let last
  while (Date.now() - start < timeout) {
    try {
      last = await fn()
      if (last) return true
    } catch (e) {
      last = e
    }
    await sleep(interval)
  }
  return false
}

/** 轮询直到条件成立，并带回等待耗时与实际值（超时也返回，便于写进 FAIL detail） */
async function waitForDetail(fn, timeout = 12000, interval = 250) {
  const started = Date.now()
  let last
  while (Date.now() - started < timeout) {
    try {
      last = await fn()
      if (last) return { ok: true, waitedMs: Date.now() - started, value: last }
    } catch (e) {
      last = e.message
    }
    await sleep(interval)
  }
  return { ok: false, waitedMs: Date.now() - started, value: last }
}

const OPEN_QUIET_MS = 800     // 最后一次导航/加载后需静默的时长（事件驱动，不用固定检测窗）
const OPEN_MAX_ATTEMPTS = 3   // 重开上限（与之前一致）
const OPEN_MAX_RELOADS = 2    // 单次 open 允许吸收的整页 reload 上限：只够冷缓存依赖预构建那一次

/** 等文档 readyState=complete，且最后一次导航后静默 OPEN_QUIET_MS */
async function waitDocumentQuiet(page, state, timeout = 15000) {
  const deadline = Date.now() + timeout
  while (Date.now() < deadline) {
    const ready = await page.evaluate(() => document.readyState === 'complete').catch(() => false)
    const last = Math.max(state.lastLoadAt, state.lastNavAt)
    if (ready && Date.now() - last >= OPEN_QUIET_MS) return true
    await sleep(100)
  }
  return false
}

/**
 * 打开页面：挂载 + 骨架结束 + 文档静默。
 * 冷缓存 Vite 依赖预构建会造成整页 reload：只允许在重开里吸收并记录次数/时间戳；
 * 重开耗尽或 reload 超过上限 → 显式失败，绝不静默放行。
 */
async function open(page, pathname) {
  const state = pageStateOf(page)
  state.watching = false
  const attempts = []
  const reloads = []
  let lastStable = false
  for (let attempt = 1; attempt <= OPEN_MAX_ATTEMPTS; attempt++) {
    const started = Date.now()
    const startedIso = new Date(started).toISOString()
    const attemptStart = state.loads.length
    try {
      await page.goto(BASE + pathname, { waitUntil: 'domcontentloaded' })
      await page.waitForLoadState('load')
    } catch (e) {
      attempts.push({ attempt, startedIso, reloads: [], navError: String(e.message).split('\n')[0] })
      console.log(`OPEN 导航失败：${pathname} 第 ${attempt} 次尝试：${String(e.message).split('\n')[0]}`)
      await sleep(300)
      continue
    }
    try {
      // 单一真实信号：路由组件根节点出现。reload 期间 waitForFunction 会跨导航重试，
      // 不必再单独等 #main-content（它只是外壳，壳在而内容空正是懒加载/重载的典型形态）。
      await page.waitForFunction(
        () => {
          const main = document.querySelector('#main-content')
          return !!main && !!main.querySelector('.page, .state-code, .el-result, .el-empty')
        },
        null,
        { timeout: 30000 }
      )
      await page
        .waitForFunction(() => !document.querySelector('.el-skeleton'), null, { timeout: 10000 })
        .catch(() => {})
    } catch (e) {
      await sleep(100) // 等 load 事件里的 Navigation Timing 探测落定
      // 挂载信号失败前已经发生的 reload 也必须计数，否则“挂载前刷 3 次”会被漏掉吞绿
      const attemptReloads = state.loads.slice(attemptStart).filter((r) => r.navType === 'reload')
      reloads.push(...attemptReloads)
      reloadEvents.push(...attemptReloads)
      attempts.push({ attempt, startedIso, reloads: attemptReloads.map((r) => r.iso), mountError: String(e.message).split('\n')[0] })
      const pageState = await capturePageState(page)
      for (const line of viteNotices.slice(-5)) console.error('VITE:', line)
      throw new Error(
        `页面未挂载：${pathname}（${Date.now() - started}ms） reason=${e.message} ` +
        `reload=${reloads.length} 次（${reloads.map((r) => r.iso).join(', ')}） ` +
        `state=${JSON.stringify(pageState)} load=${JSON.stringify(state.loads.slice(-5))} ` +
        `errors=${JSON.stringify(state.pageErrors.slice(-3))}`
      )
    }
    lastStable = await waitDocumentQuiet(page, state)
    await sleep(100) // 等 load 事件里的 Navigation Timing 探测落定
    // reload 判定用 Navigation Timing：type=reload 才算，重定向/重复 goto 不算
    const attemptReloads = state.loads.slice(attemptStart).filter((r) => r.navType === 'reload')
    attempts.push({ attempt, startedIso, reloads: attemptReloads.map((r) => r.iso) })
    reloads.push(...attemptReloads)
    reloadEvents.push(...attemptReloads)
    if (lastStable && attemptReloads.length === 0) {
      state.watching = true
      return
    }
    if (attemptReloads.length) {
      console.log(
        `OPEN 重开：${pathname} 第 ${attempt} 次尝试检测到 ${attemptReloads.length} 次整页 reload（` +
        `${attemptReloads.map((r) => r.iso).join(', ')}）`
      )
    }
    if (reloads.length > OPEN_MAX_RELOADS) break
    await sleep(300)
  }
  state.watching = true
  throw new Error(
    `页面反复整页 reload：${pathname}，${attempts.length} 次重开未拿到“零 reload 的稳定文档”；` +
    `reload 共 ${reloads.length} 次（${reloads.map((r) => r.iso).join(', ')}）；` +
    `最后一次加载后稳定=${lastStable}；attempts=${JSON.stringify(attempts)}`
  )
}

/** 登录页不在 #main-content 内，单独等登录卡片；pathname 供预热 /login 与带 redirect 的变体 */
async function openLogin(page, pathname = '/login') {
  const state = pageStateOf(page)
  state.watching = false
  const started = Date.now()
  const attemptStart = state.loads.length
  await page.goto(BASE + pathname, { waitUntil: 'domcontentloaded' })
  await page.waitForLoadState('load')
  await page.waitForSelector('.login-page .login-card', { timeout: 30000 })
  const stable = await waitDocumentQuiet(page, state)
  await sleep(100)
  // 登录页是最先打开的页面，冷启动 reload 与“挂载后自刷”都先落在这里，必须同样计数
  const loginReloads = state.loads.slice(attemptStart).filter((r) => r.navType === 'reload')
  reloadEvents.push(...loginReloads)
  if (loginReloads.length) {
    console.log(`OPEN 登录页 ${pathname} 检测到 ${loginReloads.length} 次整页 reload（${loginReloads.map((r) => r.iso).join(', ')}）`)
  }
  state.watching = true
  if (loginReloads.length > OPEN_MAX_RELOADS || !stable) {
    throw new Error(
      `登录页反复整页 reload：${pathname}（${Date.now() - started}ms），reload 共 ${loginReloads.length} 次` +
      `（${loginReloads.map((r) => r.iso).join(', ')}）；最后一次加载后稳定=${stable}`
    )
  }
  await sleep(150)
}

/** 填日期框：空 input 的 value 不渲染，axe color-contrast 扫不到文字色 */
async function fillExportDates(page) {
  const inputs = page.locator('.export-date')
  const count = await inputs.count()
  for (let i = 0; i < count; i++) {
    await inputs.nth(i).fill(i === 0 ? '2026-10-01' : '2026-11-03')
  }
  await sleep(150)
}

/** 动态数据断言：轮询到条件成立或超时 */
async function checkNext(name, fn, detail = '', timeout = 12000) {
  const ok = await waitFor(fn, timeout)
  check(name, ok, ok ? detail : `${detail}${detail ? ' | ' : ''}等待超时 ${timeout}ms`)
}

function contrastRatio(foreground, background) {
  const channels = (value) => {
    const values = value.match(/[\d.]+/g).slice(0, 3).map(Number)
    return value.startsWith('color(') ? values.map((channel) => channel * 255) : values
  }
  const luminance = (value) => {
    const [r, g, b] = channels(value).map((channel) => {
      const normalized = channel / 255
      return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4
    })
    return r * 0.2126 + g * 0.7152 + b * 0.0722
  }
  const a = luminance(foreground)
  const b = luminance(background)
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
}

/** 实体主按钮必须同时通过默认与 hover 对比度；渐变无法证明最差端点，按失败处理 */
async function primaryButtonContrast(page) {
  const button = page.locator('.el-button--primary:not(.is-plain):not(.is-link):not(.is-text):visible').first()
  if (!await button.count()) return null
  const read = async () => button.evaluate((element) => {
    const style = getComputedStyle(element)
    return { foreground: style.color, background: style.backgroundColor, image: style.backgroundImage }
  })
  const ratio = (style) => style.image === 'none' ? contrastRatio(style.foreground, style.background) : 0
  const normalStyle = await read()
  const normal = ratio(normalStyle)
  await button.hover()
  await sleep(220)
  const hoverStyle = await read()
  const hover = ratio(hoverStyle)
  return { ratio: Math.min(normal, hover), normalStyle, hoverStyle }
}

async function newContext(browser, role, theme, viewport, options = {}) {
  const { token = true, storedRole = role, hasTouch = false } = options
  const ctx = await browser.newContext({ viewport, locale: 'zh-CN', hasTouch })
  await ctx.addInitScript(({ role, theme, token, storedRole }) => {
    if (token) localStorage.setItem('satoken', 'mock')
    localStorage.setItem('zhixue_user', JSON.stringify({ userId: role === 'TEACHER' ? 1 : 2, username: 'u', realName: 'x', role: storedRole }))
    localStorage.setItem('zhixue-theme', theme)
  }, { role, theme, token, storedRole })
  await ctx.route('**/*', async (route) => {
    const u = new URL(route.request().url())
    if (u.pathname.startsWith('/api/')) {
      // 故障注入/延迟开关：仅供新增门禁断言使用，默认全部关闭
      if (route.request().method() === 'GET' && u.pathname === '/api/questions'
          && questionsFailKp && u.searchParams.get('kpId') === questionsFailKp) {
        await route.fulfill({
          status: 500, contentType: 'application/json',
          body: JSON.stringify({ code: 50000, message: '服务暂不可用', timestamp: Date.now() })
        })
        return
      }
      if (route.request().method() === 'GET' && /^\/api\/teacher\/students\/\d+\/learning-records$/.test(u.pathname)
          && learningRecordsDelayUserId === Number(u.pathname.split('/')[4])) {
        await sleep(1200)
      }
      if (route.request().method() === 'GET' && u.pathname === '/api/error/tasks/OCR1' && ocrTaskDelayMs) {
        ocrTaskRequestCount += 1
        ocrTaskInFlight += 1
        ocrTaskMaxConcurrent = Math.max(ocrTaskMaxConcurrent, ocrTaskInFlight)
        try {
          await sleep(ocrTaskDelayMs)
        } finally {
          ocrTaskInFlight -= 1
        }
      }
      if (route.request().method() === 'POST' && u.pathname === '/api/error/records') {
        lastErrorRecordPayload = route.request().postDataJSON()
      }
      if (route.request().method() === 'GET' && u.pathname === '/api/questions') {
        await sleep(300)
      }
      if (route.request().method() === 'GET' && u.pathname === '/api/recommendations' && recommendationDelayMs) {
        await sleep(recommendationDelayMs)
      }
      if (route.request().method() === 'POST' && u.pathname === '/api/practices/start') {
        lastStartPayload = route.request().postDataJSON()
      }
      if (route.request().method() === 'POST' && u.pathname === '/api/practices') {
        lastPracticePayload = route.request().postDataJSON()
      }
      if (route.request().method() === 'POST' && /^\/api\/plans\/\d+\/checkin$/.test(u.pathname)) {
        const payload = route.request().postDataJSON()
        if (payload.answered) {
          for (const plan of plans) {
            const item = plan.items.find((entry) => entry.qId === payload.qId)
            if (item && !item.isDone) {
              item.isDone = true
              plan.doneCount += 1
              plan.status = plan.items.every((entry) => entry.isDone) ? 'DONE' : 'PENDING'
            }
          }
        }
      }
      if (route.request().method() === 'GET' && u.pathname === '/api/teacher/reviews/export') {
        // 导出超限闭环：未设日期 → 40000 提示；设了起止日期 → 返回 CSV（证明提示可执行）
        const hasRange = u.searchParams.get('from') && u.searchParams.get('to')
        if (!hasRange) {
          await route.fulfill({
            status: 200, contentType: 'application/json',
            body: JSON.stringify({ code: 40000, message: '导出数据过大（50001 行，上限 50000），请设置导出的起止日期缩小筛选范围后重试', timestamp: Date.now() })
          })
        } else {
          await route.fulfill({
            status: 200, contentType: 'text/csv;charset=UTF-8',
            body: '\uFEFF留痕ID,讲解ID\r\n1,EXP001\r\n'
          })
        }
      } else if (route.request().method() === 'POST' && u.pathname === '/api/diagnosis/explain') {
        explainRequestCount += 1
        const body = [
          'event:meta\ndata:{"explainId":"EXPAUTO"}',
          'event:source\ndata:{"kpId":"KP0001","textbookPage":"P34","title":"概念"}',
          'event:delta\ndata:{"text":"本题讲解：先找连接条件。"}',
          'event:done\ndata:{"explainId":"EXPAUTO","latencyMs":10}',
          ''
        ].join('\n\n')
        await route.fulfill({ status: 200, contentType: 'text/event-stream', body })
      } else {
        await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(reply(route.request().method(), u.pathname, role, u.search)) })
      }
    } else {
      await route.continue()
    }
  })
  // 每个页面统一挂 reload 监控：open 期间允许重开吸收，open 返回后的整页 reload 一律判红
  let pageNo = 0
  const rawNewPage = ctx.newPage.bind(ctx)
  ctx.newPage = async () => {
    const page = await rawNewPage()
    watchPage(page, `${role}/${theme}#${++pageNo}`)
    return page
  }
  return ctx
}

/** 图谱文字只统计首屏内真实可见的 SVG 标签；碰撞按屏幕包围盒相交面积判定 */
async function graphLabelAudit(page) {
  return page.evaluate(() => {
    const labels = Array.from(document.querySelectorAll('.node-label, .chapter-label')).map((element) => {
      const rect = element.getBoundingClientRect()
      const style = getComputedStyle(element)
      return {
        text: element.textContent.trim(),
        left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom,
        visible: style.display !== 'none' && style.visibility !== 'hidden'
          && rect.width > 0 && rect.height > 0
          && rect.top >= 0 && rect.bottom <= innerHeight && rect.left >= 0 && rect.right <= innerWidth
      }
    }).filter(label => label.visible && label.text)
    let overlapPairs = 0
    for (let i = 0; i < labels.length; i++) {
      for (let j = i + 1; j < labels.length; j++) {
        const width = Math.min(labels[i].right, labels[j].right) - Math.max(labels[i].left, labels[j].left)
        const height = Math.min(labels[i].bottom, labels[j].bottom) - Math.max(labels[i].top, labels[j].top)
        if (width > 1 && height > 1) overlapPairs++
      }
    }
    return {
      sourceKnowledgePoints: document.querySelectorAll('.node-tag').length,
      renderedKnowledgeNodes: document.querySelectorAll('.graph-node').length,
      renderedChapterNodes: document.querySelectorAll('.chapter-node').length,
      visibleLabels: labels.length,
      overlapPairs
    }
  })
}

/** 移动端触控与横向溢出审计；返回越界元素样本 */
async function mobileAudit(page) {
  return page.evaluate(() => {
    const MIN_TOUCH = 43.5 // 用 43.5 而非 44：避免 DPR 换算把 43.6px 误判成不达标
    const els = Array.from(document.querySelectorAll('button, a, input, select, [role="button"]'))
    let small = 0
    const sample = []
    for (const el of els) {
      // 图谱 SVG 知识点/章节节点随画布缩放，无法稳定达到 44px；由章下拉与下方清单提供等价目标
      if (el.matches('.el-select__input, .graph-node, .chapter-node')) continue
      const r = el.getBoundingClientRect()
      if (r.width === 0 || r.height === 0) continue
      if (r.width < MIN_TOUCH || r.height < MIN_TOUCH) {
        small++
        if (sample.length < 5) {
          const cls = Array.from(el.classList).slice(0, 2).join('.')
          sample.push(`${el.tagName.toLowerCase()}${cls ? '.' + cls : ''}:${r.width.toFixed(1)}x${r.height.toFixed(1)}`)
        }
      }
    }
    return { small, sample, overflow: document.documentElement.scrollWidth > window.innerWidth + 1 }
  })
}

async function axeScan(page) {
  // Vite 首次访问新依赖时可能整页 reload，导致执行上下文被销毁：重试两次
  let lastError
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      await page.waitForLoadState('load').catch(() => {})
      await page.addScriptTag({ content: axeSource })
      const result = await page.evaluate(async () => {
        // @ts-ignore
        return await axe.run(document, { runOnly: ['wcag2a', 'wcag2aa', 'wcag21aa', 'wcag22aa'] })
      })
      const violations = result.violations.filter(v => ['serious', 'critical'].includes(v.impact))
      if (violations.length === 0) return []
      const readiness = await page.evaluate(() => {
        const animations = document.getAnimations()
        return {
          documentReadyState: document.readyState,
          fontsReady: document.fonts.status === 'loaded',
          animationCount: animations.length,
          animationsFinished: animations.every(animation => animation.playState === 'finished'),
          skeletonEnded: !document.querySelector('.el-skeleton')
        }
      })
      const pageName = new URL(page.url()).pathname.replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, '') || 'root'
      const screenshot = `axe-${pageName}-${Date.now()}.png`
      await page.screenshot({ path: path.join(OUT, screenshot), fullPage: true })
      return violations.map(v => ({
        id: v.id,
        impact: v.impact,
        description: v.description,
        help: v.help,
        helpUrl: v.helpUrl,
        nodes: v.nodes.length,
        details: v.nodes.map(n => ({
          target: n.target,
          html: n.html,
          failureSummary: n.failureSummary,
          any: n.any,
          all: n.all,
          none: n.none
        })),
        evidence: { screenshot, readiness }
      }))
    } catch (e) {
      lastError = e
      // 页面被 reload 后重新等待内容挂载，避免扫到空白页
      await page.waitForSelector('#main-content .page', { timeout: 8000 }).catch(() => {})
      await page.waitForFunction(() => !document.querySelector('.el-skeleton'), null, { timeout: 8000 }).catch(() => {})
      await sleep(800)
    }
  }
  throw lastError
}

/** 断言用到的所有页面路径：预热清单从这里派生，不再手工维护 */
// 断言里 open() 实际打开的带参与别名路径（与断言同源）；新增断言路径时同步到此，
// 覆盖率会打印“未覆盖 N”，漏掉就会在日志里暴露，而不是靠人工记忆。
const EXTRA_ASSERTED_PATHS = ['/not-exist', '/knowledge-graph?kpId=KP0012', '/diagnosis?explainId=EXP004']
function assertedPaths() {
  return [...new Set([
    ...STUDENT.map(([, pathname]) => pathname),
    ...TEACHER.map(([, pathname]) => pathname),
    '/teacher', '/403', '/404',
    ...EXTRA_ASSERTED_PATHS
  ])].sort()
}
// 登录页单独走 openLogin；redirect 变体也必须预热（守卫会带 redirect 回登录）
const LOGIN_PATHS = ['/login', '/login?redirect=/teacher']

/**
 * 预热路由：冷缓存 Vite 首访懒加载路由时会做依赖预构建，完成瞬间整页 reload。
 * reload 若落在断言期间，Playwright 读到的是空白/骨架 DOM（#55 图谱、#61 评阅队列均因此翻红）。
 * 预热清单由 assertedPaths() 派生，并打印覆盖率与捕获到的 reload 次数/时间戳。
 */
async function warmUpRoutes() {
  const asserted = assertedPaths()
  const reloadStart = reloadEvents.length
  const pools = [
    { role: 'STUDENT', paths: asserted },
    { role: 'TEACHER', paths: asserted },
    { role: 'STUDENT', paths: LOGIN_PATHS, token: false, login: true }
  ]
  for (const pool of pools) {
    const ctx = await newContext(browser, pool.role, 'glass', { width: 1440, height: 900 },
      { token: pool.token !== false })
    const page = await ctx.newPage()
    for (const pathname of pool.paths) {
      if (pool.login) await openLogin(page, pathname)
      else await open(page, pathname)
    }
    await ctx.close()
  }
  const warmReloads = reloadEvents.slice(reloadStart)
  const covered = new Set(pools.flatMap((pool) => pool.paths))
  const missing = [...asserted, ...LOGIN_PATHS].filter((pathname) => !covered.has(pathname))
  console.log(
    `预热覆盖：断言路径 ${asserted.length}/${asserted.length}，登录路径 ${LOGIN_PATHS.length}/${LOGIN_PATHS.length}` +
    `，未覆盖 ${missing.length}${missing.length ? '（' + missing.join(', ') + '）' : ''}`
  )
  console.log(
    `预热捕获整页 reload ${warmReloads.length} 次` +
    (warmReloads.length
      ? '：' + warmReloads.map((r) => `${r.iso} @${r.url}`).join(' | ')
      : '（本轮冷缓存下 0 次 reload；预热未被触发的场景仍需保留统计输出）')
  )
  const viteReloads = viteNotices.filter((line) => /optimized dependencies changed|reloading/i.test(line)).length
  console.log(
    `VITE 日志报告 reload ${viteReloads} 次；页面 load 事件捕获 ${warmReloads.length} 次` +
    `（落在下一次 goto 的首个 load 之前的那部分只计入 VITE 日志，用于交叉核对）`
  )
  for (const line of viteNotices.slice(-10)) console.log('VITE 预热期：', line)
  // 预构建 reload 可能延续到预热末尾：等 VITE 日志静默 3s（最多 15s）再进入正式断言
  const settleStart = Date.now()
  while (Date.now() - lastViteNoticeAt < 3000 && Date.now() - settleStart < 15000) await sleep(300)
}

async function verifyRecordOnlyRetry(browser) {
  const ctx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 })
  const attempts = []
  try {
    const page = await ctx.newPage()
    await page.route('**/api/plans/*/checkin', async route => {
      attempts.push(route.request().postDataJSON())
      const data = { verified: false, duplicate: true, isCorrect: null, practiceId: null }
      const body = attempts.length === 1 ? { code: 50000, message: '模拟回执中断' } : { code: 0, data }
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) })
    })
    await open(page, '/plan')
    await page.getByRole('button', { name: '去打卡' }).first().click()
    for (let i = 0; i < 2; i++) {
      await page.getByRole('button', { name: '仅记录进度（未作答）' }).click()
      const sent = page.waitForResponse(res => res.url().endsWith('/checkin'))
      await page.locator('.el-message-box').getByRole('button', { name: '仅记录', exact: true }).click()
      await sent
      await page.locator('.el-message-box').waitFor({ state: 'hidden' })
    }
    await page.locator('.practice-drawer.open').waitFor({ state: 'hidden' })
    check('进度回执中断后重试复用同一令牌', attempts.length === 2 && attempts.every(x =>
      !x.answered && x.qId === attempts[0].qId && x.clientToken && x.clientToken === attempts[0].clientToken))
  } finally {
    await ctx.close()
  }
}

const server = await ensureServer()
setStage('冷启动预取')
await prewarmModules()
const browser = await chromium.launch({ channel: 'msedge', headless: true })

// 单例复现模式只用于诊断；正常 npm run e2e 的全量用例与断言不变。
if (process.env.TEACHER_AXE_ONLY === '1') {
  const targetA11y = []
  const teacherAxeCtx = await newContext(browser, 'TEACHER', 'glass', { width: 390, height: 844 })
  const teacherAxePage = await teacherAxeCtx.newPage()
  await open(teacherAxePage, '/teacher')
  await sleep(300)
  const violations = await axeScan(teacherAxePage)
  targetA11y.push({ theme: 'glass', page: 'mobile-teacher-overview', violations })
  check('a11y/mobile/teacher-overview', violations.length === 0, JSON.stringify(violations))
  fs.writeFileSync(path.join(OUT, 'e2e-report.json'), JSON.stringify({ base: BASE, results, a11y: targetA11y }, null, 2), 'utf8')
  const failed = results.filter(r => !r.pass)
  console.log(`E2E: ${results.length - failed.length}/${results.length} passed`)
  console.log(`a11y: ${targetA11y.filter(a => a.violations.length === 0).length}/${targetA11y.length} pages clean`)
  console.log('REPORT:', path.join(OUT, 'e2e-report.json'))
  await teacherAxeCtx.close()
  await browser.close()
  await killTree(server)
  process.exit(failed.length ? 1 : 0)
}

try {
  // 冷缓存 Vite 的依赖预构建 reload 必须先被消化掉，否则会打断断言（见 warmUpRoutes 注释）
  setStage('预热')
  await warmUpRoutes()

  setStage('属性回归')
  await verifyRecordOnlyRetry(browser)
  await viewProperties({ browser, newContext, open, check, plans, portrait, errorPage, reviewsPage })
  for (const theme of ['glass', 'glass-dark']) {
    const ctx = await newContext(browser, 'STUDENT', theme, { width: 1280, height: 844 })
    try {
      const probe = await ctx.newPage()
      await layoutProperties({ page: probe, open, check, theme })
      if (theme === 'glass') {
        await transportProperties(probe, check)
        await requestProperties(probe, check, open)
      }
    } finally {
      await ctx.close()
    }
  }

  // ---------- 学生桌面 ----------
  setStage('学生桌面')
  const diagnosisCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1280, height: 844 })
  try {
    await diagnosisProperties(await diagnosisCtx.newPage(), check, open)
  } finally {
    await diagnosisCtx.close()
  }

  const studentCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 })
  const page = await studentCtx.newPage()
  const runtimeLogs = []
  page.on('pageerror', (error) => runtimeLogs.push(`pageerror: ${error.message}`))
  page.on('framenavigated', (frame) => {
    if (frame === page.mainFrame()) runtimeLogs.push(`nav: ${frame.url()}`)
  })
  page.on('console', (message) => {
    if (message.type() === 'error') runtimeLogs.push(`console: ${message.text()}`)
  })

  // 首次进入懒加载诊断路由可能触发 Vite 整页 reload；先让路由与依赖就绪，再开始业务动线。
  await open(page, '/diagnosis')
  await open(page, '/today')
  await checkNext('今日：主结论存在', async () => {
    const titleCount = await page.locator('.hero-title').count()
    const reason = await page.locator('.due-card .due-reason').innerText().catch(() => '')
    const duePrimary = await page.locator('.due-card .el-button--primary').count()
    return titleCount === 1 && reason.includes('距上次答对 41 天，已过半衰期 + 概念混淆型错误') && duePrimary === 0
  })
  await checkNext('今日：一个主动作', async () => {
    const heroPrimary = await page.locator('.hero-actions .el-button--primary').count()
    const recommendationPrimary = await page.locator('.rec-card .el-button--primary').count()
    const visiblePrimary = await page.locator('.el-button--primary:visible').count()
    return heroPrimary === 1 && recommendationPrimary === 0 && visiblePrimary === 1
  })
  const practiceOrder = []
  const trackPractice = request => {
    const path = new URL(request.url()).pathname
    if (path.endsWith('/answer') || path === '/api/practices') practiceOrder.push(path)
  }
  page.on('request', trackPractice)
  await page.locator('.rec-card').first().getByRole('button', { name: '开始练习' }).click()
  await page.locator('.practice-drawer.open').waitFor()
  await page.locator('.practice-drawer .el-radio').first().click()
  await page.getByRole('button', { name: '查看参考答案' }).click()
  await page.locator('.answer-panel').waitFor()
  check('核对首答阶段不请求或显示参考答案', practiceOrder.length === 0 && await page.locator('.answer-panel .answer').count() === 0)
  recommendationDelayMs = 500
  await page.getByRole('button', { name: '提交本题（系统判分）' }).click()
  await sleep(300)
  const explainEntry = page.getByRole('button', { name: '查看本题讲解' })
  const resultVisible = await page.locator('.submission-result').isVisible().catch(() => false)
  const drawerStillOpen = await page.locator('.practice-drawer.open').isVisible().catch(() => false)
  check(
    '练习提交：原地保留结果与讲解入口',
    drawerStillOpen && resultVisible && await explainEntry.count() === 1,
    JSON.stringify({ drawerStillOpen, resultVisible, explainEntries: await explainEntry.count() })
  )
  page.off('request', trackPractice)
  check('先提交首答再取参考答案', practiceOrder.join(',') === '/api/practices,/api/questions/Q_0301/answer', JSON.stringify(practiceOrder))
  const answerComparison = await page.locator('.answer-compare').innerText().catch(() => '')
  const reasonText = await page.locator('.result-reason').innerText().catch(() => '')
  const progressText = await page.locator('.result-progress').innerText().catch(() => '')
  check(
    '练习结果：展示答案对照与本次进步证据',
    answerComparison.includes('你的答案') && answerComparison.includes('正确答案')
      && !!reasonText && progressText.includes('本次用时 42 秒（服务端计时）'),
    JSON.stringify({ answerComparison, reasonText, progressText })
  )
  check(
    '练习提交：使用服务端计时令牌',
    lastStartPayload?.qId === 'Q_0301'
      && lastPracticePayload?.startToken === lastStartPayload?.clientToken
      && lastPracticePayload?.costSeconds === undefined,
    JSON.stringify({ lastStartPayload, lastPracticePayload })
  )
  const chooseCause = async (value = 'METHOD_MISSING') => {
    await page.locator('.cause-check select').selectOption(value)
  }
  const explainRequestsBeforeEntry = explainRequestCount
  const mapRequestsBeforeEntry = mapRequestCount
  const lastDraft = lastErrorRecordPayload
  await explainEntry.click()
  await page.locator('.submission-result .explain-text').waitFor()
  check('答对后查看题库解析不记录错题', lastPracticePayload.myAnswer === 'A'
    && (await page.locator('.submission-result .explain-text').innerText()).includes(answer.analysisText)
    && lastErrorRecordPayload === lastDraft && explainRequestCount === explainRequestsBeforeEntry
    && mapRequestCount === mapRequestsBeforeEntry && new URL(page.url()).pathname === '/today')
  recommendationDelayMs = 0
  const nextPractice = page.getByRole('button', { name: '下一题' })
  await nextPractice.click()
  await page.locator('.practice-drawer .el-radio').nth(1).click()
  await page.getByRole('button', { name: '查看参考答案' }).click()
  await page.locator('.answer-panel').waitFor()
  check('练习首答在查看答案后锁定', await page.locator('.practice-drawer input[type=radio]').first().isDisabled())
  await page.getByRole('button', { name: '提交本题（系统判分）' }).click()
  await page.locator('.submission-result').waitFor()
  await page.getByRole('button', { name: '查看本题讲解' }).click()
  check('同页下一题解析不串题且无自动确认', lastPracticePayload.qId === 'Q_0302' && lastPracticePayload.myAnswer === 'B'
    && (await page.locator('.submission-result .explain-text').innerText()).includes(nextAnswer.analysisText)
    && lastErrorRecordPayload === lastDraft && explainRequestCount === explainRequestsBeforeEntry)
  await page.keyboard.press('Escape')

  await open(page, '/today')
  await page.locator('.rec-card').first().getByRole('button', { name: '开始练习' }).click()
  await page.locator('.practice-drawer .el-radio').first().click()
  await page.getByRole('button', { name: '查看参考答案' }).click()
  await page.getByRole('button', { name: '提交本题（系统判分）' }).click()
  await page.locator('.submission-result').waitFor()
  const nextButton = page.getByRole('button', { name: '下一题' })
  await waitFor(() => nextButton.isEnabled())
  await nextButton.click()
  await page.waitForFunction(() => document.querySelector('.practice-drawer .stem')?.textContent?.includes('题干 2'))
  check(
    '练习结果：下一题在原抽屉加载',
    await page.locator('.practice-drawer.open').isVisible()
      && (await page.locator('.practice-drawer .stem').innerText()).includes('题干 2')
      && await page.locator('.submission-result').count() === 0,
    await page.locator('.practice-drawer').innerText()
  )
  await page.keyboard.press('Escape')

  dueReviewsMock = []
  await open(page, '/today')
  await checkNext('今日：三张指标卡', async () => {
    const metricCount = await page.locator('.metric-card').count()
    // 空态已升级为 BrandEmpty：断言"说清原因 + 给出动作"，比只认旧文案更强
    const emptyText = await page.locator('.due-card .brand-empty').innerText().catch(() => '')
    const emptyAction = await page.locator('.due-card .brand-empty button').count()
    return metricCount === 3 && emptyText.includes('到期') && emptyAction === 1 && !emptyText.includes('连续答对')
  })
  dueReviewsMock = defaultDueReviews
  check('今日：无横向溢出', await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1))

  // 竞态：同一 tick 连点两次“刷新”（第二次发生在 Vue 应用 loading 禁用前），
  // 第一轮请求延迟返回，必须被 loadSeq 丢弃，页面只认最新一轮。
  const raceCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 })
  let racePortraitCalls = 0
  await raceCtx.route('**/api/portraits/me', async (route) => {
    racePortraitCalls += 1
    const totalPractice = racePortraitCalls === 1 ? 18 : racePortraitCalls === 2 ? 12 : 137
    if (racePortraitCalls === 2) await sleep(1500)
    await route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ code: 0, data: { ...portrait, totalPractice }, timestamp: Date.now() })
    })
  })
  const racePage = await raceCtx.newPage()
  await open(racePage, '/today')
  const sampleBefore = (await racePage.locator('.metric-card').nth(1).innerText()).trim()
  await racePage.evaluate(() => {
    const button = Array.from(document.querySelectorAll('.page-head button')).find((node) => node.textContent.trim().startsWith('刷新'))
    button.click()
    button.click()
  })
  await sleep(2600)
  const sampleAfter = (await racePage.locator('.metric-card').nth(1).innerText()).trim()
  check(
    '今日：并发刷新只认最新一轮（旧响应不覆盖）',
    racePortraitCalls === 3 && sampleBefore.includes('18') && sampleAfter.includes('137') && !sampleAfter.includes('12'),
    JSON.stringify({ racePortraitCalls, sampleBefore, sampleAfter })
  )
  await raceCtx.close()

  await open(page, '/error-book')
  await checkNext('错题本：两行记录', async () => {
    const rowCount = await page.locator('.el-table__row').count()
    const passText = await page.locator('.el-table__row').filter({ hasText: 'LOG001' }).locator('.review-status').innerText().catch(() => '')
    const returnText = await page.locator('.el-table__row').filter({ hasText: 'LOG002' }).locator('.review-status').innerText().catch(() => '')
    const pendingCount = await page.locator('.el-table__row').filter({ hasText: 'LOG003' }).locator('.review-status').count()
    return rowCount >= 2 && passText === '老师已复核这条讲解：讲解准确，可继续练习' && returnText === '需要补充：请补充连接条件的书写' && pendingCount === 0
  })
  const passCommentText = await page.locator('.el-table__row').filter({ hasText: 'LOG001' }).locator('.review-status').innerText().catch(() => '')
  check('错题本：PASS 评语可见', passCommentText.includes('老师已复核这条讲解') && passCommentText.includes('讲解准确，可继续练习'), JSON.stringify({ passCommentText }))
  let detailsOk = false
  const detailLinksReady = await page.locator('.error-record-link').count() >= 3
  if (detailLinksReady) {
    detailsOk = true
    for (const [logId, result, expected] of [['LOG001', 'PASS', '老师已复核这条讲解：讲解准确，可继续练习'], ['LOG002', 'RETURN', '需要补充：请补充连接条件的书写'], ['LOG003', null, '']]) {
      await page.locator('.el-table__row').filter({ hasText: logId }).locator('.error-record-link').click()
      await sleep(250)
      const drawer = page.locator('.error-record-drawer')
      const status = drawer.locator('.review-status')
      if (!await drawer.isVisible() || (result === null ? await status.count() !== 0 : (await status.innerText().catch(() => '')) !== expected)) {
        detailsOk = false
      }
      await page.keyboard.press('Escape')
      await sleep(200)
      if (!detailsOk) break
    }
  }
  await checkNext('错题本：缺 qId 显示待关联', async () => (await page.getByText('待关联题目').count()) >= 1 && detailsOk)

  // 深链：学情首页“去练这道错题”会带 ?status=CONFIRMED，列表不得混入草稿
  await open(page, '/error-book?status=CONFIRMED')
  await checkNext('错题本：status=CONFIRMED 深链只含已确认', async () => {
    const rows = page.locator('.el-table__row')
    const count = await rows.count()
    const texts = await rows.allInnerTexts()
    return count === 2
      && texts.every((text) => text.includes('已确认'))
      && !texts.some((text) => text.includes('草稿') || text.includes('LOG002'))
  })

  await open(page, '/portrait')
  await checkNext('画像：同基线三条', async () => (await page.locator('.metric-bar').count()) === 3)
  await checkNext('画像：展示同日去重的有效记录占比', async () => (await page.getByText('有效记录正确占比').count()) >= 1)
  check('画像：三环已移除', await page.locator('.rings').count() === 0)
  await checkNext('画像：薄弱点可点击', async () => (await page.locator('button.weak-item').count()) >= 1)
  await checkNext('画像：结论含掌握度', async () => (await page.locator('.hero-title').innerText()).includes('掌握度'))

  await open(page, '/plan')
  const checkins = []
  page.on('request', req => {
    if (req.method() === 'POST' && /\/api\/plans\/\d+\/checkin$/.test(req.url())) {
      checkins.push(req.postDataJSON())
    }
  })
  await checkNext('计划：7 天卡片', async () => (await page.locator('.day-card').count()) === 7)
  await page.getByRole('button', { name: '定位今天' }).click()
  check('计划：定位今天移动焦点，不自动打开或提交练习',
    await page.locator('.day-card[aria-current="date"]:focus').count() === 1 &&
    !await page.locator('.practice-drawer.open').isVisible() && checkins.length === 0)
  await page.getByRole('button', { name: '上一周' }).click()
  await checkNext('计划：非本周使用“该周”文案', async () => (await page.locator('.brief-eyebrow').innerText()).includes('该周'))
  check('计划：历史周不显示今天的入口和标记',
    await page.getByRole('button', { name: '定位今天' }).count() === 0 &&
    await page.locator('.day-card[aria-current="date"]').count() === 0)
  await page.getByRole('button', { name: '本周' }).click()
  await page.locator('.brief-eyebrow').filter({ hasText: '本周进度' }).waitFor()
  await page.getByRole('button', { name: '去打卡' }).first().click()
  await checkNext('计划：打卡先打开练习抽屉', async () => await page.locator('.practice-drawer.open').isVisible())
  const practiceBox = await page.locator('.practice-drawer.open').boundingBox()
  check('抽屉：铺满视口', !!practiceBox && practiceBox.height > 800, JSON.stringify(practiceBox))
  await page.keyboard.press('Escape')
  await page.locator('.practice-drawer.open').waitFor({ state: 'hidden' })

  await page.locator('.day-card').nth(3).getByRole('button', { name: '去打卡' }).first().click()
  await page.locator('.practice-drawer .el-radio').first().click()
  await page.getByRole('button', { name: '查看参考答案' }).click()
  await page.getByRole('button', { name: '提交本题（系统判分）' }).click()
  await page.locator('.submission-result').waitFor()
  await page.getByRole('button', { name: '下一题' }).click()
  await page.waitForFunction(() => document.querySelector('.practice-drawer .stem')?.textContent?.includes('题干 3'))
  check(
    '计划打卡：下一题进入当天未完成项',
    await page.locator('.practice-drawer.open').isVisible()
      && (await page.locator('.practice-drawer .stem').innerText()).includes('题干 3'),
    await page.locator('.practice-drawer.open').innerText()
  )
  await page.locator('.practice-drawer .el-radio').first().click()
  await page.getByRole('button', { name: '查看参考答案' }).click()
  await page.getByRole('button', { name: '提交本题（系统判分）' }).click()
  await page.locator('.submission-result').waitFor()
  await page.getByRole('button', { name: '下一题' }).click()
  await sleep(300)
  check(
    '计划打卡：连续下一题不回跳已提交项',
    !await page.locator('.practice-drawer.open').isVisible().catch(() => false),
    await page.locator('.practice-drawer.open').innerText().catch(() => '已全部完成并关闭')
  )
  await page.keyboard.press('Escape'); await sleep(300)

  // 结果态占位文案回归：打卡判错时不得渲染“待接口返回”等内部术语（契约本就不回传错因）
  const priorQuestion = questionDetail.questionText
  questionDetail.questionText = '给定 F={A→B,B→C}，求 (A)+。'
  checkinIsCorrect = false
  await page.locator('.day-card').nth(4).getByRole('button', { name: '去打卡' }).first().click()
  await page.locator('.practice-drawer .el-radio').first().click()
  await page.getByRole('button', { name: '查看参考答案' }).click()
  await page.getByRole('button', { name: '提交本题（系统判分）' }).click()
  await page.locator('.submission-result').waitFor()
  const wrongResultText = await page.locator('.submission-result').innerText()
  check(
    '计划打卡：判错结果态无内部占位文案',
    !/待接口返回|待接入|TODO|占位/.test(wrongResultText) && wrongResultText.includes('确认后再存入错题本'),
    wrongResultText
  )
  const reflection = page.locator('.practice-reflection')
  const storeNote = reflection.getByRole('button', { name: '确认并存入错题本' })
  await reflection.locator('textarea').fill('X0={A}\n由 B→C 得 X1={AC}\n最终闭包={ABC}')
  check('闭包末步写对也核对中间依赖，等学生选择后才能保存',
    /第 2 步.*B→C.*缺少 B/.test(await reflection.innerText()) && await storeNote.isDisabled()
      && await reflection.locator('select').inputValue() === '', await reflection.innerText())
  await reflection.locator('textarea').fill('X0={A}\n由 A→B 得 X1={AB}\n最终闭包={ABC}')
  check('有效推导不预填错因', !(await reflection.innerText()).includes('可能是') && await storeNote.isDisabled())
  questionDetail.questionText = priorQuestion
  await reflection.locator('textarea').fill('7 × 8 = 54')
  check('错因提示须由学生确认', await storeNote.isDisabled() && (await reflection.innerText()).includes('56'), await reflection.innerText())
  await reflection.locator('textarea').fill('6 × 8 = 48\n48 + 9 = 58')
  check('多步复盘标出首个算错的步骤', /第 2 步.*57/.test(await reflection.innerText()) && await storeNote.isDisabled(), await reflection.innerText())
  await reflection.locator('select').selectOption('CALCULATION_ERROR')
  await reflection.locator('textarea').fill('7 × 8 = 56')
  check('修改过程后撤销旧选择', await storeNote.isDisabled(), await reflection.innerText())
  await reflection.locator('select').selectOption('METHOD_MISSING')
  const confirms = []
  const confirmRoute = '**/api/error/records/LOGAUTO/confirm'
  await page.route(confirmRoute, route => {
    confirms.push(route.request().postDataJSON())
    if (confirms.length === 1) return route.fulfill({ json: { code: 50000, message: '确认失败' } })
    return route.fallback()
  })
  await storeNote.click()
  await reflection.getByRole('alert').waitFor()
  const originalDraft = lastErrorRecordPayload
  await storeNote.click()
  await reflection.getByText(/已存入错题本/).waitFor()
  check('确认失败复用原草稿，保存学生选择和解题过程', lastErrorRecordPayload === originalDraft &&
    !!originalDraft.qId && confirms.length === 2 && confirms.every(v =>
      v.errorType === 'METHOD_MISSING' && v.studentNote === '7 × 8 = 56' && v.kpId === originalDraft.kpId),
    await reflection.innerText())
  await page.unroute(confirmRoute)
  await page.keyboard.press('Escape'); await sleep(300)
  checkinIsCorrect = true

  // 抽屉 completedResult 清理：答完一题 → 下一题 → 用“仅记录进度”关闭抽屉时，
  // 不得把上一题的完成结果再上报一次（父页只应刷新一轮计划）
  // 前面几条用户例会把 Q_0301~Q_0303 全局标记完成，这里重置计划状态以保证本用例有“下一题”；
  // 本用例之后不再有计划页断言，不影响其它用例
  for (const plan of plans) {
    for (const item of plan.items) item.isDone = false
    plan.doneCount = 0
    plan.status = 'PENDING'
  }
  plansRequestCount = 0
  await page.locator('.day-card').nth(6).getByRole('button', { name: '去打卡' }).first().click()
  await page.locator('.practice-drawer .stem').waitFor()
  const stemBeforeNext = await page.locator('.practice-drawer .stem').innerText()
  await page.locator('.practice-drawer .el-radio').first().click()
  await page.getByRole('button', { name: '查看参考答案' }).click()
  await page.getByRole('button', { name: '提交本题（系统判分）' }).click()
  await page.locator('.submission-result').waitFor()
  await page.getByRole('button', { name: '下一题' }).click()
  await page.waitForFunction(
    (prev) => {
      const stem = document.querySelector('.practice-drawer .stem')
      return !!stem && stem.textContent.trim() !== String(prev).trim()
    },
    stemBeforeNext,
    { timeout: 10000 }
  )
  await sleep(400)
  const plansBeforeRecordOnly = plansRequestCount
  await page.getByRole('button', { name: '仅记录进度（未作答）' }).click()
  await page.locator('.el-message-box').getByRole('button', { name: '仅记录', exact: true }).click()
  await sleep(1500)
  const completedReloads = plansRequestCount - plansBeforeRecordOnly
  check('打卡序列的耗时由服务端决定，每次新提交有独立令牌',
    checkins.length >= 3 && checkins.some(p => p.answered) && checkins.some(p => !p.answered)
      && checkins.every(p => p.costSeconds == null && p.clientToken)
      && new Set(checkins.map(p => p.clientToken)).size === checkins.length,
    JSON.stringify(checkins.map(p => [p.qId, p.answered, p.costSeconds])))
  check(
    '抽屉：切题后关闭不重复上报 completed',
    completedReloads === 1,
    JSON.stringify({ completedReloads, plansBeforeRecordOnly, plansAfter: plansRequestCount })
  )

  // 81 点独立数据上下文：验证默认章节簇可读性，不改变后续既有图谱用例的数据与断言
  const denseCounts = [10, 10, 10, 11, 9, 11, 10, 10]
  const denseNodes = denseCounts.flatMap((count, chapterIndex) =>
    Array.from({ length: count }, (_, nodeIndex) => ({
      id: `KP${String(chapterIndex + 1).padStart(2, '0')}${String(nodeIndex + 1).padStart(2, '0')}`,
      name: `第${chapterIndex + 1}章知识点${nodeIndex + 1}（完整名称）`,
      chapterId: chapterIndex + 1
    }))
  )
  const denseEdges = denseNodes.slice(1).map((node, index) => ({ source: denseNodes[index].id, target: node.id, relation: 'PREREQ' }))
  const denseChapters = denseCounts.map((_, index) => ({ chapterId: index + 1, chapterNo: index + 1, title: `教材第${index + 1}章` }))
  const denseCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 })
  await denseCtx.route('**/api/courses/1/knowledge-graph', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ code: 0, data: { nodes: denseNodes, edges: denseEdges }, timestamp: Date.now() })
  }))
  await denseCtx.route('**/api/courses/1/chapters', route => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ code: 0, data: denseChapters, timestamp: Date.now() })
  }))
  const densePage = await denseCtx.newPage()
  await open(densePage, '/knowledge-graph')
  const graphOverview = await graphLabelAudit(densePage)
  check('图谱总览：1440x900 首屏名称≥20且重叠≤2',
    graphOverview.visibleLabels >= 20 && graphOverview.overlapPairs <= 2, JSON.stringify(graphOverview))
  check('图谱总览：81点默认按8章聚合',
    graphOverview.sourceKnowledgePoints === 81 && graphOverview.renderedChapterNodes === 8
      && graphOverview.renderedKnowledgeNodes <= 24, JSON.stringify(graphOverview))
  const firstChapter = densePage.locator('.chapter-node').first()
  if (await firstChapter.count()) {
    await firstChapter.click(); await sleep(400)
    const chapterAudit = await graphLabelAudit(densePage)
    check('图谱章节：点击展开全部10点且名称无碰撞',
      chapterAudit.renderedKnowledgeNodes === 10 && chapterAudit.visibleLabels >= 10
        && chapterAudit.overlapPairs <= 2, JSON.stringify(chapterAudit))
    await densePage.getByRole('button', { name: '返回全课程' }).click(); await sleep(400)
    const restoredAudit = await graphLabelAudit(densePage)
    check('图谱章节：返回全课程恢复8章总览',
      restoredAudit.renderedChapterNodes === 8 && restoredAudit.renderedKnowledgeNodes <= 24
        && restoredAudit.visibleLabels >= 20, JSON.stringify(restoredAudit))
  } else {
    check('图谱章节：点击展开全部10点且名称无碰撞', false, '未找到章节节点')
    check('图谱章节：返回全课程恢复8章总览', false, '未找到章节节点')
  }
  await denseCtx.close()

  await open(page, '/knowledge-graph')
  const search = page.locator('.graph-search input')
  await search.fill('KP0012')
  await page.getByRole('option', { name: /KP0012.*连接查询/ }).click()
  await checkNext('图谱：按编号搜索可直接打开知识点', async () =>
    (await page.locator('.kp-drawer .kp-title').innerText()).includes('KP0012'))
  await page.keyboard.press('Escape')
  await page.locator('.kp-drawer').waitFor({ state: 'hidden' })
  await search.fill('KP0009')
  await page.getByRole('option', { name: /KP0009.*视图与索引/ }).click()
  const route = page.locator('.kp-drawer .prereq')
  await checkNext('图谱：三跳跨章节展示练习证据和先修顺序', async () =>
    /8 次，掌握度 41%/.test(await route.innerText()) &&
    (await route.locator('li').allTextContents()).join('|') === '函数依赖|范式判定|模式分解|视图与索引（当前）')
  await route.getByRole('button', { name: '函数依赖' }).click()
  await page.locator('.kp-drawer .kp-title').filter({ hasText: 'KP0006' }).waitFor()
  await checkNext('图谱：先修点可打开详情，无更早弱项时只列直接先修', async () =>
    (await route.innerText()).includes('直接先修') && !(await route.innerText()).includes('掌握度'))
  await page.keyboard.press('Escape')
  await page.locator('.kp-drawer').waitFor({ state: 'hidden' })
  await checkNext('图谱：缩放控件 3 个', async () => (await page.locator('.graph-controls button').count()) === 3)
  await checkNext('图谱：节点已渲染', async () => {
    const nodeCount = await page.locator('.graph-node').count()
    const readableCodes = await page.locator('.graph-node .node-code').evaluateAll((elements) =>
      elements.filter((element) => {
        const style = getComputedStyle(element)
        return style.display !== 'none' && style.visibility !== 'hidden' && !!element.textContent.trim()
      }).length
    )
    return nodeCount >= 1 && readableCodes === nodeCount
  })
  const before = await page.locator('.graph-viewport').getAttribute('transform')
  await page.locator('.graph-controls button').first().click(); await sleep(400)
  const after = await page.locator('.graph-viewport').getAttribute('transform')
  check('图谱：放大改变视图', before !== after, `${before} -> ${after}`)

  // P0 回归：未到缩放上限时滚轮必须 preventDefault；到上限后必须放行页面滚动
  const wheelProbe = async () => page.evaluate(async () => {
    const svg = document.querySelector('.graph-svg')
    const rect = svg.getBoundingClientRect()
    const ev = new WheelEvent('wheel', {
      deltaY: -120,
      clientX: rect.left + rect.width / 2,
      clientY: rect.top + rect.height / 2,
      bubbles: true,
      cancelable: true
    })
    svg.dispatchEvent(ev)
    await new Promise((resolve) => requestAnimationFrame(() => resolve()))
    const scale = Number(
      (document.querySelector('.graph-viewport').getAttribute('transform') || '')
        .match(/scale\(([^)]+)\)/)?.[1] || 1
    )
    return { prevented: ev.defaultPrevented, scale }
  })
  const wheelAtNormal = await wheelProbe()
  check('图谱：未到上限滚轮拦截页面滚动', wheelAtNormal.prevented && wheelAtNormal.scale > 1,
    JSON.stringify(wheelAtNormal))
  for (let i = 0; i < 8; i++) {
    await page.locator('.graph-controls button').first().click()
  }
  await sleep(500)
  const wheelAtMax = await wheelProbe()
  check('图谱：到缩放上限后滚轮放行页面滚动',
    !wheelAtMax.prevented && wheelAtMax.scale >= 2.4, JSON.stringify(wheelAtMax))

  // 真实滚动：0.6 下限时滚轮必须交给 .main；非边界时必须阻止页面滚动
  await page.locator('.graph-controls button').last().click()
  await sleep(300)
  for (let i = 0; i < 8; i++) {
    await page.locator('.graph-controls button').nth(1).click()
  }
  await sleep(400)
  const minGraphBox = await page.locator('.graph-svg').boundingBox()
  if (!minGraphBox) throw new Error('图谱 SVG 未渲染')
  // 前置归零：点击按钮会把 .main 滚到按钮可见处，若恰好停在最大滚动位置，
  // 滚轮无法再滚动，断言会随进入状态偶发失败（实测 114->114）。
  await page.evaluate(() => {
    const main = document.querySelector('.main')
    if (main) main.scrollTop = 0
  })
  await sleep(150)
  await page.mouse.move(minGraphBox.x + minGraphBox.width / 2, minGraphBox.y + minGraphBox.height / 2)
  const mainScrollBefore = await page.evaluate(() => document.querySelector('.main')?.scrollTop ?? 0)
  await page.mouse.wheel(0, 300)
  await sleep(500)
  const mainScrollAfter = await page.evaluate(() => document.querySelector('.main')?.scrollTop ?? 0)
  check('图谱：缩放下限滚轮真实滚动页面', mainScrollAfter > mainScrollBefore,
    `${mainScrollBefore}->${mainScrollAfter}`)

  await page.locator('.graph-controls button').last().click()
  await sleep(300)
  await page.locator('.graph-svg').scrollIntoViewIfNeeded()
  const normalGraphBox = await page.locator('.graph-svg').boundingBox()
  if (!normalGraphBox) throw new Error('图谱 SVG 未渲染')
  await page.mouse.move(normalGraphBox.x + normalGraphBox.width / 2, normalGraphBox.y + normalGraphBox.height / 2)
  const mainScrollBefore2 = await page.evaluate(() => document.querySelector('.main')?.scrollTop ?? 0)
  await page.mouse.wheel(0, 300)
  await sleep(500)
  const mainScrollAfter2 = await page.evaluate(() => document.querySelector('.main')?.scrollTop ?? 0)
  check('图谱：非边界滚轮不滚动页面', mainScrollAfter2 === mainScrollBefore2,
    `${mainScrollBefore2}->${mainScrollAfter2}`)
  await page.locator('.graph-controls button').last().click()
  await sleep(300)

  // P0 回归：第二触点不得重置拖拽起点（双指时不能跳图）
  await page.locator('.graph-controls button').last().click() // 重置
  await sleep(300)
  const svgBox = await page.locator('.graph-svg').boundingBox()
  if (!svgBox) throw new Error('图谱 SVG 未渲染')
  const px = svgBox.x + svgBox.width / 2
  const py = svgBox.y + svgBox.height / 2
  await page.mouse.move(px, py)
  await page.mouse.down()
  await page.mouse.move(px + 30, py + 20, { steps: 4 })
  await sleep(250)
  const panTransform = await page.locator('.graph-viewport').getAttribute('transform')
  check('图谱：拖拽平移生效', panTransform !== 'translate(0 0) scale(1)', panTransform)
  await page.evaluate(({ x, y }) => {
    const svg = document.querySelector('.graph-svg')
    const base = {
      bubbles: true, cancelable: true, pointerId: 99, pointerType: 'touch',
      isPrimary: false, button: 0, buttons: 1
    }
    svg.dispatchEvent(new PointerEvent('pointerdown', { ...base, clientX: x, clientY: y }))
    svg.dispatchEvent(new PointerEvent('pointermove', { ...base, clientX: x + 80, clientY: y + 80 }))
  }, { x: px + 40, y: py + 40 })
  await sleep(250)
  const afterSecondPointer = await page.locator('.graph-viewport').getAttribute('transform')
  check('图谱：第二触点不劫持拖拽', panTransform === afterSecondPointer,
    `${panTransform} -> ${afterSecondPointer}`)
  // 合成第二触点必须收尾；否则残留 pointerId 会污染后续节点点击
  await page.evaluate(({ x, y }) => {
    const svg = document.querySelector('.graph-svg')
    svg.dispatchEvent(new PointerEvent('pointerup', {
      bubbles: true, cancelable: true, pointerId: 99, pointerType: 'touch',
      isPrimary: false, button: 0, buttons: 0, clientX: x + 80, clientY: y + 80
    }))
  }, { x: px + 40, y: py + 40 })
  await page.mouse.up()
  await page.locator('.graph-controls button').last().click() // 恢复视图，避免影响后续节点点击
  await sleep(300)

  const firstNode = page.locator('.graph-node').first()
  await firstNode.hover()
  const hoverStroke = await firstNode.locator('.node-circle').evaluate((element) => parseFloat(getComputedStyle(element).strokeWidth))
  await firstNode.click()
  await checkNext('图谱：节点打开详情', async () => {
    const activeStroke = await firstNode.locator('.node-circle').evaluate((element) => parseFloat(getComputedStyle(element).strokeWidth))
    const selected = await firstNode.evaluate((element) => element.classList.contains('active'))
    return await page.locator('.kp-drawer').isVisible() && hoverStroke >= 3 && activeStroke >= 3 && selected
  })
  await checkNext('图谱：邻接边高亮', async () => (await page.locator('.graph-edge.active').count()) >= 1)
  await checkNext('图谱：邻接节点高亮', async () => (await page.locator('.graph-node.adjacent').count()) >= 1)
  await checkNext('图谱：非邻接变暗', async () => (await page.locator('.graph-node.dim').count()) >= 1)
  await page.keyboard.press('Escape'); await sleep(400)

  await open(page, '/knowledge-graph?kpId=KP0012')
  let practiceClicked = false
  await checkNext('图谱：kpId 深链打开详情', async () => {
    if (!practiceClicked) {
      if (!await page.locator('.kp-drawer').isVisible()) return false
      const practiceButton = page.locator('.kp-drawer').getByRole('button', { name: '开始练习' })
      if (!await practiceButton.count()) return false
      await practiceButton.click()
      practiceClicked = true
    }
    return await page.locator('.practice-drawer.open').isVisible()
  })
  await page.keyboard.press('Escape'); await sleep(400)

  // 回归：种子误区含字面 \n（如 seed-kp-ch05.sql 的 KP0501），显示层必须归一化为真实换行
  await open(page, '/knowledge-graph?kpId=KP0012')
  await waitFor(async () => await page.locator('.kp-drawer .kp-text.muted').isVisible())
  const misconceptionText = await page.locator('.kp-drawer .kp-text.muted').innerText().catch(() => '')
  check('图谱：误区字面换行符已归一化',
    misconceptionText.includes('把笛卡儿积当连接') && !misconceptionText.includes('\\n'),
    JSON.stringify(misconceptionText.slice(0, 160)))
  const misconceptionLines = misconceptionText.split('\n').map((line) => line.trim())
  check('图谱：误区分段多行可见',
    misconceptionLines.some((line) => line.includes('把笛卡儿积当连接')) && misconceptionLines.includes('第二段仍应可见'),
    JSON.stringify(misconceptionLines))
  await page.keyboard.press('Escape'); await sleep(400)

  // 回归：章节下拉与筛选说明必须显示教材章号（mock 中 chapterId 2→第1章、3→第2章）
  await open(page, '/knowledge-graph')
  const chapterSelect = page.locator('.el-select').filter({ has: page.locator('input[aria-label="按章节筛选知识点"]') })
  await chapterSelect.click()
  // 固定 sleep 在 CI 慢机上不足（实测下拉项尚未渲染就读到 []）；等首项出现再取，
  // 超时则按空列表继续断言（失败信息不变，断言强度不变）。
  const chapterOptions = page.locator('.el-select-dropdown__item:visible')
  await chapterOptions.first().waitFor({ timeout: 5000 }).catch(() => {})
  const chapterOptionTexts = await chapterOptions.allTextContents()
  check('图谱：章节选项章号等于教材章号（两章）',
    chapterOptionTexts.length >= 2
      && chapterOptionTexts[0].startsWith('第 1 章 · 绪论')
      && chapterOptionTexts[1].startsWith('第 2 章 · 关系模型'),
    JSON.stringify(chapterOptionTexts))
  if (chapterOptionTexts.length) await chapterOptions.first().click()
  else await page.keyboard.press('Escape')
  await sleep(400)
  check('图谱：筛选说明使用教材章号',
    (await page.locator('.graph-note').innerText()).includes('已筛选第 1 章'),
    (await page.locator('.graph-note').innerText()).slice(0, 120))

  // ---------- 找题练习 ----------
  setStage('找题练习')
  await open(page, '/practice')
  await checkNext('找题：搜索命中知识点', async () => {
    await page.locator('.finder-input input').fill('连接')
    await sleep(400)
    const first = page.locator('.kp-result').first()
    return (await page.locator('.kp-result').count()) >= 1 && (await first.innerText()).includes('连接查询')
  })
  await checkNext('找题：结果含题量与难度', async () => {
    const text = await page.locator('.kp-result').first().innerText()
    return text.includes('题量 2') && text.includes('难度 1—2')
  })
  await checkNext('找题：点题打开练习抽屉', async () => {
    await page.locator('.kp-result').first().click()
    await sleep(300)
    if (!await page.locator('.question-row').count()) return false
    await page.locator('.question-row').first().click()
    await sleep(300)
    return await page.locator('.practice-drawer.open').isVisible()
  })
  await page.keyboard.press('Escape'); await sleep(400)
  await checkNext('找题：空结果给换词建议', async () => {
    await page.locator('.finder-input input').fill('不存在的知识点zzz')
    await sleep(400)
    return (await page.locator('.finder-empty').count()) === 1
      && (await page.locator('.finder-empty').innerText()).includes('换个词试试')
  })
  check('找题：切换到无结果关键词后清除旧题单', await page.locator('.question-panel').count() === 0)

  // 失败态：题单请求 500 时必须给“加载失败 + 重试”，不能伪装成空题库；重试后恢复
  await open(page, '/practice')
  questionsFailKp = 'KP0012'
  await page.locator('.finder-input input').fill('连接')
  await sleep(400)
  await page.locator('.kp-result').first().click()
  await sleep(400)
  const failedPanelText = await page.locator('.question-panel').innerText().catch(() => '')
  questionsFailKp = ''
  const failStateShown = failedPanelText.includes('题目加载失败')
    && !failedPanelText.includes('暂无题目')
    && await page.locator('.question-panel').getByRole('button', { name: '重试' }).count() === 1
  let failRecovered = false
  if (failStateShown) {
    await page.locator('.question-panel').getByRole('button', { name: '重试' }).click()
    failRecovered = await waitFor(async () => (await page.locator('.question-row').count()) >= 1)
  }
  check(
    '找题：加载失败给重试且不伪装空题库',
    failStateShown && failRecovered,
    JSON.stringify({ failStateShown, failRecovered, panelText: failedPanelText.slice(0, 60) })
  )

  await open(page, '/profile')
  await checkNext('个人中心：快捷入口', async () => (await page.locator('.quick-links .el-button').count()) >= 3)
  const appearance = page.locator('.appearance-card [role="radio"]')
  await appearance.first().click()
  await appearance.first().press('ArrowRight')
  check('个人外观设置支持键盘切换并同步导航', await appearance.nth(1).getAttribute('aria-checked') === 'true' &&
    await page.locator('html').getAttribute('data-theme') === 'glass-dark' &&
    await page.locator('.header [role="radio"]').nth(1).getAttribute('aria-checked') === 'true')
  await appearance.first().click()

  await open(page, '/not-exist')
  await checkNext('404：未知路径兜底', async () => (await page.locator('.state-code').innerText()).trim() === '404')

  await open(page, '/403')
  await checkNext('403：无权访问页', async () => (await page.locator('.state-code').innerText()).trim() === '403')

  await open(page, '/diagnosis')
  check('录题前仅展示可操作步骤', await page.locator('.steps li').count() === 4 &&
    !await page.locator('.match-card').isVisible() && await page.locator('#question-stem').isEditable())
  await page.locator('textarea').first().fill('给定 F={A→B,B→C}，求 (A)+。')
  await page.getByRole('button', { name: '匹配知识点' }).click()
  const scratch = page.locator('.cause-check')
  await scratch.locator('summary').click()
  await chooseCause('STEP_OMISSION')
  await scratch.locator('textarea').fill('X0={A}\n由 B→C 得 X1={AC}\n最终闭包={ABC}')
  check('诊断台按依赖提示证据，改过程后撤销旧选择',
    (await scratch.innerText()).includes('缺少 B') && await scratch.locator('select').inputValue() === ''
    && await page.locator('.generate').isDisabled())
  const recorded = []
  const captureCause = req => {
    if (['POST','PUT'].includes(req.method()) && /\/api\/(?:error\/records(?:\/[^/]+\/confirm)?|diagnosis\/explain)$/.test(req.url())) {
      recorded.push(req.postDataJSON())
    }
  }
  page.on('request', captureCause)
  await chooseCause()
  await page.getByRole('button', { name: '生成启发式讲解' }).click()
  await page.locator('.recommend-card .question').first().waitFor({ timeout: 10000 })
  await page.locator('.explain-done').waitFor()
  page.off('request', captureCause)
  check('诊断台按学生选择建档、确认与讲解，过程留在本页',
    recorded.length === 3 && recorded.every(r => r.errorType === 'METHOD_MISSING' && !r.studentNote
      && !JSON.stringify(r).includes('X0=')))
  const currentStep = page.locator('.steps [aria-current="step"]')
  check('诊断台：生成讲解后进度到达分层练习', (await currentStep.innerText()).includes('分层练习') &&
    await page.locator('.steps .done').count() === 3 && await page.locator('.explain-text').isVisible())
  const recommendationButton = page.locator('.recommend-card button.question').first()
  let recommendationOpened = false
  if (await recommendationButton.count()) {
    await recommendationButton.click()
    recommendationOpened = await page.locator('.practice-drawer.open').isVisible().catch(() => false)
      && (await page.locator('.practice-drawer .stem').innerText().catch(() => '')).includes('题干')
    await page.keyboard.press('Escape')
  }
  check(
    '诊断推荐：题目可进入对应练习',
    recommendationOpened,
    JSON.stringify({ clickableQuestions: await recommendationButton.count(), recommendationOpened })
  )

  await page.locator('textarea').first().fill('手动替换为新的题目')
  check('诊断台：改题后撤下旧讲解、匹配和推荐',
    (await currentStep.innerText()).includes('录入题目') && await page.locator('.match-list,.recommend-card,.explain-detail').count() === 0)
  await open(page, '/diagnosis')
  await page.route('**/api/diagnosis/explain', route => route.fulfill({
    contentType: 'text/event-stream', body: 'event:error\ndata:{"code":60001,"message":"讲解未完成"}\n\n'
  }))
  await page.locator('#question-stem').fill('SQL 分组时应如何筛选整个分组')
  await page.getByRole('button', { name: '匹配知识点' }).click()
  await chooseCause('UNCLASSIFIED')
  await page.getByRole('button', { name: '生成启发式讲解' }).click()
  await page.locator('.error-bar').waitFor()
  await page.locator('.recommend-card .question').first().waitFor()
  check('讲解失败后仍能获取练习，确认保留未归类',
    lastErrorRecordPayload.errorType === 'UNCLASSIFIED' && await page.locator('.explain-done').count() === 0)
  await page.unroute('**/api/diagnosis/explain')
  for (const [qId, cause] of [['Q_0301','BOUNDARY_ERROR'], ['Q_0302','STEP_OMISSION']]) {
    const priorDraft = lastErrorRecordPayload
    const before = explainRequestCount
    await open(page, '/diagnosis?autoExplain=1&kpId=KP0001&qId=' + qId)
    await page.locator('.cause-check select').waitFor()
    check('旧练习链接只带入题目，等待学生确认 ' + qId,
      await page.locator('.cause-check select').inputValue() === '' && priorDraft === lastErrorRecordPayload
      && explainRequestCount === before && await page.locator('.generate').isDisabled())
    await chooseCause(cause)
    await page.locator('.generate').click()
    await page.locator('.explain-done').waitFor()
    check('按本题选择生成一次讲解 ' + qId, lastErrorRecordPayload?.qId === qId
      && lastErrorRecordPayload.errorType === cause && explainRequestCount === before + 1)
  }
  // 新图识别期间保留旧题文本和映射时，旧操作不能继续发起诊断或讲解。
  ocrTaskDelayMs = 5000
  await open(page, '/diagnosis')
  await page.locator('textarea').first().fill('上一题文本用于检查 OCR 上传期间的旧状态')
  await page.getByRole('button', { name: '匹配知识点' }).click()
  await page.locator('.match-list').waitFor({ timeout: 5000 })
  await chooseCause()
  const oldExplainReady = await waitFor(() => page.getByRole('button', { name: '生成启发式讲解' }).isEnabled())
  await page.locator('.ocr-upload input[type="file"]').setInputFiles({
    name: 'question.png', mimeType: 'image/png', buffer: Buffer.from('mock-image')
  })
  await sleep(2300)
  const pendingOcrActions = {
    oldExplainReady,
    matchDisabled: await page.getByRole('button', { name: '匹配知识点' }).isDisabled(),
    explainDisabled: await page.getByRole('button', { name: '生成启发式讲解' }).isDisabled()
  }
  ocrTaskDelayMs = 0
  check(
    'OCR：上传处理中禁用旧题诊断与讲解操作',
    oldExplainReady && pendingOcrActions.matchDisabled && pendingOcrActions.explainDisabled,
    JSON.stringify(pendingOcrActions)
  )
  await waitFor(async () => (await page.locator('textarea').first().inputValue()) === ocrStem, 8000)

  for (const testCase of [
    { name: 'OCR：高分自动匹配，等待学生确认错因', confidence: 0.95, automatic: true },
    { name: 'OCR：整题分数较高但局部低分时先核对', confidence: 0.814, lines: [{ score: 0.7327 }, { score: 0.9 }], automatic: false },
    { name: 'OCR：低置信识别明确等待人工核对', confidence: 0.5, automatic: false },
    { name: 'OCR：局部略低于阈值时仍需核对', confidence: 0.95, lines: [{ score: 0.74996 }], automatic: false },
    ...[0.7499, 0.75, 0.7501].flatMap(confidence => [0.7499, 0.75, 1].map(score => ({
      name: `OCR 置信度边界，整题 ${confidence}，最低行 ${score}`,
      confidence, lines: [{ score: 1 }, { score }, { score: 0.91 }],
      automatic: confidence >= 0.75 && score >= 0.75
    })))
  ]) {
    ocrConfidence = testCase.confidence
    ocrLines = testCase.lines
    await open(page, '/diagnosis')
    const mapBeforeOcr = mapRequestCount
    const explainBeforeOcr = explainRequestCount
    lastErrorRecordPayload = null
    const [poll] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/api/error/tasks/OCR1'), { timeout: 15000 }),
      page.locator('.ocr-upload input[type="file"]').setInputFiles({
        name: 'question.png', mimeType: 'image/png', buffer: Buffer.from('mock-image')
      })
    ])
    const received = await waitFor(async () => (await page.locator('#question-stem').inputValue()) === ocrStem)
    if (!received || !poll.ok()) throw new Error(testCase.name + ' 未收到本次 OCR 题干')
    // 自动匹配只到题目关联。保存与讲解必须由学生明确发起。
    // 低分场景保留观察窗口，避免在误触发的请求发出前就判定通过。
    if (testCase.automatic) {
      await waitFor(async () => (await page.locator('.ocr-follow-up').innerText()).includes('已关联'))
      await sleep(300)
    } else {
      await sleep(300)
    }
    const followUp = (await page.locator('.ocr-follow-up').allTextContents()).join('')
    const generated = (await page.locator('.explain-text').allTextContents()).join('').includes('本题讲解')
    const actual = {
      mapRequests: mapRequestCount - mapBeforeOcr,
      explainRequests: explainRequestCount - explainBeforeOcr,
      followUp,
      generated,
      matchDisabled: await page.getByRole('button', { name: '匹配知识点' }).isDisabled()
    }
    check(
      testCase.name,
      testCase.automatic
        ? actual.mapRequests === 1 && actual.explainRequests === 0 && !actual.generated && followUp.includes('已关联')
          && !lastErrorRecordPayload && await page.locator('.generate').isDisabled()
        : actual.mapRequests === 0 && actual.explainRequests === 0 && !actual.generated && actual.matchDisabled && /核对/.test(followUp),
      JSON.stringify(actual)
    )
    if (testCase.automatic) {
      const choice = page.locator('.cause-check select')
      check('高分匹配不会预选错因', await choice.inputValue() === '')
      await chooseCause('METHOD_MISSING')
      check('只改选择不发出写入和讲解', !lastErrorRecordPayload && explainRequestCount === explainBeforeOcr)
      await page.locator('.generate').click()
      await waitFor(async () => (await page.locator('.explain-text').innerText()).includes('本题讲解'))
      check('OCR：学生确认后按关联题目与所选错因生成一次讲解',
        lastErrorRecordPayload?.qId === 'Q_0301' && lastErrorRecordPayload?.errorType === 'METHOD_MISSING'
        && explainRequestCount === explainBeforeOcr + 1 && (await page.locator('.explain-text').innerText()).includes('本题讲解'),
        JSON.stringify(lastErrorRecordPayload))
    }
    if (!testCase.automatic) {
      const scope = testCase.name
      const acknowledge = page.getByRole('button', { name: '我已核对识别结果，继续' })
      await acknowledge.click()
      const warningCleared = await page.locator('.ocr-alert').count() === 0
      const matchEnabled = !(await page.getByRole('button', { name: '匹配知识点' }).isDisabled())
      const promptCleared = !(await page.locator('.ocr-follow-up').allTextContents()).some(text => text.includes('请先核对'))
      check(`OCR：${scope}人工确认清除提醒并解锁匹配`,
        warningCleared && promptCleared && matchEnabled && mapRequestCount === mapBeforeOcr,
        JSON.stringify({ warningCleared, promptCleared, matchEnabled, mapRequests: mapRequestCount - mapBeforeOcr }))
      const mapBeforeAcknowledgedMatch = mapRequestCount
      await page.getByRole('button', { name: '匹配知识点' }).click()
      const matchRequested = await waitFor(async () => mapRequestCount === mapBeforeAcknowledgedMatch + 1
        && await page.locator('.match-list').isVisible())
      check(`OCR：${scope}人工确认后允许提交知识点匹配`, matchRequested, JSON.stringify({ mapRequestCount, mapBeforeAcknowledgedMatch }))
    }
  }
  ocrConfidence = 0.95

  // 纯高分也可能混入 SQL 符号和数字错误。只允许将人工改好的内容发往匹配接口。
  const suspect = '单价不低于1的记录\nB.status=在用 AND price>二1000\nAS device-count'
  const corrected = '单价不低于1000的记录\nB.status=在用 AND price>=1000\nAS device_count'
  ocrInput = suspect
  ocrLines = [{ score: 0.96 }]
  await open(page, '/diagnosis')
  const priorMaps = mapRequestCount
  const priorExplanations = explainRequestCount
  const sample = await page.screenshot({ clip: { x: 0, y: 0, width: 24, height: 24 } })
  await page.locator('.ocr-upload input[type="file"]').setInputFiles({
    name: 'sql.png', mimeType: 'image/png', buffer: sample
  })
  await waitFor(async () => (await page.locator('textarea').first().inputValue()) === suspect)
  await sleep(300)
  const alert = (await page.locator('.ocr-alert').allTextContents()).join(' ')
  const matchButton = page.getByRole('button', { name: '匹配知识点' })
  check('OCR：高分疑点按行提示并暂停自动匹配',
    /数字/.test(alert) && /运算符/.test(alert) && /标识符/.test(alert) && !/75%/.test(alert)
      && await matchButton.isDisabled() && priorMaps === mapRequestCount && priorExplanations === explainRequestCount,
    JSON.stringify({ alert, priorMaps, mapRequestCount }))
  const original = page.locator('.upload-card details')
  check('OCR：自动展开原图，进度停在题干核对',
    await original.locator('img').isVisible() && /核对/.test(await page.locator('.steps [aria-current="step"]').innerText()))
  await original.locator('summary').press('Enter')
  check('OCR：键盘能收起原图', !await original.locator('img').isVisible())
  await original.locator('summary').press('Enter')
  check('OCR：复核可在题干旁查看本次原图',
    await original.locator('img').isVisible() && await original.locator('img').evaluate(img => img.naturalWidth === 24))
  const jump = page.locator('.ocr-alert button').filter({ hasText: '运算符' }).first()
  await jump.press('Enter')
  const selected = await page.locator('#question-stem').evaluate(el =>
    document.activeElement === el && el.value.slice(el.selectionStart, el.selectionEnd))
  check('OCR：键盘可从疑点直接定位到待核对的符号', selected === '>二', JSON.stringify({ selected }))
  await page.keyboard.insertText('>=')
  check('OCR：修改一个符号后剩余疑点仍阻止匹配',
    /标识符/.test(await page.locator('.ocr-alert').innerText()) && await matchButton.isDisabled()
      && priorMaps === mapRequestCount && priorExplanations === explainRequestCount)
  await page.locator('textarea').first().fill(corrected)
  check('OCR：修改题干时保留展开的原图', await original.locator('img').isVisible())
  const request = page.waitForRequest(r => r.url().endsWith('/api/diagnosis/map') && r.method() === 'POST')
  await matchButton.click()
  check('OCR：人工改写后使用订正题干匹配',
    (await request).postDataJSON().text === corrected && await page.locator('.ocr-alert').count() === 0)
  ocrInput = 'SELECT box_id, price\nFROM Goods\nWHERE b0x_id >= 20'
  ocrConfidence = 0.998
  ocrLines = ocrInput.split('\n').map(text => ({ text, score: 0.998 }))
  await open(page, '/diagnosis')
  const beforeSimilar = mapRequestCount
  await page.locator('.ocr-upload input[type="file"]').setInputFiles({
    name: 'similar.png', mimeType: 'image/png', buffer: sample
  })
  const similar = page.locator('.ocr-alert button').filter({ hasText: '形近字段' }).first()
  await similar.click({ timeout: 12000 })
  const focusedField = await page.locator('#question-stem').evaluate(el => el.value.slice(el.selectionStart, el.selectionEnd))
  check('OCR：高分形近列名拦截并定位条件列', focusedField === 'b0x_id' &&
    await matchButton.isDisabled() && mapRequestCount === beforeSimilar, focusedField)
  await page.keyboard.insertText('box_id')
  check('OCR：订正形近字段后解除提醒', await matchButton.isEnabled() && await page.locator('.ocr-alert').count() === 0)
  ocrConfidence = 0.95
  ocrInput = ocrStem
  ocrLines = undefined

  // OCR 预选没有对应的题库题目，需给学生机会纠正前三名以外的知识点。
  unlinkedOcr = true
  await open(page, '/diagnosis')
  lastErrorRecordPayload = null
  const beforeUnlinked = explainRequestCount
  await page.locator('.ocr-upload input[type="file"]').setInputFiles({
    name: 'unlinked.png', mimeType: 'image/png', buffer: Buffer.from('mock-image')
  })
  await waitFor(async () => /请核对|讲解已生成/.test(await page.locator('.ocr-follow-up').innerText()))
  const pendingText = await page.locator('.ocr-follow-up').innerText()
  check('OCR：未关联题目时预选不自动写入或讲解',
    !lastErrorRecordPayload && explainRequestCount === beforeUnlinked && /请核对/.test(pendingText),
    JSON.stringify({ pendingText, record: lastErrorRecordPayload }))
  const more = page.locator('.more-candidates')
  if (await more.isVisible()) {
    await more.click()
    await more.locator('input').first().fill('KP0001')
    await page.getByRole('option', { name: /KP0001/ }).click()
    await waitFor(async () => (await page.locator('.linked-question').innerText()).includes('Q_0301'))
    await chooseCause()
    await page.getByRole('button', { name: '生成启发式讲解' }).click()
    await waitFor(async () => explainRequestCount > beforeUnlinked)
  }
  check('诊断：可搜索第四名并用更正后的知识点和题号建档',
    lastErrorRecordPayload?.kpId === 'KP0001' && lastErrorRecordPayload?.qId === 'Q_0301'
      && explainRequestCount === beforeUnlinked + 1, JSON.stringify(lastErrorRecordPayload))
  unlinkedOcr = false

  // 前缀相同的题不能替学生关联到旧题。
  ocrInput = ocrStem + '，且 Grade < 100'
  await open(page, '/diagnosis')
  lastErrorRecordPayload = null
  await page.locator('.ocr-upload input[type="file"]').setInputFiles({
    name: 'longer.png', mimeType: 'image/png', buffer: Buffer.from('mock-image')
  })
  await waitFor(async () => /请核对|讲解已生成/.test(await page.locator('.ocr-follow-up').innerText()))
  check('OCR：多一个条件的题干不能预选前缀相同的题号',
    !lastErrorRecordPayload && !(await page.locator('.linked-question').innerText()).includes('Q_0301'))
  ocrInput = ocrStem

  // 两张图片连续上传，旧任务的成功响应先于新任务返回，不能覆盖新题或触发建档。
  await open(page, '/diagnosis')
  const beforeSwitch = explainRequestCount
  lastErrorRecordPayload = null
  const taskRoute = '**/api/error/tasks/OCR1'
  const newStem = ocrStem.replace('>', '<')
  let taskReads = 0
  let releaseFirst
  const firstPending = new Promise(resolve => { releaseFirst = resolve })
  await page.route(taskRoute, async route => {
    const old = ++taskReads === 1
    if (old) await firstPending
    await route.fulfill({ json: { code: 0, data: {
      taskId: 'OCR1', status: 'SUCCESS', confidence: 0.96, fields: { stem: old ? ocrStem : newStem }
    } } })
  })
  const uploadMock = name => page.locator('.ocr-upload input[type="file"]').setInputFiles({
    name, mimeType: 'image/png', buffer: Buffer.from('mock-image')
  })
  await uploadMock('first.png')
  const firstStarted = await waitFor(() => taskReads === 1)
  const nextUpload = page.waitForResponse(r => r.url().endsWith('/api/error/upload'))
  await uploadMock('second.png')
  await nextUpload
  releaseFirst()
  await waitFor(async () => /请核对|讲解已生成/.test(await page.locator('.ocr-follow-up').innerText()))
  const activeText = await page.locator('textarea').first().inputValue()
  check('OCR：换图后忽略在途旧响应并继续新任务',
    firstStarted && taskReads === 2 && activeText === newStem, JSON.stringify({ taskReads, activeText }))
  check('OCR：比较符不同不能把新题作为原题自动入库',
    activeText === newStem && !lastErrorRecordPayload && explainRequestCount === beforeSwitch
      && (await page.locator('.ocr-follow-up').innerText()).includes('请核对'), activeText)
  await page.unroute(taskRoute)

  // 已发出的任务可能晚于学生输入返回。保留手输题干，不能自动触发旧图的匹配。
  await open(page, '/diagnosis')
  const editedStem = '手动输入的题干，价格大于 80'
  let releaseResult
  const held = new Promise(resolve => { releaseResult = resolve })
  await page.route(taskRoute, async route => {
    await held
    await route.fulfill({ json: { code: 0, data: {
      taskId: 'OCR1', status: 'SUCCESS', confidence: 0.96, fields: { stem: ocrStem }
    } } })
  })
  const pending = page.waitForRequest(taskRoute)
  await uploadMock('manual.png')
  await pending
  await page.locator('#question-stem').fill(editedStem)
  const returned = page.waitForResponse(taskRoute)
  releaseResult()
  await (await returned).finished()
  await page.evaluate(() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done))))
  check('OCR：手动录入后迟到的原图结果不能回填',
    await page.locator('#question-stem').inputValue() === editedStem &&
    await page.getByRole('button', { name: '匹配知识点', exact: true }).isEnabled())
  await page.unroute(taskRoute)

  // 防并发：OCR 查询慢于轮询间隔（2000ms）时，下一 tick 必须跳过，不能叠加出并发请求
  ocrTaskDelayMs = 3500
  ocrTaskMaxConcurrent = 0
  ocrTaskRequestCount = 0
  await open(page, '/diagnosis')
  await page.locator('.ocr-upload input[type="file"]').setInputFiles({
    name: 'question.png', mimeType: 'image/png', buffer: Buffer.from('mock-image')
  })
  await sleep(5000)
  const ocrConcurrency = { max: ocrTaskMaxConcurrent, requests: ocrTaskRequestCount }
  ocrTaskDelayMs = 0
  await waitFor(async () => (await page.locator('textarea').first().inputValue()) === ocrStem, 8000)
  check(
    'OCR：慢响应下不并发重复轮询',
    ocrConcurrency.max === 1 && ocrConcurrency.requests === 1,
    JSON.stringify(ocrConcurrency)
  )

  let explainReviewOk = true
  for (const [explainId, result, expected] of [['EXP001', 'PASS', '老师已复核这条讲解：讲解准确，可继续练习'], ['EXP002', 'RETURN', '需要补充：请补充连接条件的书写'], ['EXP003', null, '']]) {
    await open(page, `/diagnosis?explainId=${explainId}`)
    const status = page.locator('.explain-detail .review-status')
    if (result === null ? await status.count() !== 0 : (await status.innerText().catch(() => '')) !== expected) {
      explainReviewOk = false
      break
    }
  }
  await checkNext('诊断台：图片上传入口', async () => (await page.locator('.ocr-upload').count()) === 1 && explainReviewOk)

  await open(page, '/diagnosis?explainId=EXP004')
  const passNoCommentText = (await page.locator('.explain-detail .review-status').innerText().catch(() => '')).trim()
  check(
    '评阅回流：PASS 且无评语不渲染冒号',
    (await page.locator('.explain-detail .review-status').getAttribute('data-review-result')) === 'PASS' &&
      passNoCommentText === '老师已复核这条讲解' &&
      !passNoCommentText.includes('：'),
    JSON.stringify(passNoCommentText)
  )

  const verifyReviewAcrossOutlets = async ({ logId, explainId, result, expected }) => {
    await open(page, '/error-book')
    const row = page.locator('.el-table__row').filter({ hasText: logId })
    const listStatus = row.locator('.review-status')
    if (result === null ? await listStatus.count() !== 0 : (await listStatus.innerText().catch(() => '')) !== expected) return false
    await row.locator('.error-record-link').click()
    await sleep(250)
    const detailStatus = page.locator('.error-record-drawer .review-status')
    const detailOk = result === null ? await detailStatus.count() === 0 : (await detailStatus.innerText().catch(() => '')) === expected
    await page.keyboard.press('Escape')
    await sleep(200)
    if (!detailOk) return false
    await open(page, `/diagnosis?explainId=${explainId}`)
    const explainStatus = page.locator('.explain-detail .review-status')
    return result === null ? await explainStatus.count() === 0 : (await explainStatus.innerText().catch(() => '')) === expected
  }
  await checkNext('评阅回流：未评阅不渲染', async () => verifyReviewAcrossOutlets({ logId: 'LOG003', explainId: 'EXP003', result: null, expected: '' }))
  await checkNext('评阅回流：PASS 三处一致', async () => verifyReviewAcrossOutlets({ logId: 'LOG001', explainId: 'EXP001', result: 'PASS', expected: '老师已复核这条讲解：讲解准确，可继续练习' }))
  await checkNext('评阅回流：RETURN 三处一致', async () => verifyReviewAcrossOutlets({ logId: 'LOG002', explainId: 'EXP002', result: 'RETURN', expected: '需要补充：请补充连接条件的书写' }))

  // 未登录：回登录并保留站内 returnUrl
  const anonCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 }, { token: false })
  const anonPage = await anonCtx.newPage()
  await anonPage.goto(BASE + '/today', { waitUntil: 'domcontentloaded' })
  await anonPage.waitForURL((url) => new URL(url).pathname === '/login', { timeout: 15000 }).catch(() => {})
  const loginUrl = new URL(anonPage.url())
  check('未登录：回登录并带 returnUrl', loginUrl.pathname === '/login' && loginUrl.searchParams.get('redirect') === '/today', anonPage.url())
  await anonCtx.close()

  // 登录：填写账号密码后按 returnUrl 回跳，并落 token
  const loginCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 }, { token: false })
  const loginPage = await loginCtx.newPage()
  await loginPage.goto(BASE + '/login?redirect=%2Ferror-book', { waitUntil: 'domcontentloaded' })
  await loginPage.waitForSelector('.login-card input', { timeout: 15000 })
  await loginPage.getByLabel('学号或工号', { exact: true }).fill('2023034743010')
  await loginPage.getByLabel('密码', { exact: true }).fill('123456')
  await loginPage.getByRole('button', { name: '登录' }).click()
  await loginPage.waitForURL((url) => new URL(url).pathname === '/error-book', { timeout: 15000 }).catch(() => {})
  const tokenStored = await loginPage.evaluate(() => localStorage.getItem('satoken'))
  check(
    '登录：按 returnUrl 回跳并落 token',
    new URL(loginPage.url()).pathname === '/error-book' && tokenStored === 'mock-login',
    `${loginPage.url()} token=${tokenStored}`
  )
  const menu = loginPage.getByRole('navigation', { name: '课程页面' })
  const planButton = menu.getByRole('button', { name: '周计划与打卡' })
  await planButton.press('Enter')
  await loginPage.waitForURL('**/plan')
  await loginPage.getByRole('button', { name: '收起侧栏' }).click()
  check('键盘导航和收起后的当前页标识', await planButton.getAttribute('aria-current') === 'page' &&
    await menu.locator('[aria-current="page"]').count() === 1)
  await loginCtx.close()

  // 登录页 40100 是“用户名或密码错误”，只能出现一次表单侧提示；不能再叠加“登录已过期”式全局提示
  const badLoginCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 }, { token: false })
  const submittedUsers = []
  await badLoginCtx.route('**/api/auth/login', async (route) => {
    submittedUsers.push(route.request().postDataJSON().username)
    await route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ code: 40100, message: '用户名或密码错误', timestamp: Date.now() })
    })
  })
  const badLoginPage = await badLoginCtx.newPage()
  await badLoginPage.goto(BASE + '/login', { waitUntil: 'domcontentloaded' })
  await badLoginPage.waitForSelector('.login-card input', { timeout: 15000 })
  await badLoginPage.locator('.login-card input').nth(0).fill('  2023034743010　')
  await badLoginPage.locator('.login-card input').nth(1).fill('wrong-password')
  await badLoginPage.getByRole('button', { name: '登录' }).click()
  await sleep(600)
  const badLoginMessages = await badLoginPage.locator('.el-message').allInnerTexts()
  const badLoginUrl = new URL(badLoginPage.url())
  const badLoginWarning = await badLoginPage.locator('.el-message--warning').count()
  check('登录提交去除账号两端空白', submittedUsers.length === 1 && submittedUsers[0] === '2023034743010')
  check(
    '登录：40100 只提示一次且不改写登录页 URL',
    badLoginMessages.length === 1
      && badLoginMessages[0].includes('用户名或密码错误')
      && badLoginWarning === 0
      && badLoginUrl.pathname === '/login' && badLoginUrl.search === '',
    JSON.stringify({ messages: badLoginMessages, warning: badLoginWarning, url: badLoginPage.url() })
  )
  for (const [width, gap] of [[375, ' '], [430, '　'], [768, '   ']]) {
    await badLoginPage.setViewportSize({ width, height: 812 })
    await badLoginPage.locator('.login-card input').first().fill(gap)
    await badLoginPage.getByRole('button', { name: '登录' }).click()
    const layout = await badLoginPage.evaluate(() => ({
      height: document.querySelector('.login-page').getBoundingClientRect().height,
      font: parseFloat(getComputedStyle(document.querySelector('.login-card input')).fontSize),
      overflow: document.documentElement.scrollWidth - innerWidth
    }))
    check('空白账号不发送请求且登录页适合触屏 ' + width, submittedUsers.length === 1 &&
      layout.height >= 811 && layout.overflow <= 1 && (width >= 768 || layout.font >= 16), JSON.stringify(layout))
  }
  await badLoginCtx.close()

  // 角色守卫
  const teacherGuard = await newContext(browser, 'TEACHER', 'glass', { width: 1440, height: 900 })
  const tp = await teacherGuard.newPage()
  await tp.goto(BASE + '/today', { waitUntil: 'domcontentloaded' })
  await tp.waitForURL((url) => new URL(url).pathname === '/teacher', { timeout: 15000 }).catch(() => {})
  check('守卫：教师访问学生页回教师首页', new URL(tp.url()).pathname === '/teacher', tp.url())
  await teacherGuard.close()

  const studentGuard = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 })
  const sp = await studentGuard.newPage()
  await sp.goto(BASE + '/teacher/reviews', { waitUntil: 'domcontentloaded' })
  await sp.waitForURL('**/today', { timeout: 15000 }).catch(() => {})
  check('守卫：学生访问教师页回今日', sp.url().includes('/today'), sp.url())
  await studentGuard.close()

  // 本地缓存缺角色：先放行，/me 补角色后必须纠正到正确首页
  const unknownCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 }, { storedRole: '' })
  const unknownPage = await unknownCtx.newPage()
  await unknownPage.goto(BASE + '/teacher/reviews', { waitUntil: 'domcontentloaded' })
  await unknownPage.waitForURL((url) => new URL(url).pathname === '/today', { timeout: 15000 }).catch(() => {})
  check('守卫：角色未知时按 /me 纠正', new URL(unknownPage.url()).pathname === '/today', unknownPage.url())
  await unknownCtx.close()

  // ---------- 教师桌面 ----------
  setStage('教师桌面')
  const teacherCtx = await newContext(browser, 'TEACHER', 'glass', { width: 1440, height: 900 })
  const tpage = await teacherCtx.newPage()
  await open(tpage, '/teacher')
  await checkNext('教学概览：四张指标卡', async () => (await tpage.locator('.stat-card').count()) >= 4)
  await tpage.locator('.error-row').nth(4).waitFor({ timeout: 10000 })
  const teacherOverviewLayout = await tpage.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('.error-row'))
    const last = rows.at(-1)?.getBoundingClientRect()
    return {
      statCards: document.querySelectorAll('.stat-card').length,
      errorRows: rows.length,
      allErrorRowsVisible: rows.every((row) => {
        const style = getComputedStyle(row)
        return style.display !== 'none' && style.visibility !== 'hidden' && row.getBoundingClientRect().height > 0
      }),
      lastErrorBottom: last ? Math.ceil(last.bottom) : null,
      viewportHeight: window.innerHeight
    }
  })
  check(
    '教学概览：900px 保留四卡与全部错因',
    teacherOverviewLayout.statCards === 4
      && teacherOverviewLayout.errorRows === 5
      && teacherOverviewLayout.allErrorRowsVisible
      && teacherOverviewLayout.lastErrorBottom !== null
      && teacherOverviewLayout.lastErrorBottom <= 900,
    JSON.stringify(teacherOverviewLayout)
  )

  // avgMastery=null（无作答样本）不是 0%：不得显示 0%，也不得被当成学困生放进“需关注”
  await checkNext('教学概览：无掌握度学生不误标学困生', async () => {
    const attentionText = await tpage.locator('.student-list').innerText().catch(() => '')
    const zeroPct = await tpage.locator('.student-row').filter({ hasText: '掌握度 0%' }).count()
    return attentionText.includes('张*') && !attentionText.includes('李*') && zeroPct === 0
  })

  // 1080p 守卫：答辩投影即 1920x1080，该高度不得命中压缩媒体查询（当前阈值 max-height:900px）。
  // 断言用计算样式数值（基础间距 20/16/16/10，压缩后会变 12/8/8/6），不用像素截图，
  // 避免 CI runner 字体/系统渲染差异造成抖动；与上方 900px 检查互为两侧守卫。
  const guardCtx = await newContext(browser, 'TEACHER', 'glass', { width: 1920, height: 1080 })
  const guardPage = await guardCtx.newPage()
  await open(guardPage, '/teacher')
  await waitFor(async () => (await guardPage.locator('.stat-card').count()) >= 4)
  await guardPage.locator('.error-row').nth(4).waitFor({ timeout: 10000 }).catch(() => {})
  const guardLayout = await guardPage.evaluate(() => {
    const px = (selector, property) => {
      const element = document.querySelector(selector)
      return element ? parseFloat(getComputedStyle(element)[property]) : null
    }
    return {
      viewportHeight: window.innerHeight,
      statRowMarginTop: px('.stat-row', 'marginTop'),
      statRowPaddingTop: px('.stat-row', 'paddingTop'),
      pageHeadMarginBottom: px('.page-head', 'marginBottom'),
      errorBarsGap: px('.error-bars', 'rowGap')
    }
  })
  check(
    '教学概览：1080p 保持未压缩间距',
    guardLayout.viewportHeight === 1080
      && guardLayout.statRowMarginTop === 20
      && guardLayout.statRowPaddingTop === 16
      && guardLayout.pageHeadMarginBottom === 16
      && guardLayout.errorBarsGap === 10,
    JSON.stringify(guardLayout)
  )
  await guardCtx.close()

  await open(tpage, '/teacher/reviews')
  await checkNext('评阅：队列已渲染', async () => (await tpage.locator('.el-table__row').count()) >= 2)
  // 按缺失证据的记录定位，导航和批量操作不参与行内按钮的选择。
  await tpage.locator('.el-table__row').filter({ hasText: '李*' }).getByRole('button', { name: '评阅', exact: true }).click()
  await checkNext('评阅：无证据提示', async () => (await tpage.getByText('证据不完整').count()) >= 1)
  check('评阅：无证据禁用通过', await tpage.locator('.el-radio-button').first().evaluate(el => el.className.includes('is-disabled')))
  check('评阅：默认退回', await tpage.locator('.el-radio-button').nth(1).evaluate(el => el.className.includes('is-active')))
  const reviewBox = await tpage.locator('.review-drawer').boundingBox()
  check('评阅：抽屉铺满视口', !!reviewBox && reviewBox.height > 800, JSON.stringify(reviewBox))
  await tpage.keyboard.press('Escape')
  await tpage.locator('.review-drawer').waitFor({ state: 'hidden' })

  await tpage.locator('.el-table__row').first().getByRole('button', { name: '评阅' }).click()
  await checkNext('评阅：待评阅可填写评语', async () => {
    const textarea = tpage.locator('.review-drawer textarea')
    return await textarea.inputValue() === '' && await textarea.isEditable()
  })
  let reviewWrites = 0
  tpage.on('request', req => {
    if (req.method() === 'POST' && req.url().includes('/api/teacher/reviews/')) reviewWrites++
  })
  const form = tpage.locator('.review-drawer')
  for (const i of [0, 2, 4]) {
    await form.locator('.score-pill').nth(i).click()
    await form.locator('textarea').fill('模拟评语' + i)
    await form.getByRole('button', { name: '提交评阅', exact: true }).click()
    const dialog = tpage.locator('.el-message-box')
    await dialog.getByRole('button', { name: '再检查一下' }).click()
    await dialog.waitFor({ state: 'hidden' })
    check('评阅取消确认不提交且保留评语 ' + (i + 1), reviewWrites === 0 &&
      await form.locator('textarea').inputValue() === '模拟评语' + i)
  }
  await tpage.keyboard.press('Escape')
  await form.waitFor({ state: 'hidden' })
  await tpage.locator('.status-select').click()
  await tpage.locator('.el-select-dropdown__item:visible').filter({ hasText: '已评阅' }).click()
  await tpage.locator('.el-table__row').filter({ hasText: '王同学' }).getByRole('button', { name: '评阅' }).click()
  await checkNext('评阅：已通过显示教师评语', async () => {
    const textarea = tpage.locator('.review-drawer textarea')
    return await textarea.inputValue() === '讲解准确，可继续练习' && !await textarea.isEditable()
  })
  await tpage.keyboard.press('Escape')
  await form.waitFor({ state: 'hidden' })
  await tpage.locator('.el-table__row').filter({ hasText: '赵同学' }).getByRole('button', { name: '评阅' }).click()
  await checkNext('评阅：已退回显示教师意见', async () => {
    const textarea = tpage.locator('.review-drawer textarea')
    return await textarea.inputValue() === '请补充连接条件的书写' && !await textarea.isEditable()
  })
  await tpage.keyboard.press('Escape')
  await form.waitFor({ state: 'hidden' })

  // 导出超限闭环（阻断1）：超限 → 提示"设置起止日期缩小范围" → 老师照做 → 成功导出
  await tpage.getByRole('button', { name: '导出留痕' }).click()
  await checkNext('评阅导出：超限提示可照做', async () =>
    (await tpage.getByText('导出数据过大').count()) >= 1)
  await tpage.locator('.export-date').nth(0).fill('2026-11-01')
  await tpage.keyboard.press('Escape')
  await tpage.locator('.export-date').nth(1).fill('2026-11-02')
  await tpage.keyboard.press('Escape')
  const csvDownloadEvent = tpage.waitForEvent('download', { timeout: 10000 }).catch(() => null)
  await tpage.getByRole('button', { name: '导出留痕' }).click()
  await checkNext('评阅导出：按日期缩小后导出成功', async () =>
    (await tpage.getByText('已导出评阅留痕 CSV').count()) >= 1)
  // 只查 toast 不够：blob URL 若被立刻回收，浏览器根本收不到下载事件
  const csvDownload = await csvDownloadEvent
  const csvFilename = csvDownload ? await csvDownload.suggestedFilename() : ''
  check(
    '评阅导出：浏览器真的收到 CSV 下载事件',
    !!csvDownload && /-\d{8}\.csv$/.test(csvFilename),
    JSON.stringify({ csvFilename })
  )

  // avgMastery=null 的班级行显示破折号，不能显示 0%
  await open(tpage, '/teacher/class')
  await checkNext('班级：两名学生', async () => (await tpage.locator('.el-table__row').count()) >= 2)
  await checkNext('班级：正确率取后端字段', async () => (await tpage.locator('.el-table').innerText()).includes('55%'))
  await checkNext('班级：无掌握度显示破折号', async () => {
    const rowText = await tpage.locator('.el-table__row').filter({ hasText: '李*' }).innerText()
    return rowText.includes('—') && !rowText.includes('0%')
  })
  await tpage.getByRole('button', { name: '学习记录' }).first().click()
  await checkNext('班级：学习记录抽屉', async () => await tpage.locator('.student-drawer').isVisible())
  await tpage.keyboard.press('Escape'); await sleep(400)

  // 竞态：先点张*（响应延迟 1200ms），再快速改点李*；旧响应后到，详情必须仍是李*
  learningRecordsDelayUserId = 2
  await sleep(200)
  await tpage.locator('.el-table__row').filter({ hasText: '张*' }).getByRole('button', { name: '学习记录' }).click()
  await sleep(200)
  await tpage.keyboard.press('Escape')
  await sleep(600)
  await tpage.locator('.el-table__row').filter({ hasText: '李*' }).getByRole('button', { name: '学习记录' }).click()
  await sleep(1600)
  const lateDetailName = (await tpage.locator('.student-drawer .summary-name').innerText().catch(() => '')).trim()
  learningRecordsDelayUserId = 0
  check('班级：快速切换后详情属于最后点击的学生', lateDetailName === '李*', JSON.stringify({ lateDetailName }))
  await tpage.keyboard.press('Escape'); await sleep(300)
  await teacherCtx.close()

  // ---------- 移动端 ----------
  setStage('移动端')
  const mobileCtx = await newContext(browser, 'STUDENT', 'glass', { width: 390, height: 844 })
  const mp = await mobileCtx.newPage()
  const MOBILE_READY = {
    today: '.metric-card',
    diagnosis: '.upload-card, .page-head',
    'error-book': '.el-table__row',
    portrait: '.metric-bar',
    plan: '.day-card',
    'knowledge-graph': '.graph-node',
    practice: '.finder-card',
    profile: '.quick-links'
  }
  for (const [name, pathname] of STUDENT) {
    await open(mp, pathname)
    await mp.waitForSelector(MOBILE_READY[name], { timeout: 10000 }).catch(() => {})
    await sleep(150)
    const info = await mobileAudit(mp)
    check(`移动端/${name}：无横向溢出`, !info.overflow)
    check(`移动端/${name}：触控≥44`, info.small === 0, `small=${info.small} ${info.sample.join(' | ')}`)
    if (name === 'knowledge-graph') {
      // 页面重载期间 DOM 为空；先等清单与跳转入口真正渲染（期望值不变），超时把等待时长与实际值写进 FAIL detail
      const tagWait = await waitForDetail(async () => {
        const count = await mp.evaluate(() => document.querySelectorAll('.node-tag').length)
        return count >= 12 ? { count } : 0
      }, 20000)
      const jumpWait = await waitForDetail(async () => {
        const count = await mp.locator('.mobile-list-jump').count()
        return count > 0 ? { count } : 0
      }, 20000)
      const tagCount = tagWait.ok ? tagWait.value.count : await mp.evaluate(() => document.querySelectorAll('.node-tag').length).catch(() => -1)
      const jumpCount = jumpWait.ok ? jumpWait.value.count : await mp.locator('.mobile-list-jump').count().catch(() => -1)
      const domState = tagWait.ok && jumpWait.ok ? null : await capturePageState(mp)
      check('移动端/图谱：390宽 scrollWidth 恒为390',
        await mp.evaluate(() => innerWidth === 390 && document.documentElement.scrollWidth === 390))
      const tagHeights = await mp.evaluate(() =>
        Array.from(document.querySelectorAll('.node-tag')).map((el) => Math.round(el.getBoundingClientRect().height))
      )
      check(
        '移动端/图谱：清单替代目标≥44',
        tagHeights.length >= 12 && tagHeights.every((h) => h >= 44),
        `tags=${tagHeights.length} min=${tagHeights.length ? Math.min(...tagHeights) : 0}` +
        ` | 等待 ${tagWait.waitedMs}ms 期望≥12 实际=${tagCount}` +
        ` | 跳转入口等待 ${jumpWait.waitedMs}ms 实际=${jumpCount}` +
        `${domState ? ' | dom=' + JSON.stringify(domState) : ''}`
      )
      let jumpBox = null
      let jumpError = ''
      try {
        jumpBox = await mp.locator('.mobile-list-jump').boundingBox()
      } catch (e) {
        jumpError = ` | boundingBox 失败：${e.message.split('\n')[0]}`
      }
      check('移动端/图谱：清单跳转≥44', !!jumpBox && jumpBox.height >= 44, `${JSON.stringify(jumpBox)}${jumpError}`)

      // 真实双指：用 CDP touch 模拟，避免合成 PointerEvent 的自欺
      const pinchCtx = await newContext(browser, 'STUDENT', 'glass',
        { width: 390, height: 844 }, { hasTouch: true })
      const pinchPage = await pinchCtx.newPage()
      await open(pinchPage, '/knowledge-graph')
      await pinchPage.locator('.graph-svg').scrollIntoViewIfNeeded()
      await sleep(300)
      const pinchBox = await pinchPage.locator('.graph-svg').boundingBox()
      if (!pinchBox) throw new Error('移动端图谱未渲染')
      const scaleBefore = await pinchPage.evaluate(() => {
        const t = document.querySelector('.graph-viewport').getAttribute('transform') || ''
        return Number(t.match(/scale\(([^)]+)\)/)?.[1] || 1)
      })
      const scrollBeforePinch = await pinchPage.evaluate(() => document.querySelector('.main')?.scrollTop ?? 0)
      const cdp = await pinchCtx.newCDPSession(pinchPage)
      const cx = pinchBox.x + pinchBox.width / 2
      const cy = pinchBox.y + pinchBox.height / 2
      await cdp.send('Input.dispatchTouchEvent', {
        type: 'touchStart',
        touchPoints: [{ x: cx - 40, y: cy, id: 1 }, { x: cx + 40, y: cy, id: 2 }]
      })
      await sleep(100)
      await cdp.send('Input.dispatchTouchEvent', {
        type: 'touchMove',
        touchPoints: [{ x: cx - 80, y: cy, id: 1 }, { x: cx + 80, y: cy, id: 2 }]
      })
      await sleep(250)
      await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
      await sleep(300)
      const scaleAfter = await pinchPage.evaluate(() => {
        const t = document.querySelector('.graph-viewport').getAttribute('transform') || ''
        return Number(t.match(/scale\(([^)]+)\)/)?.[1] || 1)
      })
      const scrollAfterPinch = await pinchPage.evaluate(() => document.querySelector('.main')?.scrollTop ?? 0)
      check('移动端/图谱：双指 pinch 放大', scaleAfter >= 1.8, `${scaleBefore}->${scaleAfter}`)
      check('移动端/图谱：双指不滚动页面', scrollAfterPinch === scrollBeforePinch,
        `${scrollBeforePinch}->${scrollAfterPinch}`)
      await pinchCtx.close()
    }
  }
  const originalStem = questionDetail.questionText
  const originalOptions = questionDetail.options
  questionDetail.questionText = '请根据给定的学生表、课程表与选课表，分析连接条件并选择能够保留全部学生信息的查询结果。'.repeat(8)
  questionDetail.options = originalOptions.map((option) => ({ ...option, text: `${option.text}：需要同时说明连接类型、连接条件以及空值保留范围。`.repeat(3) }))
  await mp.setViewportSize({ width: 360, height: 740 })
  await open(mp, '/today')
  await mp.locator('.rec-card').first().getByRole('button', { name: '开始练习' }).click()
  await mp.locator('.practice-drawer .el-radio').first().click()
  await mp.getByRole('button', { name: '查看参考答案' }).click()
  await mp.locator('.answer-panel').waitFor()
  const mobileSubmit = mp.getByRole('button', { name: '提交本题（系统判分）' })
  const mobileSubmitBox = await mobileSubmit.boundingBox()
  check(
    '移动端/练习：360x740 提交按钮首屏可见',
    !!mobileSubmitBox && mobileSubmitBox.y >= 0 && mobileSubmitBox.y + mobileSubmitBox.height <= 740,
    JSON.stringify(mobileSubmitBox)
  )
  await mp.keyboard.press('Escape')
  questionDetail.questionText = originalStem
  questionDetail.options = originalOptions
  await mp.setViewportSize({ width: 390, height: 844 })
  await open(mp, '/knowledge-graph')
  await open(mp, '/knowledge-graph?kpId=KP0012')
  await checkNext('移动端/图谱：换行与主动作可见', async () => {
    const drawerText = await mp.locator('.kp-drawer').innerText()
    const buttonBox = await mp.locator('.kp-drawer .kp-practice').boundingBox()
    return !drawerText.includes('\\n') && !!buttonBox && buttonBox.y >= 0 && buttonBox.y + buttonBox.height <= 844
  })
  await mp.keyboard.press('Escape'); await sleep(300)
  await open(mp, '/portrait')
  await checkNext('移动端/画像：薄弱点名称完整换行', async () =>
    mp.locator('.weak-name').evaluateAll((elements) => elements.every((element) => getComputedStyle(element).whiteSpace === 'normal'))
  )
  await mobileCtx.close()

  // ---------- 教师移动端：触控与横向溢出 ----------
  setStage('教师移动端')
  const teacherMobileCtx = await newContext(browser, 'TEACHER', 'glass', { width: 390, height: 844 })
  const tmp = await teacherMobileCtx.newPage()
  const TEACHER_MOBILE_READY = { 'teacher-reviews': '.mobile-card', 'teacher-class': '.mobile-card' }
  for (const [name, pathname] of [['teacher-overview', '/teacher'], ...TEACHER]) {
    await open(tmp, pathname)
    const ready = name === 'teacher-overview' ? '.stat-card' : TEACHER_MOBILE_READY[name]
    await tmp.waitForSelector(ready, { timeout: 10000 }).catch(() => {})
    await sleep(200)
    const info = await mobileAudit(tmp)
    check(`移动端/${name}：无横向溢出`, !info.overflow)
    check(`移动端/${name}：触控≥44`, info.small === 0, `small=${info.small} ${info.sample.join(' | ')}`)
  }
  await teacherMobileCtx.close()

  // ---------- axe（双主题：学生 8 + 教师 3 + 登录 1 + 403/404 2；玻璃移动端学生 3 + 教师 3；计划超时错误态并入 glass/plan） ----------
  setStage('a11y')
  const a11y = []
  const planTimeoutCtx = await newContext(browser, 'STUDENT', 'glass', { width: 1440, height: 900 })
  await planTimeoutCtx.route(/\/api\/plans(?:\?|$)/, async route => {
    await sleep(16000)
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ code: 0, data: plans, timestamp: Date.now() }) })
  })
  const planTimeoutPage = await planTimeoutCtx.newPage()
  await planTimeoutPage.goto(BASE + '/plan', { waitUntil: 'domcontentloaded' })
  await planTimeoutPage.locator('.page-state .el-alert--error').getByText('请求超时，请稍后重试').waitFor({ timeout: 20000 })
  // 错误态并入既有 a11y/glass/plan 断言，不新增独立页
  const planTimeoutViolations = await axeScan(planTimeoutPage)
  await planTimeoutCtx.close()

  const mobileAxeCtx = await newContext(browser, 'STUDENT', 'glass', { width: 390, height: 844 })
  const mobileAxePage = await mobileAxeCtx.newPage()
  for (const [name, pathname] of [['today', '/today'], ['plan', '/plan'], ['portrait', '/portrait']]) {
    await open(mobileAxePage, pathname)
    await sleep(300)
    const v = await axeScan(mobileAxePage)
    a11y.push({ theme: 'glass', page: `mobile-${name}`, violations: v })
    check(`a11y/mobile/${name}`, v.length === 0, JSON.stringify(v))
  }
  await mobileAxeCtx.close()

  const teacherAxeCtx = await newContext(browser, 'TEACHER', 'glass', { width: 390, height: 844 })
  const teacherAxePage = await teacherAxeCtx.newPage()
  for (const [name, pathname] of [['teacher-overview', '/teacher'], ...TEACHER]) {
    await open(teacherAxePage, pathname)
    if (name === 'teacher-reviews') await fillExportDates(teacherAxePage)
    await sleep(300)
    const v = await axeScan(teacherAxePage)
    a11y.push({ theme: 'glass', page: `mobile-${name}`, violations: v })
    check(`a11y/mobile/${name}`, v.length === 0, JSON.stringify(v))
  }
  await teacherAxeCtx.close()

  for (const theme of ['glass', 'glass-dark']) {
    const ctx = await newContext(browser, 'STUDENT', theme, { width: 1440, height: 900 })
    const p = await ctx.newPage()
    for (const [name, pathname] of STUDENT) {
      await open(p, pathname)
      await sleep(300)
      const v = await axeScan(p)
      const errorViolations = theme === 'glass' && name === 'plan' ? planTimeoutViolations : []
      const violations = [...v, ...errorViolations]
      const buttonContrast = theme === 'glass-dark' ? await primaryButtonContrast(p) : null
      a11y.push({ theme, page: name, violations, buttonContrast })
      check(`a11y/${theme}/${name}`, violations.length === 0 && (buttonContrast === null || buttonContrast.ratio >= 4.5), JSON.stringify({ violations, buttonContrast }))
    }
    await ctx.close()
    const tctx = await newContext(browser, 'TEACHER', theme, { width: 1440, height: 900 })
    const tp2 = await tctx.newPage()
    for (const [name, pathname] of [['teacher-overview', '/teacher'], ...TEACHER]) {
      await open(tp2, pathname)
      // 日期框必须填值后再扫：空输入的 value 不渲染，color-contrast 扫不到文字色（1.49:1 曾因此漏网）
      if (name === 'teacher-reviews') await fillExportDates(tp2)
      await sleep(300)
      const v = await axeScan(tp2)
      const buttonContrast = theme === 'glass-dark' ? await primaryButtonContrast(tp2) : null
      a11y.push({ theme, page: name, violations: v, buttonContrast })
      check(`a11y/${theme}/${name}`, v.length === 0 && (buttonContrast === null || buttonContrast.ratio >= 4.5), JSON.stringify({ violations: v, buttonContrast }))
    }
    await tctx.close()

    // 登录 / 403 / 404：登录页无 token，403/404 需 token 才不会被守卫送回登录
    const lctx = await newContext(browser, 'STUDENT', theme, { width: 1440, height: 900 }, { token: false })
    const lp = await lctx.newPage()
    await openLogin(lp)
    const lv = await axeScan(lp)
    a11y.push({ theme, page: 'login', violations: lv })
    check(`a11y/${theme}/login`, lv.length === 0, JSON.stringify(lv))
    await lctx.close()

    const sctx = await newContext(browser, 'STUDENT', theme, { width: 1440, height: 900 })
    const sp = await sctx.newPage()
    for (const [name, pathname] of [['forbidden', '/403'], ['not-found', '/404']]) {
      await open(sp, pathname)
      await sleep(300)
      const v = await axeScan(sp)
      a11y.push({ theme, page: name, violations: v })
      check(`a11y/${theme}/${name}`, v.length === 0, JSON.stringify(v))
    }
    await sctx.close()
  }
  await studentCtx.close()

  finalizeReloadViolations()
  fs.writeFileSync(path.join(OUT, 'e2e-report.json'), JSON.stringify({ base: BASE, results, a11y }, null, 2), 'utf8')
  const failed = results.filter(r => !r.pass)
  console.log(`\nE2E: ${results.length - failed.length}/${results.length} passed`)
  console.log(`a11y: ${a11y.filter(a => a.violations.length === 0).length}/${a11y.length} pages clean`)
  console.log('REPORT:', path.join(OUT, 'e2e-report.json'))
  process.exitCode = failed.length ? 1 : 0
} catch (e) {
  finalizeReloadViolations()
  const violations = pageStates.flatMap((s) => s.violations.map((v) => `${s.label} ${v.iso} ${v.url}（${v.phase}）`))
  if (violations.length) console.error(`运行期整页 reload ${violations.length} 次：${violations.join(' | ')}`)
  console.error('E2E 执行异常：', e)
  await writeFailureArtifacts(e).catch((err) => console.error('失败现场写入失败：', err))
  process.exitCode = 1
} finally {
  await browser.close()
  await killTree(server)
}
// 显式退出：避免 shell:true 拉起的 Vite 子进程/stdio 句柄把事件循环拖住（#53 曾挂到 CI 20 分钟超时）
process.exit(process.exitCode ?? 0)
