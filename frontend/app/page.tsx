"use client";
import { ArrowRight, Briefcase, Check, FileText, Gauge, Plus, Send, Sparkles, Upload, User, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { api } from "@/lib/api";
import { APP_STATUSES, type ApplicationOut, type JobOut, type Stats } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { STATUS, timeAgo } from "@/components/status";
import { Card, cx, ErrorBox, PageBody, PageHeader, ScoreBadge, Skeleton, SkeletonText } from "@/components/ui";

// Recent activity uses the existing list endpoints; if one fails the dashboard still works.
const safe = <T,>(p: Promise<T[]>) => p.catch(() => [] as T[]);

export default function Dashboard() {
  const { data, error, loading, reload } = useApi(api.stats);
  const activity = useApi(() => Promise.all([safe(api.listJobs()), safe(api.listApplications())]));

  const total = data ? Object.values(data.applications_by_status).reduce((a, b) => a + (b ?? 0), 0) : 0;
  const action = data && !data.has_profile
    ? <Link href="/resume" className={buttonLink}><Upload className="h-4 w-4" aria-hidden />Upload resume</Link>
    : <Link href="/jobs" className={buttonLink}><Plus className="h-4 w-4" aria-hidden />Add a job</Link>;

  return (
    <>
      <PageHeader title="Dashboard" subtitle="Your job search at a glance." actions={action} />
      <PageBody>
        {loading ? <DashboardSkeleton /> : error ? <ErrorBox message={error} onRetry={reload} /> : data && (
          <>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard icon={User} label="Profile" value={data.profile_name ?? "No resume yet"}
                hint={data.has_profile ? `${data.skills_count} skills` : "Upload a PDF to start"} href="/resume" />
              <StatCard icon={Briefcase} label="Jobs analysed" value={String(data.jobs_count)} hint="with a match score" href="/jobs" />
              <StatCard icon={Gauge} label="Avg. match score" value={data.average_match_score !== null ? String(data.average_match_score) : "–"}
                hint="computed by code, out of 100" />
              <StatCard icon={Send} label="Applications" value={String(total)} hint={`${data.applications_by_status.offer ?? 0} offer`} href="/applications" />
            </div>

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
              <div className="min-w-0 space-y-6 lg:col-span-3">
                <Card title="Applications by status" description="How many applications are in each stage">
                  <StatusChart stats={data} total={total} />
                </Card>
                <RecentActivity loading={activity.loading} jobs={activity.data?.[0] ?? []} apps={activity.data?.[1] ?? []} />
              </div>
              <div className="lg:col-span-2">
                <NextStep stats={data} total={total} />
              </div>
            </div>
          </>
        )}
      </PageBody>
    </>
  );
}

const buttonLink = "inline-flex h-9 items-center gap-2 rounded-lg bg-accent px-3.5 text-body font-medium text-accent-fg shadow-xs hover:bg-accent-hover";

function StatCard({ icon: Icon, label, value, hint, href }: { icon: LucideIcon; label: string; value: string; hint?: string; href?: string }) {
  const body = (
    <div className={cx("h-full rounded-xl border border-border bg-surface p-5 shadow-card transition-colors", href && "hover:border-accent/50")}>
      <div className="flex items-center justify-between">
        <p className="text-caption font-medium text-fg-muted">{label}</p>
        <span className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-accent-soft text-accent-soft-fg">
          <Icon className="h-4 w-4" aria-hidden />
        </span>
      </div>
      <p className="mt-2 truncate text-2xl font-semibold tracking-tight text-fg tabular-nums">{value}</p>
      {hint && <p className="mt-0.5 text-caption text-fg-subtle">{hint}</p>}
    </div>
  );
  return href ? <Link href={href} className="block rounded-xl">{body}</Link> : body;
}

/** Horizontal bar chart: one series, so one hue; values at the bar tips in text colour; hover/focus tooltip.
 *  Each row is real text ("Applied 1"), so screen readers get the same data as a table. */
function StatusChart({ stats, total }: { stats: Stats; total: number }) {
  const [hover, setHover] = useState<string | null>(null);
  if (total === 0) {
    return <p className="text-body text-fg-muted">No applications yet. Open a job and generate a cover letter to start.</p>;
  }
  const rows = APP_STATUSES.map((s) => ({ s, n: stats.applications_by_status[s] ?? 0 }));
  const max = Math.max(...rows.map((r) => r.n), 1);
  return (
    <>
      <ul className="space-y-1" aria-label="Applications by status">
        {rows.map(({ s, n }) => {
          const pct = Math.round((n / total) * 100);
          return (
            <li key={s} tabIndex={0}
              onMouseEnter={() => setHover(s)} onMouseLeave={() => setHover(null)} onFocus={() => setHover(s)} onBlur={() => setHover(null)}
              className="relative grid grid-cols-[7rem_minmax(0,1fr)] items-center gap-3 rounded-lg px-2 py-1.5 outline-none hover:bg-surface-2 focus-visible:bg-surface-2 sm:grid-cols-[9rem_minmax(0,1fr)]">
              <span className="flex items-center gap-2 text-body text-fg-muted">
                <span className={`h-2 w-2 shrink-0 rounded-full ${STATUS[s].dot}`} aria-hidden />{STATUS[s].label}
              </span>
              <span className="flex min-w-0 items-center gap-2 border-l border-border py-0.5">
                {n > 0 && <span aria-hidden className="h-3.5 rounded-r-[4px] bg-accent" style={{ width: `${Math.max(2, (n / max) * 85)}%` }} />}
                <span className="text-body font-medium tabular-nums text-fg">{n}</span>
              </span>
              {hover === s && (
                <span role="tooltip" className="pointer-events-none absolute right-2 top-1/2 z-10 -translate-y-1/2 rounded-md bg-fg px-2 py-1 text-caption font-medium text-bg shadow-pop">
                  {n} {n === 1 ? "application" : "applications"} · {pct}%
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

type Activity = { key: string; at: string; icon: LucideIcon; text: ReactNode; href: string; score?: number | null };

function RecentActivity({ loading, jobs, apps }: { loading: boolean; jobs: JobOut[]; apps: ApplicationOut[] }) {
  const items: Activity[] = [
    ...jobs.map((j) => ({ key: `j${j.id}`, at: j.created_at, icon: Briefcase, href: `/jobs/${j.id}`, score: j.match_score,
      text: <>Analysed <b className="font-medium text-fg">{j.title}</b>{j.company && <> at {j.company}</>}</> })),
    ...apps.map((a) => ({ key: `a${a.id}`, at: a.updated_at, icon: FileText, href: "/applications", score: a.score,
      text: <><b className="font-medium text-fg">{a.title ?? "Application"}</b>{a.company && <> at {a.company}</>}: {STATUS[a.status].label.toLowerCase()}</> })),
  ].sort((a, b) => b.at.localeCompare(a.at)).slice(0, 6);

  return (
    <Card title="Recent activity" padded={false}>
      {loading ? <div className="px-5 pb-5"><SkeletonText lines={4} /></div>
        : items.length === 0 ? <p className="px-5 pb-5 text-body text-fg-muted">Nothing yet. Your jobs and applications will show up here.</p>
        : (
          <ul className="divide-y divide-border border-t border-border">
            {items.map((it) => (
              <li key={it.key}>
                <Link href={it.href} className="flex items-center gap-3 px-5 py-3 hover:bg-surface-2">
                  <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-surface-2 text-fg-muted">
                    <it.icon className="h-4 w-4" aria-hidden />
                  </span>
                  <span className="min-w-0 flex-1 truncate text-body text-fg-muted">{it.text}</span>
                  {it.score !== undefined && <span className="hidden sm:inline"><ScoreBadge score={it.score} /></span>}
                  <span className="shrink-0 text-caption text-fg-subtle">{timeAgo(it.at)}</span>
                </Link>
              </li>
            ))}
          </ul>
        )}
    </Card>
  );
}

function NextStep({ stats, total }: { stats: Stats; total: number }) {
  const steps = [
    { done: stats.has_profile, title: "Upload your resume", text: "We read only what your PDF says.", href: "/resume", cta: "Upload resume", icon: Upload },
    { done: stats.jobs_count > 0, title: "Add a job", text: "Paste a description or a careers URL.", href: "/jobs", cta: "Add a job", icon: Plus },
    { done: total > 0, title: "Generate a cover letter", text: "Open a job and let the agents draft it.", href: "/jobs", cta: "Open your jobs", icon: Sparkles },
  ];
  const current = steps.findIndex((s) => !s.done);
  const all = current === -1;
  return (
    <Card title={all ? "You're all set" : "Next step"} description={all ? "Keep your board up to date as you apply." : `Step ${current + 1} of 3`}>
      <ol className="space-y-4">
        {steps.map((s, i) => (
          <li key={s.title} className="flex gap-3">
            <span className={cx("mt-0.5 inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-caption font-semibold",
              s.done ? "bg-success-soft text-success-soft-fg" : i === current ? "bg-accent text-accent-fg" : "bg-surface-3 text-fg-subtle")}>
              {s.done ? <Check className="h-3.5 w-3.5" aria-label="done" /> : i + 1}
            </span>
            <div className="min-w-0">
              <p className={cx("text-body font-medium", s.done ? "text-fg-subtle line-through" : "text-fg")}>{s.title}</p>
              <p className="text-caption text-fg-subtle">{s.text}</p>
              {i === current && (
                <Link href={s.href} className="mt-2 inline-flex items-center gap-1 text-body font-medium text-accent hover:underline">
                  {s.cta}<ArrowRight className="h-4 w-4" aria-hidden />
                </Link>
              )}
            </div>
          </li>
        ))}
      </ol>
      {all && (
        <Link href="/applications"
          className="mt-5 flex h-9 w-full items-center justify-center gap-2 rounded-lg border border-border bg-surface text-body font-medium text-fg shadow-xs hover:bg-surface-2">
          Open the board<ArrowRight className="h-4 w-4" aria-hidden />
        </Link>
      )}
    </Card>
  );
}

function DashboardSkeleton() {
  return (
    <div role="status" className="space-y-6">
      <span className="sr-only">Loading dashboard...</span>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="rounded-xl border border-border bg-surface p-5 shadow-card">
            <Skeleton className="h-3 w-24" /><Skeleton className="mt-4 h-7 w-20" /><Skeleton className="mt-2 h-3 w-16" />
          </div>
        ))}
      </div>
      <div className="grid gap-6 lg:grid-cols-5">
        <div className="rounded-xl border border-border bg-surface p-5 shadow-card lg:col-span-3"><Skeleton className="mb-5 h-4 w-48" /><SkeletonText lines={5} /></div>
        <div className="rounded-xl border border-border bg-surface p-5 shadow-card lg:col-span-2"><Skeleton className="mb-5 h-4 w-28" /><SkeletonText lines={4} /></div>
      </div>
    </div>
  );
}
