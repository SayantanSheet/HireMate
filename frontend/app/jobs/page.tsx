"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";
import { Button, Card, Empty, ErrorBox, inputClass, Loading, PageTitle, ScoreBadge } from "@/components/ui";

export default function JobsPage() {
  const { data, setData, error, loading, reload } = useApi(api.listJobs);
  const [mode, setMode] = useState<"text" | "url">("text");
  const [value, setValue] = useState("");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);

  async function add() {
    setAdding(true);
    setAddError(null);
    try {
      const job = await api.addJob(mode === "text" ? { text: value } : { url: value });
      setData([job, ...(data ?? [])]);
      setValue("");
    } catch (e) {
      setAddError(e instanceof Error ? e.message : String(e));
    } finally {
      setAdding(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageTitle title="Jobs" subtitle="Paste a job description or a company careers URL. (LinkedIn, Naukri and Indeed pages are not read - paste their text instead.)" />
      <Card title="Add a job">
        <div className="mb-3 flex gap-2">
          {(["text", "url"] as const).map((m) => (
            <Button key={m} variant={mode === m ? "primary" : "secondary"} onClick={() => setMode(m)}>
              {m === "text" ? "Paste text" : "Job URL"}
            </Button>
          ))}
        </div>
        {mode === "text" ? (
          <textarea className={inputClass} rows={8} placeholder="Paste the full job description..." value={value}
            onChange={(e) => setValue(e.target.value)} />
        ) : (
          <input className={inputClass} placeholder="https://company.com/careers/123" value={value}
            onChange={(e) => setValue(e.target.value)} />
        )}
        <div className="mt-3 flex items-center gap-3">
          <Button onClick={() => void add()} loading={adding} disabled={value.trim().length < (mode === "text" ? 50 : 8)}>
            {adding ? "Analysing and matching..." : "Analyse job"}
          </Button>
          {mode === "text" && <span className="text-xs text-slate-400">{value.length} characters (min 50)</span>}
        </div>
        {addError && <div className="mt-3"><ErrorBox message={addError} /></div>}
      </Card>

      {loading ? <Loading /> : error ? <ErrorBox message={error} onRetry={reload} />
        : !data || data.length === 0 ? <Empty title="No jobs yet">Add your first job above.</Empty>
        : (
          <ul className="grid gap-3 md:grid-cols-2">
            {data.map((j) => (
              <li key={j.id}>
                <Link href={`/jobs/${j.id}`} className="block rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-brand-500">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="truncate font-semibold">{j.title}</p>
                      <p className="truncate text-sm text-slate-500">{[j.company, j.location].filter(Boolean).join(" · ") || "-"}</p>
                    </div>
                    <ScoreBadge score={j.match_score} />
                  </div>
                  <p className="mt-2 line-clamp-1 text-xs text-slate-500">{j.required_skills.join(", ")}</p>
                </Link>
              </li>
            ))}
          </ul>
        )}
    </div>
  );
}
