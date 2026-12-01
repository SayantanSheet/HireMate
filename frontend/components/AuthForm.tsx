"use client";
// One form for /login and /signup. The backend sets the session cookie; we only show the result.
import { LogIn, UserPlus } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState, type FormEvent } from "react";
import { Logo } from "@/components/AppShell";
import { Button, Card, ErrorBox, Field, Input } from "@/components/ui";
import { api, safeNext } from "@/lib/api";
import { useAuth } from "@/lib/auth";

const MIN_PASSWORD = 8;

export default function AuthForm({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const params = useSearchParams();
  const next = safeNext(params.get("next"));
  const { user, setUser } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const isSignup = mode === "signup";
  const tooShort = isSignup && password.length > 0 && password.length < MIN_PASSWORD;

  useEffect(() => { if (user) router.replace(next); }, [user, next, router]);   // already logged in

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (tooShort) return;
    setBusy(true);
    setError(null);
    try {
      const creds = { email: email.trim(), password };
      setUser(await (isSignup ? api.signup(creds) : api.login(creds)));   // effect above redirects
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const otherHref = `${isSignup ? "/login" : "/signup"}${next !== "/" ? `?next=${encodeURIComponent(next)}` : ""}`;

  return (
    <div className="mx-auto w-full max-w-sm space-y-6">
      <div className="flex justify-center"><Logo /></div>
      <Card title={isSignup ? "Create your account" : "Log in"}
        description={isSignup ? "Your resume, jobs and applications stay private to you." : "Welcome back."}>
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          {error && <ErrorBox title={isSignup ? "Could not sign up" : "Could not log in"} message={error} />}
          <Field label="Email" htmlFor="email">
            <Input id="email" type="email" autoComplete="email" required value={email}
              onChange={(e) => setEmail(e.target.value)} autoFocus />
          </Field>
          <Field label="Password" htmlFor="password"
            hint={isSignup ? `At least ${MIN_PASSWORD} characters.` : undefined}
            error={tooShort ? `Use at least ${MIN_PASSWORD} characters.` : undefined}>
            <Input id="password" type="password" required minLength={isSignup ? MIN_PASSWORD : 1} maxLength={128}
              autoComplete={isSignup ? "new-password" : "current-password"} value={password}
              aria-invalid={tooShort || undefined} onChange={(e) => setPassword(e.target.value)} />
          </Field>
          <Button type="submit" className="w-full" loading={busy} disabled={!email.trim() || !password || tooShort}>
            {isSignup ? <UserPlus aria-hidden /> : <LogIn aria-hidden />}
            {isSignup ? "Create account" : "Log in"}
          </Button>
        </form>
      </Card>
      <p className="text-center text-body text-fg-muted">
        {isSignup ? "Already have an account? " : "New to HireMate? "}
        <Link href={otherHref} className="font-medium text-accent hover:underline">
          {isSignup ? "Log in" : "Create an account"}
        </Link>
      </p>
    </div>
  );
}
