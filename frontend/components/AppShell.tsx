"use client";
// App shell: left sidebar on desktop, top bar + slide-in nav on phones, footer note.
// It is also the login gate: /login and /signup get a bare page; every other page is shown
// only to a logged-in user (others are sent to /login?next=<where they wanted to go>).
import {
  Briefcase, FileText, Inbox, LayoutDashboard, LogOut, Menu, Settings, ShieldCheck, SquareKanban, UserRound, X,
  type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { ThemeToggle } from "@/components/theme";
import { Button, cx, ErrorBox, Loading } from "@/components/ui";
import { api, SUGGESTIONS_CHANGED } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const PUBLIC_PATHS = ["/login", "/signup"];

const NAV: { href: string; label: string; Icon: LucideIcon; also?: string[] }[] = [
  { href: "/", label: "Dashboard", Icon: LayoutDashboard },
  { href: "/resume", label: "Resume", Icon: FileText },
  { href: "/jobs", label: "Jobs", Icon: Briefcase, also: ["/runs"] },   // agent runs belong to a job
  { href: "/applications", label: "Applications", Icon: SquareKanban },
  { href: "/suggestions", label: "Suggestions", Icon: Inbox },
  { href: "/settings", label: "Settings", Icon: Settings },
];

function isActive(path: string, item: (typeof NAV)[number]) {
  if (item.href === "/") return path === "/";
  return [item.href, ...(item.also ?? [])].some((p) => path === p || path.startsWith(p + "/"));
}

export function Logo({ className = "" }: { className?: string }) {
  return (
    <Link href="/" className={cx("flex items-center gap-2.5 rounded-lg", className)} aria-label="HireMate home">
      <svg viewBox="0 0 32 32" className="h-8 w-8 shrink-0" aria-hidden>
        <rect width="32" height="32" rx="8" fill="var(--accent)" />
        <path d="M10.5 9.5v13M20.5 9.5v13M10.5 16h10" fill="none" stroke="var(--accent-fg)" strokeWidth="2.6" strokeLinecap="round" />
        <circle cx="25" cy="8" r="2.4" fill="var(--accent-soft)" />
      </svg>
      <span className="text-[1.0625rem] font-semibold tracking-tight text-fg">HireMate</span>
    </Link>
  );
}

/** Pending Gmail suggestions, for the nav badge. Refreshes on navigation and on SUGGESTIONS_CHANGED. */
function usePendingSuggestions(path: string): number {
  const [count, setCount] = useState(0);
  useEffect(() => {
    let alive = true;
    const load = () => api.suggestionCount().then((r) => alive && setCount(r.pending)).catch(() => {});
    void load();
    window.addEventListener(SUGGESTIONS_CHANGED, load);
    return () => { alive = false; window.removeEventListener(SUGGESTIONS_CHANGED, load); };
  }, [path]);
  return count;
}

function NavList({ path }: { path: string }) {
  const pending = usePendingSuggestions(path);
  return (
    <nav aria-label="Main">
      <ul className="space-y-0.5">
        {NAV.map((item) => {
          const on = isActive(path, item);
          return (
            <li key={item.href}>
              <Link href={item.href} aria-current={on ? "page" : undefined}
                className={cx("group flex items-center gap-3 rounded-lg px-3 py-2 text-body font-medium transition-colors",
                  on ? "bg-accent-soft text-accent-soft-fg" : "text-fg-muted hover:bg-surface-3 hover:text-fg")}>
                <item.Icon className={cx("h-4 w-4 shrink-0", on ? "" : "text-fg-subtle group-hover:text-fg-muted")} aria-hidden />
                {item.label}
                {item.href === "/suggestions" && pending > 0 && (
                  <span className="ml-auto rounded-full bg-accent px-1.5 text-caption font-semibold text-accent-fg tabular-nums"
                    aria-label={`${pending} pending`}>{pending}</span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}

function UserMenu() {
  const { user, logout } = useAuth();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  if (!user) return null;

  async function onLogout() {
    setBusy(true);
    try {
      await logout();
    } finally {
      setBusy(false);
      router.replace("/login");
    }
  }

  return (
    <div className="flex items-center gap-2 border-t border-border px-4 py-3">
      <UserRound className="h-4 w-4 shrink-0 text-fg-subtle" aria-hidden />
      <span className="min-w-0 flex-1 truncate text-caption text-fg-muted" title={user.email}>{user.email}</span>
      <Button variant="ghost" size="sm" onClick={onLogout} loading={busy}>
        {!busy && <LogOut aria-hidden />}Log out
      </Button>
    </div>
  );
}

function SidebarFooter() {
  return (
    <div>
      <UserMenu />
      <div className="flex items-center justify-between gap-3 border-t border-border px-4 py-3">
        <span className="text-caption text-fg-subtle">Theme</span>
        <ThemeToggle />
      </div>
    </div>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const { user, loading, error, refresh } = useAuth();
  const isPublic = PUBLIC_PATHS.some((p) => path === p || path.startsWith(p + "/"));
  const [open, setOpen] = useState(false);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (isPublic || loading || user || error) return;
    const here = window.location.pathname + window.location.search;
    router.replace(here === "/" ? "/login" : `/login?next=${encodeURIComponent(here)}`);
  }, [isPublic, loading, user, error, router]);

  useEffect(() => {
    const d = dialog.current;
    if (!d) return;
    if (open && !d.open) d.showModal();
    if (!open && d.open) d.close();
  }, [open]);
  useEffect(() => setOpen(false), [path]);   // close the phone menu after navigating

  if (isPublic) {
    return (
      <main id="main" className="flex min-h-dvh items-center justify-center px-4 py-10">{children}</main>
    );
  }
  if (!user) {   // checking the session, redirecting to /login, or the backend is down
    return (
      <main id="main" className="flex min-h-dvh items-center justify-center px-4">
        {error ? <div className="w-full max-w-md"><ErrorBox message={error} onRetry={() => void refresh()} /></div>
          : <div className="w-full max-w-md"><Loading text={loading ? "Checking your session..." : "Redirecting to login..."} /></div>}
      </main>
    );
  }

  return (
    <div className="flex min-h-dvh flex-col lg:pl-64">
      <a href="#main" className="sr-only z-50 rounded-lg bg-surface px-3 py-2 text-body font-medium text-fg shadow-pop focus:not-sr-only focus:fixed focus:left-3 focus:top-3">
        Skip to content
      </a>

      {/* desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-border bg-surface lg:flex">
        <div className="px-5 py-5"><Logo /></div>
        <div className="flex-1 overflow-y-auto px-3"><NavList path={path} /></div>
        <SidebarFooter />
      </aside>

      {/* phone / tablet top bar */}
      <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b border-border bg-surface/90 px-3 backdrop-blur lg:hidden">
        <button type="button" aria-label="Open menu" aria-expanded={open} onClick={() => setOpen(true)}
          className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-fg-muted hover:bg-surface-3 hover:text-fg">
          <Menu className="h-5 w-5" aria-hidden />
        </button>
        <Logo />
      </header>

      <dialog ref={dialog} aria-label="Main menu"
        onCancel={(e) => { e.preventDefault(); setOpen(false); }}
        onClose={() => setOpen(false)}
        onClick={(e) => { if (e.target === dialog.current) setOpen(false); }}
        className="hm-dialog hm-drawer-left m-0 h-dvh max-h-dvh w-72 max-w-[85vw] border-r border-border bg-surface p-0 text-fg shadow-pop lg:hidden">
        <div className="flex h-full flex-col">
          <div className="flex items-center justify-between px-4 py-4">
            <Logo />
            <button type="button" aria-label="Close menu" onClick={() => setOpen(false)}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-fg-muted hover:bg-surface-3 hover:text-fg">
              <X className="h-5 w-5" aria-hidden />
            </button>
          </div>
          <div className="flex-1 overflow-y-auto px-3"><NavList path={path} /></div>
          <SidebarFooter />
        </div>
      </dialog>

      <main id="main" tabIndex={-1} className="flex-1 px-4 pb-10 outline-none sm:px-6 lg:px-8">{children}</main>

      <footer className="px-4 pb-8 sm:px-6 lg:px-8">
        <p className="mx-auto flex max-w-6xl items-center gap-2 border-t border-border pt-4 text-caption text-fg-subtle">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0" aria-hidden />
          HireMate only prepares material. It never applies for you.
        </p>
      </footer>
    </div>
  );
}
