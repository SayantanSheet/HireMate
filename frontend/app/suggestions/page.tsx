"use client";
// Suggestions inbox: status changes HireMate *suggests* from your Gmail. Nothing changes until you Accept.
import { AlertTriangle, ArrowRight, Check, Inbox, Mail, RefreshCw, X } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { shortDate, STATUS } from "@/components/status";
import { Badge, Button, Card, EmptyState, ErrorBox, PageBody, PageHeader, Skeleton, useToast } from "@/components/ui";
import { api, ApiError, notifySuggestionsChanged } from "@/lib/api";
import type { CheckReport, GmailStatus, Suggestion } from "@/lib/types";
import { useApi } from "@/lib/useApi";

const CATEGORY: Record<Suggestion["category"], string> = {
  interview: "Interview invite", assessment: "Assessment / test", rejection: "Rejection", offer: "Offer",
};

async function load(): Promise<{ gmail: GmailStatus; items: Suggestion[] }> {
  const [gmail, items] = await Promise.all([api.gmailStatus(), api.listSuggestions()]);
  return { gmail, items };
}

function reportText(r: CheckReport): string {
  if (r.tracked_applications === 0) return "You have no applications to track yet (ready, applied or interview).";
  const parts = [`${r.searched} matching email${r.searched === 1 ? "" : "s"} in the last 14 days`, `${r.new} new`];
  parts.push(`${r.suggestions} new suggestion${r.suggestions === 1 ? "" : "s"}`);
  if (r.failed) parts.push(`${r.failed} skipped because the AI was busy (tried again next time)`);
  return parts.join(" · ");
}

export default function SuggestionsPage() {
  const { data, setData, error, loading, reload } = useApi(load);
  const [checking, setChecking] = useState(false);
  const [lastReport, setLastReport] = useState<CheckReport | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const toast = useToast();

  async function check() {
    setChecking(true);
    try {
      const report = await api.gmailCheck();
      setLastReport(report);
      toast.success("Gmail checked", reportText(report));
      await reload();
      notifySuggestionsChanged();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      toast.error("Could not check Gmail", msg);
      if (e instanceof ApiError && e.status === 409) await reload();   // e.g. needs reconnect
    } finally {
      setChecking(false);
    }
  }

  async function decide(s: Suggestion, accept: boolean) {
    setBusyId(s.id);
    try {
      if (accept) {
        await api.acceptSuggestion(s.id);
        toast.success(`${s.company ?? "Application"} moved to ${STATUS[s.to_status].label}`);
      } else {
        await api.dismissSuggestion(s.id);
        toast.info("Suggestion dismissed", "It won't come back.");
      }
      setData((cur) => (cur ? { ...cur, items: cur.items.filter((x) => x.id !== s.id) } : cur));
      notifySuggestionsChanged();
    } catch (e) {
      toast.error(accept ? "Not accepted" : "Not dismissed", e instanceof Error ? e.message : String(e));
    } finally {
      setBusyId(null);
    }
  }

  const gmail = data?.gmail;
  const canCheck = gmail?.configured && gmail.connected && !gmail.needs_reconnect;

  return (
    <>
      <PageHeader title="Suggestions"
        subtitle="Status changes found in your Gmail. HireMate only suggests; nothing changes until you accept."
        actions={canCheck && (
          <Button onClick={check} loading={checking}>{!checking && <RefreshCw aria-hidden />}Check Gmail now</Button>
        )} />
      <PageBody className="max-w-4xl">
        {error && <ErrorBox message={error} onRetry={reload} />}
        {loading && !data && <div className="space-y-3"><Skeleton className="h-40" /><Skeleton className="h-40" /></div>}

        {gmail && !canCheck && (
          <Card>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-body text-fg-muted">
                {!gmail.configured ? "Gmail is not set up on this server (see docs/GMAIL_SETUP.md)."
                  : gmail.needs_reconnect ? "Gmail access has expired. Reconnect it to check for new emails."
                  : "Connect Gmail (read-only) to get status suggestions from your job emails."}
              </p>
              {gmail.configured && (
                <Link href="/settings" className="inline-flex h-9 items-center gap-2 rounded-lg bg-accent px-3.5 text-body font-medium text-accent-fg">
                  <Mail className="h-4 w-4" aria-hidden />{gmail.needs_reconnect ? "Reconnect Gmail" : "Connect Gmail"}
                </Link>
              )}
            </div>
          </Card>
        )}

        {lastReport && <p className="text-caption text-fg-subtle" role="status">Last check: {reportText(lastReport)}</p>}

        {data && data.items.length === 0 && (
          <EmptyState icon={Inbox} title="No suggestions">
            {canCheck ? "Click \"Check Gmail now\" to look for interview invites, tests, rejections and offers."
              : "Suggestions appear here after you connect Gmail and check it."}
          </EmptyState>
        )}

        <ul className="space-y-3">
          {data?.items.map((s) => (
            <li key={s.id}>
              <SuggestionCard s={s} busy={busyId === s.id} disabled={busyId !== null}
                onAccept={() => decide(s, true)} onDismiss={() => decide(s, false)} />
            </li>
          ))}
        </ul>
      </PageBody>
    </>
  );
}

function SuggestionCard({ s, busy, disabled, onAccept, onDismiss }: {
  s: Suggestion; busy: boolean; disabled: boolean; onAccept: () => void; onDismiss: () => void;
}) {
  const from = STATUS[s.from_status], to = STATUS[s.to_status];
  return (
    <Card>
      <div className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-body font-semibold text-fg">{s.company ?? "Application"}{s.title ? ` · ${s.title}` : ""}</p>
            <div className="mt-1.5 flex flex-wrap items-center gap-1.5" aria-label={`Suggested change: ${from.label} to ${to.label}`}>
              <Badge tone={from.tone}>{from.label}</Badge>
              <ArrowRight className="h-3.5 w-3.5 text-fg-subtle" aria-hidden />
              <Badge tone={to.tone}>{to.label}</Badge>
              <span className="ml-1 text-caption text-fg-subtle">{CATEGORY[s.category]} · {Math.round(s.confidence * 100)}% sure</span>
            </div>
          </div>
          <div className="flex gap-2">
            <Button variant="secondary" onClick={onDismiss} disabled={disabled}><X aria-hidden />Dismiss</Button>
            <Button onClick={onAccept} loading={busy} disabled={disabled}>{!busy && <Check aria-hidden />}Accept</Button>
          </div>
        </div>

        {s.suspicious && (
          <p className="flex items-start gap-2 rounded-lg bg-warning-soft px-3 py-2 text-caption text-warning-soft-fg" role="note">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
            This email contains text that looks like instructions to an AI. Open it in Gmail and check it before accepting.
          </p>
        )}

        <div className="rounded-lg border border-border bg-surface-2 px-3 py-2.5">
          <p className="truncate text-body font-medium text-fg" title={s.email.subject}>{s.email.subject || "(no subject)"}</p>
          <p className="truncate text-caption text-fg-subtle">From {s.email.sender_address} · {shortDate(s.email.date)}</p>
          <blockquote className="mt-2 border-l-2 border-accent pl-3 text-body italic text-fg-muted">&ldquo;{s.evidence}&rdquo;</blockquote>
        </div>
      </div>
    </Card>
  );
}
