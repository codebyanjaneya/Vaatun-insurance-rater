import type { Metadata } from "next";
import Link from "next/link";

import { env } from "@/lib/env";

export const metadata: Metadata = { title: "Licence and source code · Vaatun Rater" };

// Public page (no sign-in): every user of this service can find out how to obtain its source code.
export default function LicensePage() {
  const source = env.sourceCodeUrl;
  return (
    <main className="mx-auto max-w-2xl px-5 py-10 text-sm leading-relaxed">
      <h1 className="text-xl font-semibold tracking-tight">Licence and source code</h1>
      <p className="mt-3">
        This application is free software: you can redistribute it and/or modify it under the terms of the{" "}
        <a className="text-primary underline" href="https://www.gnu.org/licenses/agpl-3.0.html">GNU Affero General Public
        License, version 3</a> (AGPL-3.0-only). It is distributed in the hope that it will be useful, but without any
        warranty; see the licence for details.
      </p>
      <h2 className="mt-6 font-medium">Corresponding source</h2>
      {source ? (
        <p className="mt-1">
          The complete source code of the version running here is available at no charge at{" "}
          <a className="break-all text-primary underline" href={source}>{source}</a>. Users of this deployment are
          given read access to that repository on request to the operator.
        </p>
      ) : (
        <p className="mt-1">The source code location has not been configured for this deployment; ask the operator.</p>
      )}
      <h2 className="mt-6 font-medium">What the licence does not cover</h2>
      <ul className="mt-1 list-disc space-y-1 pl-5">
        <li>Third-party libraries, which keep their own licences (listed in THIRD_PARTY_NOTICES.md in the source).</li>
        <li>
          The challenge material supplied for the evaluation (insurer commission grids, synthetic sample policies and
          related files). It is not part of the source, is provided to the deployment separately, and is not owned or
          licensed by this project; excerpts cited in documentation and tests remain the property of their owners.
        </li>
      </ul>
      <p className="mt-6 text-muted-foreground">
        Independent recruitment challenge submission; not an official Vaatun product.
      </p>
      <p className="mt-6">
        <Link href="/" className="text-primary underline">Back to the application</Link>
      </p>
    </main>
  );
}
