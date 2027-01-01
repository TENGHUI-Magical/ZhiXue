/** 在打开浏览器前让 Vite 处理懒加载路由，避免首访才发现新的组件样式依赖。 */
export function prewarmTargets(views) {
  const modules = views.filter(name => name.endsWith('.vue')).map(name => '/src/views/' + encodeURIComponent(name))
  return ['/', '/src/main.ts', '/src/App.vue', ...new Set(modules.sort())]
}

/** 只允许预热和主动导航窗口吸收重载。正式断言期间即使导航类型稍后才确定也要留痕。 */
export function recordLoad(state, record, reloadEvents) {
  state.loads.push(record)
  state.lastLoadAt = record.at
  if (state.watching) {
    state.violations.push(record)
    reloadEvents.push(record)
  }
}

export function reportReloads(states, check) {
  for (const state of states) {
    if (!state.violations.length) continue
    const detail = state.violations.map(v => v.iso + '@' + v.url + '（阶段：' + v.phase + '）').join(' | ')
    check('运行期整页 reload：' + state.label, false, '共 ' + state.violations.length + ' 次：' + detail)
  }
}
