"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { RunEvent, RunState } from "@/lib/types";
import { Button, Card, ErrorBox, inputClass, Loading, PageTitle, Pill, Spinner } from "@/components/ui";

const NODE_COLORS: Record<string, string> = {
  supervisor: "bg-slate-500", matcher: "bg-violet-500", writer: "bg-brand-500",
  reviewer: "bg-amber-500", human: "bg-emerald-500", tracker: "bg-teal-600",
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
    const es = new EventSource(api.streamUrl(thread));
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

  return (
    <div className="space-y-6">
      <PageTitle title="Agent run" subtitle={`thread ${thread}`} />
      {error && <ErrorBox message={error} onRetry={() => void refresh()} />}
      <div className="grid gap-6 lg:grid-cols-5">
        <div className="lg:col-span-2">
          <Card title="Live timeline" actions={streaming ? <Pill tone="blue"><Spinner small /> live</Pill> : state && <StatusPill s={state.status} />}>
            {timeline.length === 0 && !streaming ? <p className="text-sm text-slate-500">No steps yet.</p> : (
              <ol className="relative space-y-3 border-l border-slate-200 pl-5">
                {timeline.map((e, i) => (
                  <li key={i} className="relative">
                    <span className={`absolute -left-[26px] top-1.5 h-3 w-3 rounded-full ${e.type === "error" ? "bg-rose-500" : NODE_COLORS[e.node ?? ""] ?? "bg-slate-400"}`} />
                    <p className="text-sm font-medium capitalize">{e.type === "error" ? "Error" : e.node}</p>
                    <p className="text-xs text-slate-500">{e.type === "error" ? e.message : e.summary}</p>
                  </li>
                ))}
                {streaming && <li className="text-xs text-slate-400">working...</li>}
              </ol>
            )}
          </Card>
        </div>
        <div className="lg:col-span-3">
          {!state ? <Loading /> : <RunPanel state={state} onAction={listen} />}
        </div>
      </div>
    </div>
  );
}

function StatusPill({ s }: { s: RunState["status"] }) {
  const tone = s === "done" ? "green" : s === "waiting_for_human" ? "amber" : s === "error" ? "rose" : "slate";
  return <Pill tone={tone}>{s.replaceAll("_", " ")}</Pill>;
}

function RunPanel({ state, onAction }: { state: RunState; onAction: () => void }) {
  const [letter, setLetter] = useState(state.cover_letter ?? "");
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => setLetter(state.cover_letter ?? ""), [state.cover_letter, state.letter_version]);

  async function send(fn: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      setFeedback("");
      onAction();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (state.status === "error") {
    return (
      <Card title="Something went wrong">
        <ErrorBox message={state.error ?? "The run stopped."} />
        <Button className="mt-3" onClick={() => void send(() => api.retry(state.thread_id))} loading={busy}>Retry from last checkpoint</Button>
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      </Card>
    );
  }
  if (state.status === "done") {
    return (
      <Card title="Saved to your tracker">
        <p className="text-sm text-slate-600">Status: <b>ready to apply</b>. HireMate never submits anything - open the job page and apply yourself.</p>
        <pre className="mt-3 whitespace-pre-wrap rounded-lg bg-slate-50 p-4 font-sans text-sm">{state.cover_letter}</pre>
        <Link href="/applications" className="mt-3 inline-block text-sm text-brand-600 underline">Go to applications</Link>
      </Card>
    );
  }
  if (state.status === "unknown") {
    // e.g. the server restarted while this run was working: nothing is running any more
    return (
      <Card title="This run is not active">
        <p className="text-sm text-slate-600">The agents stopped before finishing (for example, the server restarted). You can continue from the last saved step.</p>
        <Button className="mt-3" onClick={() => void send(() => api.retry(state.thread_id))} loading={busy}>Retry from last checkpoint</Button>
        {error && <div className="mt-3"><ErrorBox message={error} /></div>}
      </Card>
    );
  }
  if (!state.waiting_for_human) {
    return <Card title="Cover letter"><Loading text="The agents are working..." /></Card>;
  }

  const edited = letter.trim() !== (state.cover_letter ?? "").trim();
  const review = state.review;
  return (
    <Card title={`Cover letter - draft v${state.letter_version}`}
      actions={review && (review.approved ? <Pill tone="green">Reviewer approved</Pill> : <Pill tone="rose">Reviewer: not approved</Pill>)}>
      {review && review.problems.length > 0 && (
        <div className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">Reviewer found claims that may not be in your resume:</p>
          <ul className="mt-1 list-disc pl-5">{review.problems.map((p) => <li key={p}>{p}</li>)}</ul>
        </div>
      )}
      <textarea className={`${inputClass} font-serif leading-relaxed`} rows={16} value={letter} onChange={(e) => setLetter(e.target.value)} />
      <div className="mt-3 flex flex-wrap gap-2">
        <Button loading={busy} onClick={() => void send(() =>
          api.decide(state.thread_id, edited ? { action: "edit", text: letter } : { action: "approve" }))}>
          {edited ? "Save my edit & approve" : "Approve"}
        </Button>
        {edited && <Button variant="ghost" onClick={() => setLetter(state.cover_letter ?? "")}>Undo edits</Button>}
      </div>
      <div className="mt-5 border-t border-slate-100 pt-4">
        <p className="mb-1 text-sm font-medium">Or ask the writer for changes ({state.feedback_left} left)</p>
        <textarea className={inputClass} rows={2} placeholder="e.g. Make it shorter and mention my LaLiga project first" value={feedback}
          onChange={(e) => setFeedback(e.target.value)} />
        <Button className="mt-2" variant="secondary" loading={busy} disabled={!feedback.trim() || state.feedback_left <= 0}
          onClick={() => void send(() => api.decide(state.thread_id, { action: "feedback", text: feedback }))}>
          Send feedback
        </Button>
      </div>
      {error && <div className="mt-3"><ErrorBox message={error} /></div>}
    </Card>
  );
}
