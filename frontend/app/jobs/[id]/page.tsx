"use client";
import { CheckCircle2, ExternalLink, Lightbulb, Quote, RefreshCw, Sparkles, XCircle } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { api } from "@/lib/api";
import type { MatchResult } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import {
  Badge, Button, Card, EmptyState, ErrorBox, PageBody, PageHeader, ScoreRing, scoreTone, Skeleton, SkeletonText, useToast,
} from "@/components/ui";

const FIT = { success: "Strong fit", warning: "Partial fit", danger: "Weak fit" } as const;

export default function JobDetail() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { data: job, setData, error, loading, reload } = useApi(() => api.getJob(id), [id]);
  const [busy, setBusy] = useState<"match" | "run" | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const toast = useToast();

  async function act(kind: "match" | "run") {
    setBusy(kind);
    setActionError(null);
    try {
      if (kind === "match") {
        const updated = await api.rematch(id);
        setData(updated);
        toast.success("Match updated", updated.match ? `Score ${updated.match.score}/100` : undefined);
      } else router.push(`/runs/${(await api.startRun(id)).thread_id}`);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setActionError(msg);
      toast.error(kind === "match" ? "Re-match failed" : "Could not start the agents", msg);
    } finally {
      setBusy(null);
    }
  }

  const back = { href: "/jobs", label: "Jobs" };
  if (loading) return <><PageHeader title={<Skeleton className="h-8 w-64" />} back={back} /><PageBody><DetailSkeleton /></PageBody></>;
  if (error) return <><PageHeader title="Job" back={back} /><PageBody><ErrorBox message={error} onRetry={reload} /></PageBody></>;
  if (!job) return null;
  const m = job.match;

  return (
    <>
      <PageHeader back={back} title={job.title}
        subtitle={[job.company, job.location, job.experience_needed].filter(Boolean).join(" · ")}
        actions={<>
          <Button variant="secondary" loading={busy === "match"} onClick={() => void act("match")}>
            {busy !== "match" && <RefreshCw aria-hidden />}Re-match
          </Button>
          <Button loading={busy === "run"} disabled={!m} onClick={() => void act("run")}>
            {busy !== "run" && <Sparkles aria-hidden />}Generate cover letter
          </Button>
        </>} />
      <PageBody>
        {actionError && <ErrorBox message={actionError} />}

        {!m ? (
          <EmptyState icon={RefreshCw} title="No match yet"
            action={<Button loading={busy === "match"} onClick={() => void act("match")}>Re-match</Button>}>
            Upload your resume, then run the match to see your score and the evidence for each skill.
          </EmptyState>
        ) : (
          <>
            <ScoreCard m={m} required={job.required_skills.length} nice={job.nice_to_have_skills.length} />

            <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
              <div className="min-w-0 lg:col-span-3">
                <Card title={<span className="inline-flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-success" aria-hidden />Matched ({m.matched.length})</span>}
                  description="Each skill with the resume text that proves it">
                  {m.matched.length === 0 ? <p className="text-body text-fg-muted">No matching skills found.</p> : (
                    <ul className="space-y-3">
                      {m.matched.map((s) => (
                        <li key={s.skill} className="rounded-lg border border-border p-3.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-body font-semibold text-fg">{s.skill}</span>
                            <Badge tone={s.how === "exact" ? "success" : "accent"}>{s.how}</Badge>
                            {!s.required && <Badge>nice to have</Badge>}
                          </div>
                          <blockquote className="mt-2 flex gap-2 rounded-md border-l-2 border-accent bg-surface-2 px-3 py-2 text-body text-fg-muted">
                            <Quote className="mt-0.5 h-3.5 w-3.5 shrink-0 text-fg-subtle" aria-hidden />
                            <span className="min-w-0 break-words">{s.evidence}</span>
                          </blockquote>
                        </li>
                      ))}
                    </ul>
                  )}
                </Card>
              </div>

              <div className="min-w-0 space-y-6 lg:col-span-2">
                <Card title={<span className="inline-flex items-center gap-2"><XCircle className="h-4 w-4 text-danger" aria-hidden />Missing</span>}
                  description="Skills the job asks for that your resume does not show">
                  {m.missing_required.length + m.missing_nice.length === 0 ? <p className="text-body text-fg-muted">Nothing missing.</p> : (
                    <div className="space-y-4">
                      <MissingGroup label="Required" items={m.missing_required} tone="danger" />
                      <MissingGroup label="Nice to have" items={m.missing_nice} tone="warning" />
                    </div>
                  )}
                </Card>

                <section aria-labelledby="tips" className="space-y-3">
                  <h2 id="tips" className="flex items-center gap-2 text-section text-fg"><Lightbulb className="h-4 w-4 text-warning" aria-hidden />Tips</h2>
                  <ol className="space-y-3">
                    {m.tips.map((t, i) => (
                      <li key={t} className="flex gap-3 rounded-xl border border-border bg-surface p-4 shadow-card">
                        <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-caption font-semibold text-accent-soft-fg">{i + 1}</span>
                        <p className="text-body text-fg">{t}</p>
                      </li>
                    ))}
                  </ol>
                </section>

                {job.sources.length > 0 && (
                  <Card title="Sources">
                    <ul className="space-y-1">
                      {job.sources.map((s) => (
                        <li key={s}><a href={s} target="_blank" rel="noreferrer" className="inline-flex max-w-full items-center gap-1 text-body text-accent hover:underline">
                          <span className="truncate">{s}</span><ExternalLink className="h-3.5 w-3.5 shrink-0" aria-hidden /></a></li>
                      ))}
                    </ul>
                  </Card>
                )}
              </div>
            </div>
          </>
        )}
      </PageBody>
    </>
  );
}

function ScoreCard({ m, required, nice }: { m: MatchResult; required: number; nice: number }) {
  const tone = scoreTone(m.score);
  const reqMatched = m.matched.filter((s) => s.required).length;
  return (
    <section className="flex flex-col gap-5 rounded-xl border border-border bg-surface p-5 shadow-card sm:flex-row sm:items-center">
      <ScoreRing score={m.score} size={96} stroke={8} />
      <div className="min-w-0 flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-section text-fg">Match score</h2>
          <Badge tone={tone}>{FIT[tone]}</Badge>
        </div>
        <p className="text-body text-fg-muted">
          {reqMatched} of {required} required skills and {m.matched.length - reqMatched} of {nice} nice-to-have skills found in your resume.
        </p>
        <p className="w-fit max-w-full overflow-x-auto rounded-md bg-surface-2 px-2.5 py-1.5 font-mono text-caption text-fg">{m.formula}</p>
        <p className="text-caption text-fg-subtle">Computed by code: required skills count twice as much as nice-to-have ones. Not guessed by the AI.</p>
      </div>
    </section>
  );
}

function MissingGroup({ label, items, tone }: { label: string; items: string[]; tone: "danger" | "warning" }) {
  if (items.length === 0) return null;
  return (
    <div>
      <p className="mb-2 text-overline text-fg-subtle">{label} ({items.length})</p>
      <div className="flex flex-wrap gap-1.5">{items.map((s) => <Badge key={s} tone={tone}>{s}</Badge>)}</div>
    </div>
  );
}

function DetailSkeleton() {
  return (
    <div role="status" className="space-y-6">
      <span className="sr-only">Loading job...</span>
      <div className="flex items-center gap-5 rounded-xl border border-border bg-surface p-5 shadow-card">
        <Skeleton className="h-24 w-24 rounded-full" /><div className="flex-1"><SkeletonText lines={3} /></div>
      </div>
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-5">
        <div className="rounded-xl border border-border bg-surface p-5 shadow-card lg:col-span-3"><SkeletonText lines={6} /></div>
        <div className="rounded-xl border border-border bg-surface p-5 shadow-card lg:col-span-2"><SkeletonText lines={4} /></div>
      </div>
    </div>
  );
}
