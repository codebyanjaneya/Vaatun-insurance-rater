import Link from "next/link";
import { ArrowLeft, Construction } from "lucide-react";

/** Placeholder for routes the navigation already links to; the real screens arrive in the next phases. */
export function PlannedScreen({ title, text }: { title: string; text: string }) {
  return (
    <div className="px-5 py-8 md:px-10">
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      <div className="mt-8 flex flex-col items-center gap-3 rounded-md border bg-card px-6 py-16 text-center">
        <Construction className="size-8 text-muted-foreground/70" aria-hidden />
        <p className="text-sm font-medium">This screen is not available yet</p>
        <p className="max-w-md text-xs text-muted-foreground">{text}</p>
        <Link href="/history" className="mt-2 inline-flex items-center gap-1 text-sm text-primary hover:underline">
          <ArrowLeft className="size-3.5" aria-hidden /> Back to policy history
        </Link>
      </div>
    </div>
  );
}
