// Cold-start handling for a backend that sleeps when idle (e.g. a free web-service tier). Only safe-to-repeat
// requests are retried, within a bounded budget; there is no periodic keep-alive. Non-idempotent requests (upload,
// reprocess, retry, clarification, delete) are sent once, after an optional wake-up check of /health.

export type StartupState = "idle" | "waking";

let state: StartupState = "idle";
let lastResponse = 0; // when the backend last answered (any non-gateway response)
const AWAKE_FOR_MS = 10 * 60_000; // well inside the idle period after which the service sleeps
const listeners = new Set<() => void>();

function setState(s: StartupState) {
  if (s === state) return;
  state = s;
  listeners.forEach((l) => l());
}

/** Test hook. */
export function resetStartup() {
  state = "idle";
  lastResponse = 0;
}

export const startup = {
  get: (): StartupState => state,
  subscribe: (l: () => void) => {
    listeners.add(l);
    return () => listeners.delete(l);
  },
};

export class StartupTimeout extends Error {
  constructor() {
    super("The rating service did not respond. It may still be starting, or it may be unavailable.");
    this.name = "StartupTimeout";
  }
}

export interface RetryPolicy {
  attemptTimeoutMs: number; // abort one attempt after this long
  budgetMs: number;         // give up after this much total time
  delaysMs: number[];       // waits between attempts (last value repeats)
}

// Render documents cold starts of up to about a minute.
export const DEFAULT_POLICY: RetryPolicy = { attemptTimeoutMs: 25_000, budgetMs: 100_000, delaysMs: [1_500, 3_000, 5_000, 8_000] };

/** Gateway answers a sleeping or booting service gives before the app itself responds. */
export function isStartupStatus(status: number): boolean {
  return status === 502 || status === 503 || status === 504;
}

type Deps = { fetch: typeof fetch; sleep: (ms: number) => Promise<void>; now: () => number };
const realDeps = (): Deps => ({ fetch: (...a) => fetch(...a), sleep: (ms) => new Promise((r) => setTimeout(r, ms)), now: () => Date.now() });

async function attempt(deps: Deps, url: string, init: RequestInit, timeoutMs: number): Promise<Response> {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    return await deps.fetch(url, { ...init, signal: ctl.signal });
  } finally {
    clearTimeout(timer);
  }
}

/**
 * A safe-to-repeat request (GET) that tolerates a sleeping backend: network failures, timeouts and 502/503/504 are
 * retried with backoff until the budget runs out, showing the "waking up" state meanwhile. Any other response
 * (including 401 and API errors) is returned at once for the caller to report.
 */
export async function fetchIdempotent(url: string, init: RequestInit = {}, policy = DEFAULT_POLICY, deps = realDeps()): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD") throw new Error(`refusing to retry a ${method} request`);
  const start = deps.now();
  for (let i = 0; ; i++) {
    try {
      const res = await attempt(deps, url, init, policy.attemptTimeoutMs);
      if (!isStartupStatus(res.status)) {
        lastResponse = deps.now();
        setState("idle");
        return res;
      }
    } catch {
      // network error or attempt timeout: the service may be starting
    }
    const wait = policy.delaysMs[Math.min(i, policy.delaysMs.length - 1)];
    if (deps.now() - start + wait >= policy.budgetMs) {
      setState("idle");
      throw new StartupTimeout();
    }
    setState("waking");
    await deps.sleep(wait);
  }
}

/** Before a non-idempotent request: make sure the backend is up (GET /health), so the request itself is sent once. */
export async function ensureAwake(baseUrl: string, policy = DEFAULT_POLICY, deps = realDeps()): Promise<void> {
  if (lastResponse && deps.now() - lastResponse < AWAKE_FOR_MS) return; // answered recently: no extra request
  const res = await fetchIdempotent(`${baseUrl}/health`, { cache: "no-store" }, policy, deps);
  if (!res.ok) throw new StartupTimeout();
}
