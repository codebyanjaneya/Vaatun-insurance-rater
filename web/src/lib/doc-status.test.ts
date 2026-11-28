// Run: npm test (Node's built-in runner; TypeScript types are stripped natively by Node >= 22.18)
import assert from "node:assert/strict";
import { test } from "node:test";

import { effectiveStatus, reprocessAvailability, statusBadge } from "./doc-status.ts";

const BASE = {
  queued: { label: "Queued", tone: "neutral" },
  processing: { label: "Processing", tone: "info" },
  quota_blocked: { label: "Waiting for quota", tone: "warning" },
  completed: { label: "Completed", tone: "success" },
  partial: { label: "Incomplete", tone: "warning" },
  failed: { label: "Failed", tone: "danger" },
} as const;
const final = { is_final: true };

test("a failed reprocess with an available analysis is not shown or counted as a failed document", () => {
  const job = { status: "failed", kind: "reprocess" } as const;
  assert.equal(effectiveStatus(job, final), "completed");
  assert.equal(statusBadge(job, final, BASE)?.label, "Completed · reprocess failed");
  assert.equal(effectiveStatus({ status: "partial", kind: "reprocess" }, final), "completed");
});

test("an ordinary failed extraction stays failed", () => {
  assert.equal(effectiveStatus({ status: "failed", kind: "extract" }, null), "failed");
  assert.equal(statusBadge({ status: "failed", kind: "extract" }, null, BASE)?.label, "Failed");
  // a reprocess job without any final analysis is not dressed up as completed
  assert.equal(effectiveStatus({ status: "failed", kind: "reprocess" }, { is_final: false }), "failed");
});

test("an active reprocess keeps the completed analysis visible in its label", () => {
  assert.match(statusBadge({ status: "processing", kind: "reprocess" }, final, BASE)!.label, /^Completed · reprocessing/);
});

test("reprocess availability explains unauthorised, mock and replay cases", () => {
  const live = { extraction_mode: "live", external_processing: false } as const;
  assert.deepEqual(reprocessAvailability({ is_sample: true }, live), { allowed: true });
  const denied = reprocessAvailability({ is_sample: false }, live);
  assert.equal(denied.allowed, false);
  assert.match(denied.reason!, /not authorised/);
  assert.equal(reprocessAvailability({ is_sample: true }, { extraction_mode: "mock", external_processing: true }).allowed, false);
  const replay = reprocessAvailability({ is_sample: true }, { extraction_mode: "replay", external_processing: false });
  assert.equal(replay.allowed, true);
  assert.match(replay.reason!, /saved results/);
  assert.equal(reprocessAvailability({ is_sample: true }, null).allowed, false);
});
