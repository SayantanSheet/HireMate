"use client";
import { Trash2, UserRound } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import GmailCard from "@/components/GmailCard";
import { shortDate } from "@/components/status";
import { Button, Card, ErrorBox, Field, Input, Modal, PageBody, PageHeader, useToast } from "@/components/ui";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";

export default function SettingsPage() {
  const { user, setUser } = useAuth();
  const router = useRouter();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  function close() {
    if (busy) return;
    setOpen(false);
    setPassword("");
    setError(null);
  }

  async function onDelete(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.deleteAccount(password);
      setUser(null);
      toast.success("Account deleted", "Your account and all your data are gone.");
      router.replace("/signup");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title="Settings" subtitle="Your account." />
      <PageBody className="max-w-3xl">
        <Card title="Account">
          <div className="flex items-center gap-3">
            <UserRound className="h-5 w-5 text-fg-subtle" aria-hidden />
            <div className="min-w-0">
              <p className="truncate text-body font-medium text-fg">{user?.email}</p>
              {user && <p className="text-caption text-fg-subtle">Member since {shortDate(user.created_at)}</p>}
            </div>
          </div>
        </Card>

        <GmailCard />

        <Card title="Delete my account"
          description="Removes your account and ALL your data: resume profile, jobs, agent runs (and their saved progress), applications and Gmail suggestions. Gmail access is revoked at Google too. This cannot be undone.">
          <Button variant="danger" onClick={() => setOpen(true)}><Trash2 aria-hidden />Delete my account</Button>
        </Card>
      </PageBody>

      <Modal open={open} onClose={close} title="Delete your account?"
        description="Everything is deleted for good. Type your password to confirm.">
        <form onSubmit={onDelete} className="space-y-4">
          {error && <ErrorBox title="Not deleted" message={error} />}
          <Field label="Password" htmlFor="confirm-password">
            <Input id="confirm-password" type="password" autoComplete="current-password" required autoFocus
              value={password} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" onClick={close} disabled={busy}>Cancel</Button>
            <Button type="submit" variant="danger" loading={busy} disabled={!password}>
              {!busy && <Trash2 aria-hidden />}Delete everything
            </Button>
          </div>
        </form>
      </Modal>
    </>
  );
}
