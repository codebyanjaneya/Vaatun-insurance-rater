"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState, useSyncExternalStore, type ReactNode } from "react";
import { ChevronsUpDown, FileCode, FileUp, History, LayoutDashboard, Loader2, LogOut, Menu, ShieldCheck, type LucideIcon } from "lucide-react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { startup } from "@/lib/api/startup";
import { createClient } from "@/lib/supabase/client";
import { cn } from "@/lib/utils";

type NavItem = { href: string; label: string; icon: LucideIcon };
const SECTIONS: { title: string; items: NavItem[] }[] = [
  { title: "Overview", items: [{ href: "/", label: "Dashboard", icon: LayoutDashboard }] },
  {
    title: "Policies",
    items: [
      { href: "/history", label: "Policy history", icon: History },
      { href: "/upload", label: "Upload policy", icon: FileUp },
    ],
  },
];

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname === href || pathname.startsWith(`${href}/`);
}

function Brand() {
  return (
    <div className="flex items-center gap-2.5 px-5">
      <div className="flex size-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
        <ShieldCheck className="size-4.5" aria-hidden />
      </div>
      <div className="leading-tight">
        <p className="text-sm font-semibold tracking-tight">Vaatun Rater</p>
        <p className="text-xs text-muted-foreground">Commission portal</p>
      </div>
    </div>
  );
}

function Nav({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  return (
    <nav aria-label="Main" className="grid gap-6">
      {SECTIONS.map((section) => (
        <div key={section.title}>
          <p className="mb-1.5 px-5 text-[11px] font-medium tracking-wider text-muted-foreground uppercase">
            {section.title}
          </p>
          <ul>
            {section.items.map(({ href, label, icon: Icon }) => {
              const active = isActive(pathname, href);
              return (
                <li key={href}>
                  <Link
                    href={href}
                    onClick={onNavigate}
                    aria-current={active ? "page" : undefined}
                    className={cn(
                      "relative flex items-center gap-3 px-5 py-2 text-sm transition-colors",
                      active
                        ? "font-medium text-primary before:absolute before:inset-y-1 before:left-0 before:w-[3px] before:rounded-r before:bg-primary"
                        : "text-sidebar-foreground hover:text-primary",
                    )}
                  >
                    <Icon className="size-4" aria-hidden />
                    {label}
                  </Link>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

function AccountMenu({ email, compact = false }: { email: string | null; compact?: boolean }) {
  const router = useRouter();
  const [signingOut, setSigningOut] = useState(false);
  async function signOut() {
    setSigningOut(true);
    await createClient().auth.signOut();
    router.replace("/login");
    router.refresh();
  }
  const initial = (email ?? "?").charAt(0).toUpperCase();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label="Account menu"
        className={cn(
          "flex items-center gap-2.5 rounded-md text-left text-sm hover:bg-muted",
          compact ? "p-1" : "w-full px-3 py-2",
        )}
      >
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary text-xs font-semibold text-primary-foreground">
          {initial}
        </span>
        {!compact && (
          <>
            <span className="min-w-0 flex-1 truncate text-sidebar-foreground">{email}</span>
            <ChevronsUpDown className="size-4 text-muted-foreground" aria-hidden />
          </>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align={compact ? "end" : "start"} className="w-56">
        <DropdownMenuGroup>
          <DropdownMenuLabel className="truncate font-normal text-muted-foreground">{email}</DropdownMenuLabel>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onClick={() => router.push("/license")}>
          <FileCode aria-hidden />
          Source code &amp; licence
        </DropdownMenuItem>
        <DropdownMenuItem onClick={signOut} disabled={signingOut}>
          <LogOut aria-hidden />
          {signingOut ? "Signing out…" : "Sign out"}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Shown only while a request is waiting for a sleeping backend to start; it disappears on the first answer. */
function ServiceWaking() {
  const s = useSyncExternalStore(startup.subscribe, startup.get, () => "idle" as const);
  if (s !== "waking") return null;
  return (
    <div role="status" aria-live="polite" className="flex items-center gap-2 border-b border-sky-200 bg-sky-50 px-4 py-2 text-xs text-sky-900">
      <Loader2 className="size-3.5 shrink-0 animate-spin" aria-hidden />
      Starting the rating service. After a period of inactivity this can take up to a minute; your data is safe.
    </div>
  );
}

export function AppShell({ email, children }: { email: string | null; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex min-h-svh bg-background">
      <aside className="sticky top-0 hidden h-svh w-60 shrink-0 flex-col border-r border-sidebar-border bg-sidebar py-6 md:flex">
        <Brand />
        <div className="mt-8 flex-1 overflow-y-auto">
          <Nav />
        </div>
        <div className="border-t border-sidebar-border px-2 pt-3">
          <AccountMenu email={email} />
          <Link href="/license" className="mt-2 block px-3 text-[11px] text-muted-foreground hover:text-primary hover:underline">
            Source code &amp; licence (AGPL-3.0)
          </Link>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-10 flex h-14 items-center gap-3 border-b bg-card px-4 md:hidden">
          <Sheet open={open} onOpenChange={setOpen}>
            <SheetTrigger
              className="inline-flex size-9 items-center justify-center rounded-md hover:bg-muted"
              aria-label="Open navigation"
            >
              <Menu className="size-5" aria-hidden />
            </SheetTrigger>
            <SheetContent side="left" className="w-64 gap-8 bg-sidebar py-6">
              <SheetTitle className="sr-only">Navigation</SheetTitle>
              <Brand />
              <Nav onNavigate={() => setOpen(false)} />
            </SheetContent>
          </Sheet>
          <p className="text-sm font-semibold">Vaatun Rater</p>
          <div className="ml-auto">
            <AccountMenu email={email} compact />
          </div>
        </header>
        <main className="min-w-0 flex-1">
          <ServiceWaking />
          {children}
        </main>
      </div>
    </div>
  );
}
