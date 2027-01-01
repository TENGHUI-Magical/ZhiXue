import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdtempSync, readFileSync, unlinkSync, rmdirSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { prewarmTargets, recordLoad, reportReloads } from "../e2e/monitor.mjs";

test("预取不同入口卡住时看门狗以失败退出，保留已执行和未执行的证据", () => {
  // 仅替换子进程的本地 Vite 响应，不启动浏览器，不连接外部服务。
  const driver = `
    let calls = 0;
    globalThis.fetch = async () => {
      if (++calls === Number(process.env.STALL_AT)) {
        await new Promise(resolve => setTimeout(resolve, 30000));
      }
      return new Response("ok");
    };
    await import("./e2e/verify.mjs");
  `;
  for (const at of [2, 3, 5]) {
    const out = mkdtempSync(join(tmpdir(), "zhixue-watchdog-"));
    const file = join(out, "e2e-report.json");
    try {
      const run = spawnSync(process.execPath, ["--input-type=module", "-e", driver], {
        cwd: new URL("../", import.meta.url),
        env: { ...process.env, STALL_AT: String(at), E2E_OUT: out, E2E_WATCHDOG_MS: "500" },
        encoding: "utf8", timeout: 15000
      });
      assert.equal(run.status, 1, run.stderr);
      const report = JSON.parse(readFileSync(file, "utf8"));
      assert.equal(report.partial, true);
      assert.match(report.error, /看门狗超时/);
      assert.equal(report.vite.prewarm.length, at - 2);
      assert.ok(report.notRunChecks.length > 0);
      assert.deepEqual(report.passedChecks, []);
    } finally {
      if (existsSync(file)) unlinkSync(file);
      rmdirSync(out);
    }
  }
});

test("所有懒加载视图在首访前预取一次，顺序和非页面文件不影响结果", () => {
  for (const count of [0, 1, 3, 14, 40]) {
    const views = Array.from({ length: count }, (_, i) => "View " + i + ".vue");
    views.push("TeacherReviews.vue", "DiagnosisWorkbench.vue");
    const actual = prewarmTargets([...views, ...views, "index.ts", "README.md"].reverse());
    assert.deepEqual(actual, prewarmTargets(views));
    assert.deepEqual(actual.slice(0, 3), ["/", "/src/main.ts", "/src/App.vue"]);
    assert.deepEqual(actual.slice(3).map(url => decodeURIComponent(url.split("/").at(-1))).sort(), views.sort());
  }
});

test("穷举六次加载的预热与断言交错，任何一次运行期重载都使对应页面失败", () => {
  for (let mask = 0; mask < 64; mask++) {
    const events = [];
    const reports = [];
    const pages = ["学生", "教师"].map(label => ({ label, loads: [], violations: [] }));
    const expected = [];
    for (let i = 0; i < 6; i++) {
      const state = pages[i % 2];
      const active = Boolean(mask & (1 << i));
      state.watching = active;
      const record = { at: i, iso: "t" + i, url: "/u" + i, phase: state.label };
      recordLoad(state, record, events);
      if (active) expected.push(i);
      record.navType = "reload";
    }
    reportReloads(pages, (name, pass, detail) => reports.push({ name, pass, detail }));
    assert.deepEqual(events.map(v => v.at), expected);
    assert.equal(reports.length, new Set(expected.map(i => i % 2)).size);
    for (const report of reports) assert.equal(report.pass, false);
    for (const i of expected) assert.ok(reports.some(r => r.detail.includes("/u" + i)));
  }
});
