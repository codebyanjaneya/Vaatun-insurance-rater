import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";

import { Processing } from "./processing";

export const metadata: Metadata = { title: "Policy · Vaatun Rater" };

export default function PolicyPage() {
  return (
    <div className="px-5 py-6 md:px-8">
      <Suspense fallback={<Skeleton className="h-80 max-w-4xl" />}>
        <Processing />
      </Suspense>
    </div>
  );
}
