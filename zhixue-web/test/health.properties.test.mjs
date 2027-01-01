import { test } from "node:test";
import assert from "node:assert/strict";
import { waitBackendHealthy } from "../e2e/real/health.mjs";

test("健康等待优先匿名，仅在 40100 时登录，过期后恢复匿名再试", async () => {
  const healthy = [
    { db: "UP", redis: "UP", ai: "DEGRADED", status: "DEGRADED" },
    { db: "HIDDEN", redis: "HIDDEN", ai: "HIDDEN", status: "UP" }
  ];
  for (const data of healthy) for (const failures of [0, 1, 3]) for (const challenges of [0, 1, 3]) {
    const calls = [];
    const expected = Array(failures).fill("anonymous");
    const replies = Array.from({ length: failures }, (_, i) => i === 0 ? "等待" :
      { code: 0, data: { db: "DEGRADED", redis: "UP", status: "DEGRADED" } });
    for (let i = 0; i < challenges; i++) {
      expected.push("anonymous", "login", "test-" + i);
      replies.push({ code: 40100 }, { code: 0, data: { token: "test-" + i } });
      if (i < challenges - 1) replies.push({ code: 40100 });
    }
    if (!challenges) expected.push("anonymous");
    replies.push({ code: 0, data });
    const actual = await waitBackendHealthy({
      backend: "http://mock.invalid", username: "test", password: "fixture", log: () => {},
      sleep: async () => assert.ok(calls.length <= expected.length, JSON.stringify(calls)),
      request: async (url, options) => {
        const login = url.endsWith("/api/auth/login");
        calls.push(login ? "login" : options.headers.satoken ?? "anonymous");
        if (!login) assert.equal(new URL(url).pathname, "/api/system/health");
        const response = replies.shift();
        return new Response(typeof response === "string" ? response : JSON.stringify(response));
      }
    });
    assert.deepEqual(calls, expected);
    assert.deepEqual(actual, data);
  }
});
