"use client";
import Link from "next/link";
import { api } from "@/lib/api";
import { APP_STATUSES } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { Card, Empty, ErrorBox, Loading, PageTitle } from "@/components/ui";

const STATUS_LABEL = { ready: "Ready to apply", applied: "Applied", interview: "Interview", rejected: "Rejected", offer: "Offer" } as const;

export default function Dashboard() {
  const { data, error, loading, reload } = useApi(api.stats);

  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data) return null;

  const total = Object.values(data.applications_by_status).reduce((a, b) => a + (b ?? 0), 0);

  return (
    <div className="space-y-6">
      <PageTitle title="Dashboard" subtitle="Your job search at a glance." />
      {!data.has_profile && (
        <Empty title="Start by uploading your resume">
          <Link className="text-brand-600 underline" href="/resume">Upload resume</Link>
        </Empty>
      )}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Profile" value={data.profile_name ?? "-"} hint={`${data.skills_count} skills`} href="/resume" />
        <Stat label="Jobs analysed" value={String(data.jobs_count)} href="/jobs" />
        <Stat label="Avg. match score" value={data.average_match_score !== null ? `${data.average_match_score}` : "-"} />
        <Stat label="Applications" value={String(total)} href="/applications" />
      </div>
      <Card title="Applications by status">
        {total === 0 ? (
          <p className="text-sm text-slate-500">No applications yet. Open a job and generate a cover letter.</p>
        ) : (
          <ul className="space-y-2">
            {APP_STATUSES.map((s) => {
              const n = data.applications_by_status[s] ?? 0;
              return (
                <li key={s} className="flex items-center gap-3 text-sm">
                  <span className="w-32 text-slate-600">{STATUS_LABEL[s]}</span>
                  <div className="h-3 flex-1 rounded-full bg-slate-100">
                    <div className="h-3 rounded-full bg-brand-500" style={{ width: `${(n / total) * 100}%` }} />
                  </div>
                  <span className="w-6 text-right font-medium">{n}</span>
                </li>
              );
            })}
          </ul>
        )}
      </Card>
    </div>
  );
}

function Stat({ label, value, hint, href }: { label: string; value: string; hint?: string; href?: string }) {
  const body = (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm transition hover:border-brand-500">
      <p className="text-xs uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 truncate text-2xl font-bold">{value}</p>
      {hint && <p className="text-xs text-slate-500">{hint}</p>}
    </div>
  );
  return href ? <Link href={href}>{body}</Link> : body;
}
