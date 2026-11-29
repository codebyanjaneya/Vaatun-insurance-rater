import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { Suspense } from "react";

import { createClient } from "@/lib/supabase/server";

import { Report } from "./report";

export const metadata: Metadata = { title: "Analysis report · Vaatun Rater" };

// Same authoritative session check as the protected app pages; the data itself comes from the API, which enforces
// ownership (another user's analysis is a 404). No public URL or stored report is created.
async function Gate() {
  const supabase = await createClient();
  const {
    data: { user },
  } = await supabase.auth.getUser();
  if (!user) redirect("/login");
  return <Report />;
}

export default function ReportPage() {
  return (
    <Suspense fallback={<p className="p-8 text-sm text-muted-foreground">Loading report…</p>}>
      <Gate />
    </Suspense>
  );
}
