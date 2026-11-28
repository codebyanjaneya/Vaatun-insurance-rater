"use client";

import { useState, type FormEvent } from "react";
import { AlertCircle, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiError, api } from "@/lib/api/client";
import type { ClarificationAnswers, ClarificationField, ClarificationQuestion } from "@/lib/api/types";

const FIELD_LABELS: Record<string, string> = {
  fuel: "Fuel type",
  cc: "Engine capacity (cc)",
  rto_code: "RTO code",
  business_type: "Business type",
  previous_insurer: "Previous insurer",
  ncb_percent: "No claim bonus (%)",
  addons: "Add-on covers",
  mfg_year: "Manufacture year",
  mfg_month: "Manufacture month",
  cpa_opted: "Compulsory PA included",
  od_term_years: "OD term (years)",
  rto_location: "City of registration",
  insurer: "Insurer",
  policy_type: "Policy type",
};
const OPTION_LABELS: Record<string, string> = {
  petrol: "Petrol", diesel: "Diesel", cng: "CNG", lpg: "LPG", electric: "Electric", hybrid: "Hybrid",
  new: "New vehicle", renewal: "Renewal (same insurer)", rollover: "Rollover (another insurer)",
  comprehensive: "Comprehensive (package: OD + TP)", satp: "Stand-alone third party (TP only)",
  saod: "Stand-alone own damage (OD only)",
};

/** Backend messages start with the field name ("previous_insurer: ..."): show the readable label instead. */
function readable(message: string) {
  return message.replace(/^([a-z_]+):\s*/, (m, name: string) => (FIELD_LABELS[name] ? `${FIELD_LABELS[name]}: ` : m));
}

type Values = Record<string, Record<string, string>>;

const control = "h-9 w-full rounded-md border bg-card px-3 text-sm focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none";

function visible(f: ClarificationField, v: Record<string, string>) {
  return !f.required_if || Object.entries(f.required_if).every(([k, want]) => v[k] === want);
}

/** Typed answers for the dimensions the user filled in completely; partially filled ones are reported. */
function collect(questions: ClarificationQuestion[], values: Values): { answers: ClarificationAnswers; errors: Record<string, string> } {
  const answers: ClarificationAnswers = {};
  const errors: Record<string, string> = {};
  for (const q of questions) {
    const v = values[q.dimension] ?? {};
    const fields = q.fields.filter((f) => visible(f, v));
    const filled = fields.filter((f) => (v[f.name] ?? "") !== "" || f.type === "list");
    const touched = fields.some((f) => (v[f.name] ?? "") !== "");
    if (!touched) continue;
    if (filled.length < fields.length) {
      errors[q.dimension] = "Please complete every field of this question, or leave it all empty.";
      continue;
    }
    const out: Record<string, unknown> = {};
    for (const f of fields) {
      const raw = (v[f.name] ?? "").trim();
      if (f.type === "integer") {
        const n = Number(raw);
        if (!/^\d+$/.test(raw) || (f.min !== undefined && n < f.min) || (f.max !== undefined && n > f.max)) {
          errors[q.dimension] = `${FIELD_LABELS[f.name] ?? f.name} must be a whole number between ${f.min} and ${f.max}.`;
          break;
        }
        out[f.name] = n;
      } else if (f.type === "boolean") {
        out[f.name] = raw === "yes";
      } else if (f.type === "list") {
        out[f.name] = raw ? raw.split(",").map((x) => x.trim()).filter(Boolean) : [];
      } else {
        out[f.name] = raw;
      }
    }
    if (!errors[q.dimension]) answers[q.dimension] = out;
  }
  return { answers, errors };
}

export function ClarificationForm({ analysisId, questions, onDone }: {
  analysisId: string;
  questions: ClarificationQuestion[];
  onDone: () => void;
}) {
  const [values, setValues] = useState<Values>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  const set = (dim: string, name: string, value: string) => {
    setValues((v) => ({ ...v, [dim]: { ...(v[dim] ?? {}), [name]: value } }));
    setFormError(null); // the user is correcting: drop messages that no longer apply
    setErrors((e) => {
      const rest = { ...e };
      delete rest[dim];
      return rest;
    });
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    const { answers, errors } = collect(questions, values);
    setErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length) return;
    if (!Object.keys(answers).length) {
      setFormError("Answer at least one question.");
      return;
    }
    setPending(true);
    try {
      await api.submitClarification(analysisId, answers);
      onDone();                                   // reload: the new analysis version becomes the current one
    } catch (err) {
      const e2 = err instanceof ApiError ? err : null;
      setFormError(
        e2?.code === "stale_analysis" || e2?.code === "already_clarified"
          ? "This analysis was already updated. Reload the page to see the newest version."
          : e2?.message ? readable(e2.message) : "The answers could not be submitted. Please try again.",
      );
      setPending(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid gap-5" noValidate>
      {questions.map((q) => {
        const v = values[q.dimension] ?? {};
        return (
          <fieldset key={q.dimension} className="grid gap-2" disabled={pending}>
            <legend className="mb-1 text-sm">{q.question}</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              {q.fields.filter((f) => visible(f, v)).map((f) => {
                const id = `${q.dimension}-${f.name}`;
                const label = FIELD_LABELS[f.name] ?? f.name;
                return (
                  <div key={f.name} className="grid gap-1">
                    <label htmlFor={id} className="text-[11px] text-muted-foreground">{label}</label>
                    {f.type === "choice" ? (
                      <select id={id} className={control} value={v[f.name] ?? ""} onChange={(e) => set(q.dimension, f.name, e.target.value)}>
                        <option value="">Select…</option>
                        {(f.options ?? []).map((o) => (
                          <option key={o} value={o}>{OPTION_LABELS[o] ?? (f.name === "ncb_percent" ? `${o}%` : o)}</option>
                        ))}
                      </select>
                    ) : f.type === "boolean" ? (
                      <select id={id} className={control} value={v[f.name] ?? ""} onChange={(e) => set(q.dimension, f.name, e.target.value)}>
                        <option value="">Select…</option>
                        <option value="yes">Yes</option>
                        <option value="no">No</option>
                      </select>
                    ) : (
                      <Input
                        id={id}
                        inputMode={f.type === "integer" ? "numeric" : undefined}
                        type={f.type === "integer" ? "number" : "text"}
                        min={f.min}
                        max={f.max}
                        placeholder={f.type === "rto_code" ? "e.g. DL01" : f.type === "list" ? "Comma separated; empty = none" : undefined}
                        value={v[f.name] ?? ""}
                        onChange={(e) => set(q.dimension, f.name, e.target.value)}
                        className="bg-card"
                      />
                    )}
                  </div>
                );
              })}
            </div>
            {errors[q.dimension] && <p className="text-xs text-destructive" role="alert">{errors[q.dimension]}</p>}
          </fieldset>
        );
      })}
      {formError && (
        <p className="flex items-center gap-2 text-sm text-destructive" role="alert">
          <AlertCircle className="size-4" aria-hidden />
          {formError}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" size="sm" disabled={pending}>
          {pending && <Loader2 className="animate-spin" aria-hidden />}
          {pending ? "Re-rating…" : "Submit and re-rate"}
        </Button>
        <p className="text-xs text-muted-foreground">
          Your answers are stored as facts you provided (not as policy evidence) and the rating is recomputed from the
          grids. Facts the policy already states are never replaced.
        </p>
      </div>
    </form>
  );
}
