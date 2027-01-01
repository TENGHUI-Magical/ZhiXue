import { test } from "node:test";
import assert from "node:assert/strict";
import { saveSession, clearSession, getToken, getUser, onSessionChange } from "../src/utils/authSession.ts";

const user = { userId: 2, username: "tester", realName: "测试", role: "STUDENT" };

function storage(t) {
  const values = new Map();
  const before = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const originalWindow = Object.getOwnPropertyDescriptor(globalThis, "window");
  Object.defineProperty(globalThis, "localStorage", { configurable: true, value: {
    getItem: k => values.get(k) ?? null,
    setItem: (k, v) => values.set(k, v),
    removeItem: k => values.delete(k)
  } });
  Object.defineProperty(globalThis, "window", { configurable: true, value: new EventTarget() });
  t.after(() => {
    clearSession();
    for (const [key, descriptor] of [["window", originalWindow], ["localStorage", before]]) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  });
  return values;
}

test("缺失和脏时间戳最多补记一次，跨过七天后同时清掉内存和存储", t => {
  const values = storage(t);
  const start = Date.UTC(2026, 0, 1);
  let now = start;
  const original = Date.now;
  Date.now = () => now;
  t.after(() => { Date.now = original; });
  for (const value of [undefined, "", "NaN", "-42", "Infinity", "0", "abc"]) {
    now = start;
    saveSession("test-token", user);
    values.set("satoken_issued_at", value);
    for (const elapsed of [0, 1, 2000, 604800000]) {
      now = start + elapsed;
      assert.equal(getToken(), "test-token");
      assert.equal(values.get("satoken_issued_at"), String(start));
    }
    now++;
    assert.equal(getToken(), null);
    assert.equal(getUser(), null);
    assert.equal(values.size, 0);
  }
});

test("角色缓存字段缺失、类型错误或角色未知时拒绝信任", t => {
  const values = storage(t);
  for (const role of ["STUDENT", "TEACHER"]) {
    const valid = { ...user, role };
    values.set("zhixue_user", JSON.stringify(valid));
    assert.deepEqual(getUser(), valid);
    for (const key of Object.keys(valid)) for (const bad of [null, undefined, {}, [], false]) {
      values.set("zhixue_user", JSON.stringify({ ...valid, [key]: bad }));
      assert.equal(getUser(), null, key);
    }
  }
  for (const role of ["ADMIN", "teacher", "STUDENT ", ""]) {
    values.set("zhixue_user", JSON.stringify({ ...user, role }));
    assert.equal(getUser(), null);
  }
});

test("其他标签页退出后停止使用旧凭证，不响应无关键或退订后的事件", t => {
  const values = storage(t);
  const emit = key => window.dispatchEvent(Object.assign(new Event("storage"), { key }));
  for (const key of [null, "satoken"]) {
    saveSession("test-token", user);
    const states = [];
    const stop = onSessionChange(state => states.push(state));
    for (const ignored of ["theme", "other", "zhixue_user"]) emit(ignored);
    values.clear();
    emit(key);
    assert.equal(getToken(), null);
    assert.equal(getUser(), null);
    stop();
    emit(key);
    assert.deepEqual(states, [false]);
  }
});
