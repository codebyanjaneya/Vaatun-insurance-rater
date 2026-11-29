// Run: npm test. Fake fetch/clock: no network.
import assert from "node:assert/strict";
import { test } from "node:test";

import { StartupTimeout, ensureAwake, fetchIdempotent, resetStartup, startup } from "./startup.ts";

const policy = { attemptTimeoutMs: 1_000, budgetMs: 10_000, delaysMs: [1_000, 2_000] };

function fake(responses: (number | "down")[]) {
  let t = 0;
  const calls: string[] = [];
  const states: string[] = [];
  const deps = {
    fetch: (async (url: string) => {
      calls.push(String(url));
      const r = responses.shift() ?? "down";
      if (r === "down") throw new TypeError("Failed to fetch");
      return new Response(null, { status: r });
    }) as typeof fetch,
    sleep: async (ms: number) => { states.push(startup.get()); t += ms; },
    now: () => t,
  };
  return { deps, calls, states };
}

test("a sleeping service is retried until it answers, showing the waking state meanwhile", async () => {
  resetStartup();
  const f = fake(["down", 503, 200]);
  const res = await fetchIdempotent("https://api/x", {}, policy, f.deps);
  assert.equal(res.status, 200);
  assert.equal(f.calls.length, 3);
  assert.deepEqual(f.states, ["waking", "waking"]);
  assert.equal(startup.get(), "idle");
});

test("authentication and API errors are returned at once, not retried", async () => {
  for (const status of [401, 404, 409, 500]) {
    resetStartup();
    const f = fake([status]);
    assert.equal((await fetchIdempotent("https://api/x", {}, policy, f.deps)).status, status);
    assert.equal(f.calls.length, 1);
  }
});

test("the retry budget is bounded", async () => {
  resetStartup();
  const f = fake([]);
  await assert.rejects(fetchIdempotent("https://api/x", {}, policy, f.deps), StartupTimeout);
  assert.ok(f.calls.length <= 6, `${f.calls.length} attempts`);
  assert.equal(startup.get(), "idle");
});

test("non-idempotent requests are never retried", async () => {
  await assert.rejects(fetchIdempotent("https://api/x", { method: "POST" }, policy, fake([]).deps), /refusing to retry/);
});

test("ensureAwake checks /health once, and not again while the service answered recently", async () => {
  resetStartup();
  const f = fake(["down", 200]);
  await ensureAwake("https://api", policy, f.deps);
  assert.deepEqual(f.calls, ["https://api/health", "https://api/health"]);
  await ensureAwake("https://api", policy, f.deps);
  assert.equal(f.calls.length, 2, "no extra request (no keep-alive)");
});
