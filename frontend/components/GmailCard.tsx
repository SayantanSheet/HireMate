"use client";
// Settings > Gmail. Connecting Gmail is separate from logging in to HireMate, and READ-ONLY.
import { Mail, Unplug } from "lucide-react";
import { useEffect, useState } from "react";
import { shortDate } from "@/components/status";
import { Badge, Button, Card, ErrorBox, Modal, Skeleton, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { useApi } from "@/lib/useApi";

const GOOGLE_CONSENT = "https://accounts.google.com/";

// The backend sends you back to /settings?gmail=<one of these>
const RESULT: Record<string, { tone: "success" | "error" | "info"; title: string; text?: string }> = {
  connected: { tone: "success", title: "Gmail connected", text: "HireMate can now read (never change) your email." },
  denied: { tone: "info", title: "Gmail not connected", text: "You cancelled at Google." },
  expired: { tone: "error", title: "Gmail not connected", text: "That connect link expired or was already used. Try again." },
  wrong_scope: { tone: "error", title: "Gmail not connected", text: "HireMate needs the \"View your email messages\" permission, and nothing more. Try again and tick that box." },
  failed: { tone: "error", title: "Gmail not connected", text: "Google could not finish the connection. Try again in a minute." },
};

export default function GmailCard() {
  const { data, error, loading, reload } = useApi(api.gmailStatus);
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const toast = useToast();

  // show the result of the Google round-trip once, then clean the URL
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const result = params.get("gmail");
    if (!result) return;
    const r = RESULT[result];
    if (r) toast[r.tone](r.title, r.text);
    window.history.replaceState(null, "", window.location.pathname);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function connect() {
    setBusy(true);
    try {
      const { auth_url } = await api.gmailConnect();
      if (!auth_url.startsWith(GOOGLE_CONSENT)) throw new Error("Unexpected sign-in address.");
      window.location.assign(auth_url);   // off to Google; we come back to /settings?gmail=...
    } catch (e) {
      toast.error("Could not start", e instanceof Error ? e.message : String(e));
      setBusy(false);
    }
  }

  async function disconnect() {
    setBusy(true);
    try {
      const r = await api.gmailDisconnect();
      if (r.was_connected && !r.revoked_at_google) {
        toast.info("Gmail disconnected", "Deleted here. Google didn't confirm, so also remove HireMate at myaccount.google.com/permissions.");
      } else {
        toast.success("Gmail disconnected", "Access was revoked at Google and deleted here.");
      }
      setConfirm(false);
      await reload();
    } catch (e) {
      toast.error("Could not disconnect", e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Gmail"
      description="Optional. HireMate can read job emails (read-only) to SUGGEST status updates for your applications. It never sends, deletes or changes email, and nothing changes until you accept.">
      {loading && !data ? <Skeleton className="h-9 w-48" />
        : error ? <ErrorBox message={error} onRetry={reload} />
        : !data?.configured ? (
          <p className="text-body text-fg-muted">
            Gmail is not set up on this server yet. Follow <code className="font-mono text-caption">docs/GMAIL_SETUP.md</code>, then restart the backend.
          </p>
        ) : data.connected ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <Mail className="h-4 w-4 shrink-0 text-fg-subtle" aria-hidden />
                <span className="truncate text-body font-medium text-fg">{data.email}</span>
                {data.needs_reconnect ? <Badge tone="danger">Expired</Badge> : <Badge tone="success">Read-only</Badge>}
              </div>
              {data.needs_reconnect ? (
                <p className="mt-1 text-caption text-danger" role="alert">Google stopped accepting this connection (in Testing mode it lasts 7 days). Click Reconnect.</p>
              ) : data.connected_at && <p className="mt-1 text-caption text-fg-subtle">Connected {shortDate(data.connected_at)}</p>}
            </div>
            <div className="flex gap-2">
              <Button variant="secondary" onClick={connect} loading={busy}>Reconnect</Button>
              <Button variant="ghost" onClick={() => setConfirm(true)} disabled={busy}><Unplug aria-hidden />Disconnect</Button>
            </div>
          </div>
        ) : (
          <Button onClick={connect} loading={busy}>{!busy && <Mail aria-hidden />}Connect Gmail</Button>
        )}

      <Modal open={confirm} onClose={() => !busy && setConfirm(false)} title="Disconnect Gmail?"
        description="HireMate gives its access back to Google and deletes its stored token."
        footer={<>
          <Button variant="secondary" onClick={() => setConfirm(false)} disabled={busy}>Cancel</Button>
          <Button variant="danger" onClick={disconnect} loading={busy}>Disconnect</Button>
        </>}>
        <p className="text-body text-fg-muted">You can connect again at any time.</p>
      </Modal>
    </Card>
  );
}
