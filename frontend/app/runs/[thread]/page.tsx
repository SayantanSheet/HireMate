"use client";
import {
  AlertTriangle, ArrowRight, Briefcase, CheckCircle2, MessageSquareText, PauseCircle, RotateCw, Send, ShieldAlert, ShieldCheck, Undo2,
} from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { RunEvent, RunState } from "@/lib/types";
import { agentOf, AgentIcon } from "@/components/agents";
import { Badge, Button, Card, cx, ErrorBox, PageBody, PageHeader, Skeleton, SkeletonText, Spinner, Textarea, useToast } from "@/components/ui";

const STATUS_BADGE: Record<RunState["status"], { label: string; tone: "info" | "warning" | "success" | "danger" | "neutral" }> = {
  running: { label: "Running", tone: "info" },
  waiting_for_human: { label: "Waiting for you", tone: "warning" },
  done: { label: "Saved", tone: "success" },
  error: { label: "Error", tone: "danger" },
  unknown: { label: "Not active", tone: "neutral" },
};

export default function RunPage() {
  const { thread } = useParams<{ thread: string }>();
  const [events, setEvents] = useState<RunEvent[]>([]);
  const [state, setState] = useState<RunState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const sourceRef = useRef<EventSource | null>(null);

  const refresh = useCallback(async () => {
    try {
      setState(await api.getRun(thread));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [thread]);

  // Open the SSE stream. The server replays the timeline from the start, so we reset on open.
  const listen = useCallback(() => {
    sourceRef.current?.close();
    const es = new EventSource(api.streamUrl(thread), { withCredentials: true });   // send the login cookie
    sourceRef.current = es;
    setStreaming(true);
    es.onopen = () => setEvents([]);
    es.onmessage = (msg: MessageEvent<string>) => {
      const e = JSON.parse(msg.data) as RunEvent;
      if (e.type === "end") {
        es.close();          // stop EventSource's automatic reconnect
        setStreaming(false);
        void refresh();
        return;
      }
      if (e.type !== "state") setEvents((prev) => [...prev, e]);
      if (e.type === "waiting_for_human" || e.type === "done" || e.type === "error") void refresh();
    };
    es.onerror = () => {     // connection problem (not an agent error)
      es.close();
      setStreaming(false);
      void refresh();
    };
  }, [thread, refresh]);

  useEffect(() => {
    void refresh();
    listen();
    return () => sourceRef.current?.close();
  }, [refresh, listen]);

  const timeline = events.filter((e) => e.type === "node" || e.type === "error");
  const badge = streaming ? { label: "Live", tone: "info" as const } : state ? STATUS_BADGE[state.status] : null;

  return (
    <>
      <PageHeader back={state?.job_id ? { href: `/jobs/${state.job_id}`, label: "Back to job" } : { href: "/jobs", label: "Jobs" }}
        title="Agent run"
        subtitle={<span className="flex flex-wrap items-center gap-2">
          <span className="font-mono text-caption text-fg-subtle">thread {thread}</span>
          {badge && <Badge tone={badge.tone}>{streaming && <Spinner small />}{badge.label}</Badge>}
        </span>}
        actions={state?.job_id && (
          <Link href={`/jobs/${state.job_id}`} className="inline-flex h-9 items-center gap-2 rounded-lg border border-border bg-surface px-3.5 text-body font-medium text-fg shadow-xs hover:bg-surface-2">
            <Briefcase className="h-4 w-4" aria-hidden />View job
          </Link>
        )} />
      <PageBody>
        {error && <ErrorBox message={error} onRetry={() => void refresh()} />}
        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-5">
          <div className="min-w-0 lg:col-span-2">
            <Card title="Timeline" description="Every step the agents take, as it happens">
              <Timeline items={timeline} streaming={streaming} />
            </Card>
          </div>
          <div className="min-w-0 lg:sticky lg:top-32 lg:col-span-3">
            {!state ? <PanelSkeleton /> : <RunPanel state={state} onAction={listen} />}
          </div>
        </div>
      </PageBody>
    </>
  );
}

function clock(at: string | undefined) {
  if (!at) return "";
  const d = new Date(at);
  return Number.isNaN(d.getTime()) ? "" : d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function Timeline({ items, streaming }: { items: RunEvent[]; streaming: boolean }) {
  if (items.length === 0 && !streaming) return <p className="text-body text-fg-muted">No steps yet.</p>;
  return (
    <ol className="relative" aria-live="polite">
      {items.map((e, i) => {
        const err = e.type === "error";
        const a = agentOf(e.node);
        const last = i === items.length - 1 && !streaming;
        return (
          <li key={i} className="relative flex gap-3 pb-5 last:pb-0">
            {!last && <span className="absolute left-4 top-9 bottom-1 w-px -translate-x-1/2 bg-border" aria-hidden />}
            {err ? (
              <span className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-danger-soft text-danger ring-1 ring-danger/30">
                <AlertTriangle className="h-4 w-4" aria-hidden />
              </span>
            ) : <AgentIcon node={e.node} />}
            <div className="min-w-0 flex-1 pt-0.5">
              <div className="flex items-baseline justify-between gap-2">
                <p className="text-body font-medium text-fg">{err ? "Error" : a.label}</p>
                <time className="shrink-0 font-mono text-[0.6875rem] text-fg-subtle" dateTime={e.at}>{clock(e.at)}</time>
              </div>
              <p className={cx("text-caption break-words", err ? "text-danger" : "text-fg-muted")}>{err ? e.message : e.summary}</p>
            </div>
          </li>
        );
      })}
      {streaming && (
        <li className="relative flex gap-3">
          <span className="relative inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent-soft text-accent-soft-fg">
            <span className="absolute inset-0 animate-ping rounded-full bg-accent/20 motion-reduce:hidden" aria-hidden />
            <Spinner small />
          </span>
          <p className="pt-1.5 text-body text-fg-muted">Working...</p>
        </li>
      )}
    </ol>
  );
}

function wordCount(s: string) {
  return s.trim() ? s.trim().split(/\s+/).length : 0;
}

function RunPanel({ state, onAction }: { state: RunState; onAction: () => void }) {
  const [letter, setLetter] = useState(state.cover_letter ?? "");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const toast = useToast();

  useEffect(() => setLetter(state.cover_letter ?? ""), [state.cover_letter, state.letter_version]);

  async function send(fn: () => Promise<unknown>, done?: string) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setFeedback("");
      onAction();
      if (done) toast.success(done);
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      setError(msg);
      toast.error("That did not work", msg);
    } finally {
      setBusy(false);
    }
  }

  const retry = (
    <Button className="mt-4" onClick={() => void send(() => api.retry(state.thread_id), "Retrying from the last checkpoint")} loading={busy}>
      {!busy && <RotateCw aria-hidden />}Retry from last checkpoint
    </Button>
  );

  if (state.status === "error") {
    return (
      <Card title="Something went wrong">
        <ErrorBox title="The run stopped" message={state.error ?? "The run stopped."} />
        {retry}
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      </Card>
    );
  }
  if (state.status === "unknown") {
    // e.g. the server restarted while this run was working: nothing is running any more
    return (
      <Card title="This run is not active">
        <div className="flex gap-3 text-body text-fg-muted">
          <PauseCircle className="mt-0.5 h-5 w-5 shrink-0 text-fg-subtle" aria-hidden />
          <p>The agents stopped before finishing (for example, the server restarted). You can continue from the last saved step.</p>
        </div>
        {retry}
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      </Card>
    );
  }
  if (state.status === "done") {
    return (
      <Card title={<span className="inline-flex items-center gap-2"><CheckCircle2 className="h-5 w-5 text-success" aria-hidden />Saved to your tracker</span>}
        description="Status: ready to apply. HireMate never submits anything: open the job page and apply yourself.">
        <pre className="max-h-[28rem] overflow-y-auto whitespace-pre-wrap rounded-lg border border-border bg-surface-2 p-4 font-sans text-body leading-relaxed text-fg">{state.cover_letter}</pre>
        <Link href="/applications" className="mt-4 inline-flex items-center gap-1 text-body font-medium text-accent hover:underline">
          Go to applications<ArrowRight className="h-4 w-4" aria-hidden />
        </Link>
      </Card>
    );
  }
  if (!state.waiting_for_human) {
    return (
      <Card title="Cover letter" description="The agents are working. The letter appears here when it is ready for you.">
        <div role="status"><span className="sr-only">The agents are working...</span><SkeletonText lines={8} /></div>
      </Card>
    );
  }

  const edited = letter.trim() !== (state.cover_letter ?? "").trim();
  const review = state.review;
  const words = wordCount(letter);
  const rounds = Math.max(0, state.feedback_left);
  return (
    <section className="rounded-xl border border-border bg-surface shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-border px-5 py-4">
        <div>
          <h2 className="text-section text-fg">Your approval</h2>
          <p className="mt-0.5 text-caption text-fg-subtle">Cover letter, draft v{state.letter_version}{state.match && <> · match {state.match.score}/100</>}</p>
        </div>
        {review && (review.approved
          ? <Badge tone="success" icon={ShieldCheck}>Reviewer approved</Badge>
          : <Badge tone="danger" icon={ShieldAlert}>Reviewer: not approved</Badge>)}
      </div>

      <div className="space-y-4 px-5 py-4">
        {review && review.problems.length > 0 && (
          <div className="rounded-lg border border-warning/40 bg-warning-soft p-3 text-body text-warning-soft-fg">
            <p className="flex items-center gap-2 font-medium"><AlertTriangle className="h-4 w-4 shrink-0" aria-hidden />Claims that may not be in your resume</p>
            <ul className="mt-1 list-disc space-y-1 pl-6">{review.problems.map((p) => <li key={p}>{p}</li>)}</ul>
          </div>
        )}

        <div>
          <div className="mb-1.5 flex items-center justify-between gap-2">
            <label htmlFor="letter" className="text-caption font-medium text-fg-muted">Letter (you can edit it directly)</label>
            <span className="flex items-center gap-2 text-caption text-fg-subtle">
              {edited && <Badge tone="accent">Edited</Badge>}
              <span className="tabular-nums">{words} words</span>
            </span>
          </div>
          <Textarea id="letter" rows={16} value={letter} onChange={(e) => setLetter(e.target.value)}
            className="max-h-[50dvh] text-[0.9375rem] leading-relaxed" />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Button loading={busy} onClick={() => void send(() =>
            api.decide(state.thread_id, edited ? { action: "edit", text: letter } : { action: "approve" }),
            edited ? "Your edit was approved and is being saved" : "Approved: saving to your tracker")}>
            {!busy && <CheckCircle2 aria-hidden />}{edited ? "Save my edit & approve" : "Approve"}
          </Button>
          {edited && <Button variant="ghost" onClick={() => setLetter(state.cover_letter ?? "")}><Undo2 aria-hidden />Undo edits</Button>}
        </div>
      </div>

      <div className="border-t border-border px-5 py-4">
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <label htmlFor="feedback" className="flex items-center gap-1.5 text-caption font-medium text-fg-muted">
            <MessageSquareText className="h-3.5 w-3.5" aria-hidden />Or ask the writer for changes
          </label>
          <span className="flex items-center gap-1.5 text-caption text-fg-subtle" aria-label={`${rounds} feedback rounds left`}>
            {[0, 1, 2].map((i) => <span key={i} className={cx("h-1.5 w-4 rounded-full", i < rounds ? "bg-accent" : "bg-surface-3")} aria-hidden />)}
            <span className="tabular-nums">{rounds} left</span>
          </span>
        </div>
        <Textarea id="feedback" rows={2} placeholder="e.g. Make it shorter and mention my StudyBuddy project first" value={feedback}
          onChange={(e) => setFeedback(e.target.value)} />
        <Button className="mt-2" variant="secondary" loading={busy} disabled={!feedback.trim() || state.feedback_left <= 0}
          onClick={() => void send(() => api.decide(state.thread_id, { action: "feedback", text: feedback }), "Feedback sent to the writer")}>
          {!busy && <Send aria-hidden />}Send feedback
        </Button>
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      </div>
    </section>
  );
}

function PanelSkeleton() {
  return (
    <div role="status" className="rounded-xl border border-border bg-surface p-5 shadow-card">
      <span className="sr-only">Loading run...</span>
      <Skeleton className="mb-4 h-4 w-40" /><Skeleton className="mb-4 h-72 w-full" /><Skeleton className="h-9 w-28" />
    </div>
  );
}
