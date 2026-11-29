import { env } from "@/lib/env";
import { createClient } from "@/lib/supabase/client";

import { StartupTimeout, ensureAwake, fetchIdempotent } from "./startup";

import type {
  AnalysisDetail,
  AnalysisSummary,
  ClarificationAnswers,
  ApiErrorBody,
  ConsentAnswers,
  DocumentDetail,
  DocumentList,
  Job,
  Me,
  UploadResponse,
  WorkerStatus,
} from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function accessToken(): Promise<string> {
  const { data } = await createClient().auth.getSession();
  const token = data.session?.access_token;
  if (!token) throw new ApiError(401, "unauthenticated", "Your session has ended. Please sign in again.");
  return token;
}

function startupError() {
  return new ApiError(0, "service_unavailable",
    "The rating service did not respond. It may still be starting after a period of inactivity, or it may be unavailable. Try again in a minute.");
}

function networkError() {
  return new ApiError(0, "network_error", "The rating service could not be reached. Check your connection.");
}

async function wake() {
  try {
    await ensureAwake(env.apiBaseUrl);
  } catch (e) {
    throw e instanceof StartupTimeout ? startupError() : networkError();
  }
}

/** Authenticated request to the backend. Sends the user's Supabase access token, never any secret key. */
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${await accessToken()}`);
  const method = (init.method ?? "GET").toUpperCase();
  const url = `${env.apiBaseUrl}${path}`;
  let res: Response;
  if (method === "GET") {
    try {
      res = await fetchIdempotent(url, { ...init, headers, cache: "no-store" });
    } catch (e) {
      throw e instanceof StartupTimeout ? startupError() : networkError();
    }
  } else {
    // sent exactly once: wake the service first so a cold start cannot swallow the request
    await wake();
    try {
      res = await fetch(url, { ...init, headers, cache: "no-store" });
    } catch {
      throw new ApiError(0, "network_error",
        "The request may not have reached the rating service. Check the policy history before trying again.");
    }
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = (body as ApiErrorBody | null)?.detail;
    const code = typeof detail === "object" && detail ? detail.code : `http_${res.status}`;
    const message =
      typeof detail === "object" && detail ? detail.message : typeof detail === "string" ? detail : res.statusText;
    throw new ApiError(res.status, code, message || "Request failed");
  }
  return body as T;
}

function errorFrom(status: number, body: unknown, fallback: string): ApiError {
  const detail = (body as ApiErrorBody | null)?.detail;
  const code = typeof detail === "object" && detail ? detail.code : `http_${status}`;
  const message = typeof detail === "object" && detail ? detail.message : typeof detail === "string" ? detail : fallback;
  return new ApiError(status, code, message || "Request failed");
}

export interface UploadHandle {
  promise: Promise<UploadResponse>;
  abort: () => void;
}

/** Upload with real byte-level progress (XMLHttpRequest; fetch cannot report upload progress). */
export function uploadWithProgress(
  file: File,
  consent: ConsentAnswers,
  onProgress: (sent: number, total: number) => void,
): UploadHandle {
  const xhr = new XMLHttpRequest();
  const promise = (async () => {
    const token = await accessToken();
    await wake(); // the upload itself is never repeated automatically
    const form = new FormData();
    form.set("file", file);
    form.set("consent_version", consent.consent_version);
    form.set("synthetic_or_deidentified", String(consent.synthetic_or_deidentified));
    form.set("authorised_to_upload", String(consent.authorised_to_upload));
    form.set("storage_and_processing_understood", String(consent.storage_and_processing_understood));
    return new Promise<UploadResponse>((resolve, reject) => {
      xhr.open("POST", `${env.apiBaseUrl}/v1/documents`);
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
      xhr.responseType = "json";
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded, e.total);
      xhr.onload = () =>
        xhr.status >= 200 && xhr.status < 300
          ? resolve(xhr.response as UploadResponse)
          : reject(errorFrom(xhr.status, xhr.response, xhr.statusText));
      xhr.onerror = () => reject(new ApiError(0, "network_error", "The upload could not reach the rating service."));
      xhr.onabort = () => reject(new ApiError(0, "aborted", "Upload cancelled."));
      xhr.send(form);
    });
  })();
  return { promise, abort: () => xhr.abort() };
}

export const api = {
  me: () => request<Me>("/v1/me"),
  workerStatus: () => request<WorkerStatus>("/v1/worker-status"),
  listDocuments: (opts: { limit?: number; before?: string } = {}) => {
    const q = new URLSearchParams();
    if (opts.limit) q.set("limit", String(opts.limit));
    if (opts.before) q.set("before", opts.before);
    return request<DocumentList>(`/v1/documents${q.size ? `?${q}` : ""}`);
  },
  getDocument: (id: string) => request<DocumentDetail>(`/v1/documents/${encodeURIComponent(id)}`),
  documentFileUrl: (id: string) =>
    request<{ url: string; expires_in: number }>(`/v1/documents/${encodeURIComponent(id)}/file`),
  deleteDocument: (id: string) => request<void>(`/v1/documents/${encodeURIComponent(id)}`, { method: "DELETE" }),
  getJob: (id: string) => request<Job>(`/v1/jobs/${encodeURIComponent(id)}`),
  retryJob: (id: string) => request<Job>(`/v1/jobs/${encodeURIComponent(id)}/retry`, { method: "POST" }),
  acceptDocumentConsent: (id: string, consent: ConsentAnswers) =>
    request<{ consent_version: string; already_accepted: boolean }>(`/v1/documents/${encodeURIComponent(id)}/consent`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(consent),
    }),
  reprocessDocument: (id: string) =>
    request<Job>(`/v1/documents/${encodeURIComponent(id)}/reprocess`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true }),
    }),
  getAnalysis: (id: string) => request<AnalysisDetail>(`/v1/analyses/${encodeURIComponent(id)}`),
  submitClarification: (analysisId: string, answers: ClarificationAnswers) =>
    request<AnalysisSummary>(`/v1/analyses/${encodeURIComponent(analysisId)}/clarifications`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers }),
    }),
  uploadDocument: (file: File, consent: ConsentAnswers) => {
    const form = new FormData();
    form.set("file", file);
    form.set("consent_version", consent.consent_version);
    form.set("synthetic_or_deidentified", String(consent.synthetic_or_deidentified));
    form.set("authorised_to_upload", String(consent.authorised_to_upload));
    form.set("storage_and_processing_understood", String(consent.storage_and_processing_understood));
    return request<UploadResponse>("/v1/documents", { method: "POST", body: form });
  },
};
