"use client";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { Button, Card, ErrorBox, Loading, PageTitle, Pill, ScoreBadge } from "@/components/ui";

export default function JobDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: job, setData, error, loading, reload } = useApi(() => api.getJob(id), [id]);
  const [busy, setBusy] = useState<"match" | "run" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  async function act(kind: "match" | "run") {
    setBusy(kind);
    setActionError(null);
    try {
      if (kind === "match") setData(await api.rematch(id));
      else router.push(`/runs/${(await api.startRun(id)).thread_id}`);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  }

  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!job) return null;
  const m = job.match;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <PageTitle title={job.title} subtitle={[job.company, job.location, job.experience_needed].filter(Boolean).join(" · ")} />
        <div className="flex gap-2">
          <Button variant="secondary" loading={busy === "match"} onClick={() => void act("match")}>Re-match</Button>
          <Button loading={busy === "run"} disabled={!m} onClick={() => void act("run")}>Generate cover letter</Button>
        </div>
      </div>
      {actionError && <ErrorBox message={actionError} />}
      {job.sources.length > 0 && (
        <p className="text-xs text-slate-500">Sources: {job.sources.map((s) => (
          <a key={s} href={s} target="_blank" rel="noreferrer" className="mr-2 text-brand-600 underline">{s}</a>
        ))}</p>
      )}

      {!m ? (
        <Card><p className="text-sm text-slate-600">No match yet. Upload your resume, then click <b>Re-match</b>.</p></Card>
      ) : (
        <>
          <Card title="Match score">
            <div className="flex flex-wrap items-center gap-4">
              <span className="text-5xl font-bold">{m.score}</span>
              <div>
                <ScoreBadge score={m.score} />
                <p className="mt-1 font-mono text-xs text-slate-500">{m.formula}</p>
                <p className="text-xs text-slate-400">Computed by code from matched/required skills - not guessed by the AI.</p>
              </div>
            </div>
          </Card>
          <div className="grid gap-6 lg:grid-cols-3">
            <div className="lg:col-span-2">
              <Card title={`Matched skills (${m.matched.length})`}>
                <ul className="space-y-3">
                  {m.matched.map((s) => (
                    <li key={s.skill} className="rounded-lg bg-slate-50 p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-medium">{s.skill}</span>
                        <Pill tone={s.how === "exact" ? "green" : "blue"}>{s.how}</Pill>
                        {!s.required && <Pill>nice to have</Pill>}
                      </div>
                      <blockquote className="mt-1 border-l-2 border-slate-300 pl-3 text-sm text-slate-600">{s.evidence}</blockquote>
                    </li>
                  ))}
                  {m.matched.length === 0 && <li className="text-sm text-slate-500">No matching skills found.</li>}
                </ul>
              </Card>
            </div>
            <div className="space-y-6">
              <Card title="Missing skills">
                <div className="flex flex-wrap gap-1">
                  {m.missing_required.map((s) => <Pill key={s} tone="rose">{s}</Pill>)}
                  {m.missing_nice.map((s) => <Pill key={s} tone="amber">{s} (nice)</Pill>)}
                  {m.missing_required.length + m.missing_nice.length === 0 && <span className="text-sm text-slate-500">None</span>}
                </div>
              </Card>
              <Card title="Tips">
                <ol className="list-decimal space-y-2 pl-5 text-sm">{m.tips.map((t) => <li key={t}>{t}</li>)}</ol>
              </Card>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
