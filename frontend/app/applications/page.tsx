"use client";
import { Briefcase, Calendar, Check, ChevronDown, Copy, FileText, GripVertical, PenLine, SquareKanban } from "lucide-react";
import Link from "next/link";
import { useState, type DragEvent } from "react";
import { api } from "@/lib/api";
import { APP_STATUSES, type ApplicationOut, type AppStatus } from "@/lib/types";
import { useApi } from "@/lib/useApi";
import { shortDate, STATUS } from "@/components/status";
import { Badge, Button, cx, EmptyState, ErrorBox, Modal, PageBody, PageHeader, ScoreBadge, Skeleton, Tooltip, useToast } from "@/components/ui";

export default function ApplicationsPage() {
  const { data, setData, error, loading, reload } = useApi(api.listApplications);
  const [moveError, setMoveError] = useState<string | null>(null);
  const [over, setOver] = useState<AppStatus | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  const toast = useToast();

  async function move(id: string, status: AppStatus) {
    if (!data) return;
    const before = data;
    setData(data.map((a) => (a.id === id ? { ...a, status } : a)));  // optimistic update
    setMoveError(null);
    try {
      const updated = await api.setStatus(id, status);
      setData((cur) => (cur ?? []).map((a) => (a.id === id ? updated : a)));
      toast.success(`Moved to ${STATUS[status].label}`, updated.title ?? undefined);
    } catch (e) {
      setData(before);  // undo on failure
      const msg = e instanceof Error ? e.message : String(e);
      setMoveError(msg);
      toast.error("Could not move the card", msg);
    }
  }

  function onDrop(e: DragEvent<HTMLDivElement>, status: AppStatus) {
    e.preventDefault();
    setOver(null);
    const id = e.dataTransfer.getData("text/plain");
    if (id) void move(id, status);
  }

  const open = data?.find((a) => a.id === openId) ?? null;
  const findJobs = (
    <Link href="/jobs" className="inline-flex h-9 items-center gap-2 rounded-lg border border-border bg-surface px-3.5 text-body font-medium text-fg shadow-xs hover:bg-surface-2">
      <Briefcase className="h-4 w-4" aria-hidden />Find jobs
    </Link>
  );

  return (
    <>
      <PageHeader title="Applications"
        subtitle="Drag cards between columns, or use the status menu. You apply yourself: HireMate only prepares the material."
        actions={findJobs} />
      <PageBody className="max-w-none">
        <div className="mx-auto max-w-6xl space-y-6">
          {moveError && <ErrorBox message={moveError} />}
          {loading ? <BoardSkeleton /> : error ? <ErrorBox message={error} onRetry={reload} />
            : !data || data.length === 0 ? (
              <EmptyState icon={SquareKanban} title="No applications yet" action={findJobs}>
                Approve a cover letter in an agent run and it shows up here, ready to apply.
              </EmptyState>
            ) : (
              <div className="-mx-4 flex snap-x snap-mandatory gap-4 overflow-x-auto px-4 pb-2 sm:-mx-6 sm:px-6 lg:mx-0 lg:px-0 xl:grid xl:grid-cols-5 xl:overflow-visible">
                {APP_STATUSES.map((s) => {
                  const items = data.filter((a) => a.status === s);
                  return (
                    <div key={s} role="group" aria-label={`${STATUS[s].label}, ${items.length}`}
                      onDragOver={(e) => { e.preventDefault(); setOver(s); }}
                      onDragLeave={() => setOver(null)}
                      onDrop={(e) => onDrop(e, s)}
                      className={cx("flex w-[78%] shrink-0 snap-start flex-col rounded-xl border-t-4 bg-surface-2 p-3 transition-colors sm:w-72 xl:w-auto",
                        STATUS[s].bar, over === s ? "bg-accent-soft ring-2 ring-accent/40" : "ring-1 ring-border")}>
                      <div className="mb-3 flex items-center justify-between px-1">
                        <p className="text-body font-semibold text-fg">{STATUS[s].label}</p>
                        <span className="inline-flex min-w-6 items-center justify-center rounded-full bg-surface px-2 py-0.5 text-caption font-semibold tabular-nums text-fg-muted ring-1 ring-border">{items.length}</span>
                      </div>
                      <div className="flex min-h-32 flex-1 flex-col gap-3">
                        {items.map((a) => <AppCard key={a.id} app={a} onMove={move} onOpen={() => setOpenId(a.id)} />)}
                        {items.length === 0 && (
                          <div className="flex flex-1 items-center justify-center rounded-lg border border-dashed border-border px-3 py-6 text-center text-caption text-fg-subtle">
                            Drop a card here
                          </div>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
        </div>
      </PageBody>

      <LetterDrawer app={open} onClose={() => setOpenId(null)} />
    </>
  );
}

function AppCard({ app, onMove, onOpen }: { app: ApplicationOut; onMove: (id: string, s: AppStatus) => Promise<void>; onOpen: () => void }) {
  return (
    <article draggable onDragStart={(e) => e.dataTransfer.setData("text/plain", app.id)}
      className="group cursor-grab rounded-lg border border-border bg-surface p-3 shadow-card transition-shadow hover:shadow-pop active:cursor-grabbing">
      <div className="flex items-start justify-between gap-2">
        <p className="min-w-0 text-caption font-medium text-fg-subtle">{app.company ?? "Company"}</p>
        <GripVertical className="h-4 w-4 shrink-0 text-fg-subtle opacity-0 transition-opacity group-hover:opacity-100" aria-hidden />
      </div>
      <Link href={`/jobs/${app.job_id}`} className="mt-0.5 block text-body font-semibold leading-snug text-fg hover:text-accent">{app.title ?? "Job"}</Link>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <ScoreBadge score={app.score} />
        {app.edited_by_human && <Badge icon={PenLine}>edited</Badge>}
        <span className="inline-flex items-center gap-1 text-caption text-fg-subtle"><Calendar className="h-3 w-3" aria-hidden />{shortDate(app.updated_at)}</span>
      </div>
      <div className="mt-3 flex items-center gap-2 border-t border-border pt-3">
        <div className="relative min-w-0 flex-1">
          <select aria-label={`Status of ${app.title ?? "application"}`} value={app.status}
            onChange={(e) => void onMove(app.id, e.target.value as AppStatus)}
            className="h-8 w-full appearance-none truncate rounded-md border border-border-input bg-surface pl-2 pr-7 text-caption text-fg">
            {APP_STATUSES.map((s) => <option key={s} value={s}>{STATUS[s].label}</option>)}
          </select>
          <ChevronDown className="pointer-events-none absolute right-2 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-fg-subtle" aria-hidden />
        </div>
        <Tooltip content="Open cover letter">
          <Button size="icon" variant="ghost" className="h-8 w-8" onClick={onOpen} aria-label={`Open the cover letter for ${app.title ?? "this application"}`}>
            <FileText aria-hidden />
          </Button>
        </Tooltip>
      </div>
    </article>
  );
}

function LetterDrawer({ app, onClose }: { app: ApplicationOut | null; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const toast = useToast();
  function copy() {
    if (!app) return;
    void navigator.clipboard.writeText(app.cover_letter).then(() => {
      setCopied(true);
      toast.success("Cover letter copied");
      setTimeout(() => setCopied(false), 1500);
    }, () => toast.error("Could not copy", "Select the text and copy it yourself."));
  }
  return (
    <Modal variant="drawer" open={app !== null} onClose={onClose}
      title={app?.title ?? "Cover letter"}
      description={app ? [app.company, app.location].filter(Boolean).join(" · ") : undefined}
      footer={app && <>
        <Link href={`/jobs/${app.job_id}`} className="inline-flex h-9 items-center rounded-lg px-3.5 text-body font-medium text-fg-muted hover:bg-surface-3 hover:text-fg">Open job</Link>
        <Button onClick={copy}>{copied ? <Check aria-hidden /> : <Copy aria-hidden />}{copied ? "Copied!" : "Copy letter"}</Button>
      </>}>
      {app && (
        <>
          <div className="mb-4 flex flex-wrap items-center gap-2">
            <Badge tone={STATUS[app.status].tone}>{STATUS[app.status].label}</Badge>
            <ScoreBadge score={app.score} />
            {app.edited_by_human && <Badge icon={PenLine}>edited by you</Badge>}
          </div>
          <pre className="whitespace-pre-wrap font-sans text-body leading-relaxed text-fg">{app.cover_letter}</pre>
        </>
      )}
    </Modal>
  );
}

function BoardSkeleton() {
  return (
    <div role="status" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-5">
      <span className="sr-only">Loading applications...</span>
      {[0, 1, 2, 3, 4].map((i) => (
        <div key={i} className="space-y-3 rounded-xl bg-surface-2 p-3 ring-1 ring-border">
          <Skeleton className="h-4 w-24" /><Skeleton className="h-28 w-full rounded-lg" />
        </div>
      ))}
    </div>
  );
}
