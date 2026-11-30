"use client";
import { Briefcase, ChevronRight, FileText, Link2, MapPin, Plus, Search, SearchX, Sparkles } from "lucide-react";
import Link from "next/link";
import { useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { JobOut } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { shortDate } from "@/components/status";
import {
  Badge, Button, Card, EmptyState, ErrorBox, Input, PageBody, PageHeader, ScoreRing, Skeleton, Tabs, Textarea, useToast,
} from "@/components/ui";

type ScoreFilter = "all" | "high" | "mid" | "low" | "none";
const FILTERS: { value: ScoreFilter; label: string }[] = [
  { value: "all", label: "All scores" }, { value: "high", label: "75 and up" }, { value: "mid", label: "50 to 74" },
  { value: "low", label: "Below 50" }, { value: "none", label: "Not scored" },
];
function inBand(score: number | null, f: ScoreFilter) {
  if (f === "all") return true;
  if (score === null) return f === "none";
  return f === "high" ? score >= 75 : f === "mid" ? score >= 50 && score < 75 : f === "low" ? score < 50 : false;
}

export default function JobsPage() {
  const { data, setData, error, loading, reload } = useApi(api.listJobs);
  const [mode, setMode] = useState<"text" | "url">("text");
  const [value, setValue] = useState("");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [band, setBand] = useState<ScoreFilter>("all");
  const formRef = useRef<HTMLDivElement>(null);
  const toast = useToast();

  async function add() {
    setAdding(true);
    setAddError(null);
    try {
      const job = await api.addJob(mode === "text" ? { text: value } : { url: value });
      setData([job, ...(data ?? [])]);
      setValue("");
      toast.success("Job analysed", job.match_score !== null ? `${job.title}: match score ${job.match_score}/100` : job.title);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setAddError(msg);
      toast.error("Could not add the job", msg);
    } finally {
      setAdding(false);
    }
  }

  function focusForm() {
    formRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    formRef.current?.querySelector<HTMLElement>("textarea, input")?.focus({ preventScroll: true });
  }

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (data ?? []).filter((j) => inBand(j.match_score, band) && (!q ||
      [j.title, j.company, j.location, ...j.required_skills, ...j.nice_to_have_skills].some((x) => x?.toLowerCase().includes(q))));
  }, [data, query, band]);

  const min = mode === "text" ? 50 : 8;

  return (
    <>
      <PageHeader title="Jobs" subtitle="Paste a job description or a company careers URL. We analyse it and score your fit."
        actions={<Button onClick={focusForm}><Plus aria-hidden />Add job</Button>} />
      <PageBody>
        <div ref={formRef} className="scroll-mt-28">
          <Card title="Add a job" description="LinkedIn, Naukri and Indeed pages are not read: paste their text instead.">
            <Tabs label="Job source" value={mode} onChange={setMode}
              items={[{ value: "text", label: "Paste text", icon: FileText }, { value: "url", label: "Job URL", icon: Link2 }]}>
              {mode === "text" ? (
                <Textarea aria-label="Job description" rows={7} placeholder="Paste the full job description..." value={value}
                  onChange={(e) => setValue(e.target.value)} />
              ) : (
                <Input aria-label="Job URL" type="url" inputMode="url" placeholder="https://company.com/careers/123" value={value}
                  onChange={(e) => setValue(e.target.value)} />
              )}
              <div className="mt-3 flex flex-wrap items-center gap-3">
                <Button onClick={() => void add()} loading={adding} disabled={value.trim().length < min}>
                  {!adding && <Sparkles aria-hidden />}{adding ? "Analysing and matching..." : "Analyse job"}
                </Button>
                {mode === "text" && (
                  <span className={`text-caption tabular-nums ${value.trim().length >= min ? "text-fg-subtle" : "text-fg-muted"}`}>
                    {value.length} characters (min 50)
                  </span>
                )}
              </div>
              {addError && <div className="mt-3"><ErrorBox title="Could not add the job" message={addError} /></div>}
            </Tabs>
          </Card>
        </div>

        <section aria-labelledby="your-jobs" className="space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <h2 id="your-jobs" className="text-section text-fg">
              Your jobs {data && <span className="font-normal text-fg-subtle">({shown.length}{shown.length !== data.length && ` of ${data.length}`})</span>}
            </h2>
            {data && data.length > 0 && (
              <div className="flex w-full flex-wrap gap-2 sm:w-auto">
                <div className="relative min-w-0 flex-1 sm:w-64 sm:flex-none">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-fg-subtle" aria-hidden />
                  <Input aria-label="Search jobs" placeholder="Search title, company, skill" value={query}
                    onChange={(e) => setQuery(e.target.value)} className="pl-9" />
                </div>
                <select aria-label="Filter by score" value={band} onChange={(e) => setBand(e.target.value as ScoreFilter)}
                  className="h-9 rounded-lg border border-border-input bg-surface px-2.5 text-body text-fg shadow-xs">
                  {FILTERS.map((f) => <option key={f.value} value={f.value}>{f.label}</option>)}
                </select>
              </div>
            )}
          </div>

          {loading ? <JobsSkeleton /> : error ? <ErrorBox message={error} onRetry={reload} />
            : !data || data.length === 0 ? (
              <EmptyState icon={Briefcase} title="No jobs yet" action={<Button onClick={focusForm}><Plus aria-hidden />Add your first job</Button>}>
                Add a job above to see how well your resume fits and which skills are missing.
              </EmptyState>
            ) : shown.length === 0 ? (
              <EmptyState icon={SearchX} title="No jobs match"
                action={<Button variant="secondary" onClick={() => { setQuery(""); setBand("all"); }}>Clear filters</Button>}>
                Try another word or score range.
              </EmptyState>
            ) : (
              <ul className="overflow-hidden rounded-xl border border-border bg-surface shadow-card">
                {shown.map((j) => <JobRow key={j.id} job={j} />)}
              </ul>
            )}
        </section>
      </PageBody>
    </>
  );
}

function JobRow({ job: j }: { job: JobOut }) {
  const skills = j.required_skills.slice(0, 4);
  const more = j.required_skills.length + j.nice_to_have_skills.length - skills.length;
  return (
    <li className="border-b border-border last:border-b-0">
      <Link href={`/jobs/${j.id}`} className="group flex items-center gap-4 px-4 py-4 transition-colors hover:bg-surface-2 sm:px-5">
        <ScoreRing score={j.match_score} size={48} />
        <div className="min-w-0 flex-1">
          <p className="truncate text-body font-semibold text-fg group-hover:text-accent">{j.title}</p>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-caption text-fg-subtle">
            {j.company && <span className="inline-flex items-center gap-1"><Briefcase className="h-3.5 w-3.5" aria-hidden />{j.company}</span>}
            {j.location && <span className="inline-flex items-center gap-1"><MapPin className="h-3.5 w-3.5" aria-hidden />{j.location}</span>}
            <span>Added {shortDate(j.created_at)}</span>
          </p>
          {skills.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {skills.map((s) => <Badge key={s}>{s}</Badge>)}
              {more > 0 && <Badge>+{more}</Badge>}
            </div>
          )}
        </div>
        <ChevronRight className="h-5 w-5 shrink-0 text-fg-subtle transition-transform group-hover:translate-x-0.5" aria-hidden />
      </Link>
    </li>
  );
}

function JobsSkeleton() {
  return (
    <div role="status" className="overflow-hidden rounded-xl border border-border bg-surface shadow-card">
      <span className="sr-only">Loading jobs...</span>
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="flex items-center gap-4 border-b border-border px-5 py-4 last:border-b-0">
          <Skeleton className="h-12 w-12 rounded-full" />
          <div className="flex-1 space-y-2"><Skeleton className="h-4 w-48" /><Skeleton className="h-3 w-64 max-w-full" /><Skeleton className="h-5 w-40" /></div>
        </div>
      ))}
    </div>
  );
}
