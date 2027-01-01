/** 首查提前，不增加总次数。慢请求跳过当前时点，保留第六十秒的最后一次机会。 */
export function startOcrPolling(query: () => Promise<void>, expire: () => void) {
  let attempts = 0, ticks = 0, busy = false, stopped = false;
  const run = async () => {
    if (busy || stopped) return;
    if (attempts === 30) {
      stop();
      expire();
      return;
    }
    attempts++;
    busy = true;
    try {
      await query();
    } finally {
      busy = false;
    }
  };
  const first = window.setTimeout(run, 1500);
  const timer = window.setInterval(() => {
    if (++ticks === 29 && attempts === 29) return;
    return run();
  }, 2000);
  function stop() {
    stopped = true;
    window.clearTimeout(first);
    window.clearInterval(timer);
  }
  return stop;
}
