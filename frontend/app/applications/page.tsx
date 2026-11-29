"use client";
import Link from "next/link";
import { useState, type DragEvent } from "react";
import { api } from "@/lib/api";
import { APP_STATUSES, type ApplicationOut, type AppStatus } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { Empty, ErrorBox, inputClass, Loading, PageTitle, ScoreBadge } from "@/components/ui";

const LABEL: Record<AppStatus, string> = { ready: "Ready to apply", applied: "Applied", interview: "Interview", rejected: "Rejected", offer: "Offer" };

export default function ApplicationsPage() {
  const { data, setData, error, loading, reload } = useApi(api.listApplications);
  const [moveError, setMoveError] = useState<string | null>(null);
  const [over, setOver] = useState<AppStatus | null>(null);

  async function move(id: string, status: AppStatus) {
    if (!data) return;
    const before = data;
    setData(data.map((a) => (a.id === id ? { ...a, status } : a)));  // optimistic update
    setMoveError(null);
    try {
      const updated = await api.setStatus(id, status);
      setData((cur) => (cur ?? []).map((a) => (a.id === id ? updated : a)));
    } catch (e) {
      setData(before);  // undo on failure
      setMoveError(e instanceof Error ? e.message : String(e));
    }
  }

  function onDrop(e: DragEvent<HTMLDivElement>, status: AppStatus) {
    e.preventDefault();
    setOver(null);
    const id = e.dataTransfer.getData("text/plain");
    if (id) void move(id, status);
  }

  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;

  return (
    <div className="space-y-6">
      <PageTitle title="Applications" subtitle="Drag cards between columns (or use the dropdown). You apply yourself - HireMate only prepares the material." />
      {moveError && <ErrorBox message={moveError} />}
      {!data || data.length === 0 ? (
        <Empty title="No applications yet">Approve a cover letter in an agent run and it shows up here.</Empty>
      ) : (
        <div className="grid gap-4 overflow-x-auto md:grid-cols-5">
          {APP_STATUSES.map((s) => {
            const items = data.filter((a) => a.status === s);
            return (
              <div key={s}
                onDragOver={(e) => { e.preventDefault(); setOver(s); }}
                onDragLeave={() => setOver(null)}
                onDrop={(e) => onDrop(e, s)}
                className={`min-h-40 rounded-xl p-3 transition ${over === s ? "bg-brand-100" : "bg-slate-100"}`}>
                <p className="mb-3 text-sm font-semibold text-slate-700">{LABEL[s]} <span className="text-slate-400">({items.length})</span></p>
                <div className="space-y-3">{items.map((a) => <AppCard key={a.id} app={a} onMove={move} />)}</div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function AppCard({ app, onMove }: { app: ApplicationOut; onMove: (id: string, s: AppStatus) => Promise<void> }) {
  const [copied, setCopied] = useState(false);
  return (
    <div draggable onDragStart={(e) => e.dataTransfer.setData("text/plain", app.id)}
      className="cursor-grab rounded-lg border border-slate-200 bg-white p-3 text-sm shadow-sm active:cursor-grabbing">
      <div className="flex items-start justify-between gap-2">
        <Link href={`/jobs/${app.job_id}`} className="font-medium hover:underline">{app.title ?? "Job"}</Link>
        <ScoreBadge score={app.score} />
      </div>
      <p className="text-xs text-slate-500">{app.company ?? "-"}</p>
      <p className="text-xs text-slate-400">updated {new Date(app.updated_at).toLocaleDateString()}</p>
      <select aria-label="Change status" className={`${inputClass} mt-2 py-1 text-xs`} value={app.status}
        onChange={(e) => void onMove(app.id, e.target.value as AppStatus)}>
        {APP_STATUSES.map((s) => <option key={s} value={s}>{LABEL[s]}</option>)}
      </select>
      <details className="mt-2">
        <summary className="cursor-pointer text-xs text-brand-600">Cover letter</summary>
        <pre className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap font-sans text-xs text-slate-700">{app.cover_letter}</pre>
        <button className="mt-1 text-xs text-brand-600 underline" onClick={() => {
          void navigator.clipboard.writeText(app.cover_letter).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); });
        }}>{copied ? "Copied!" : "Copy"}</button>
      </details>
    </div>
  );
}
