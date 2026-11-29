import type { Metadata } from "next";
import { Suspense } from "react";
import { ShieldCheck } from "lucide-react";

import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in · Vaatun Rater" };

export default function LoginPage() {
  return (
    <main className="flex min-h-svh items-center justify-center bg-background px-4 py-12">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center gap-3 text-center">
          <div className="flex size-11 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <ShieldCheck className="size-6" aria-hidden />
          </div>
          <div>
            <h1 className="text-xl font-semibold tracking-tight">Vaatun Rater</h1>
            <p className="text-sm text-muted-foreground">Motor policy commission analysis</p>
          </div>
        </div>
        <Suspense>
          <LoginForm />
        </Suspense>
        <p className="mt-6 text-center text-xs text-muted-foreground">
          Access is by invitation only. Contact your administrator if you need an account.
          <br />
          Independent recruitment challenge submission; not an official Vaatun product.{" "}
          <a href="/license" className="underline">Source code &amp; licence (AGPL-3.0)</a>
        </p>
      </div>
    </main>
  );
}
