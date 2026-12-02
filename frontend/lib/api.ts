// Tiny typed API client. Only the PUBLIC backend URL is known to the browser;
// API keys and the database stay on the backend.
//
// Login: the backend sets an httpOnly cookie, so this code never sees or stores a token.
// `credentials: "include"` makes the browser send that cookie to the API, and every
// state-changing request carries the CSRF header the backend requires.
import type {
  ApplicationOut, AppStatus, CheckReport, Credentials, DecisionIn, DisconnectOut, GmailStatus, JobIn, JobOut,
  Profile, ProfileOut, RunStarted, RunState, Stats, Suggestion, UserOut,
} from "./types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

const CSRF_HEADER = { "X-HireMate-CSRF": "1" };
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

/** Only same-app paths like "/jobs/1" — never "//evil.com" or "https://..." (no open redirect). */
export function safeNext(next: string | null | undefined): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/\\") ? next : "/";
}

function goToLogin() {
  if (typeof window === "undefined") return;
  const here = window.location.pathname + window.location.search;
  if (here.startsWith("/login") || here.startsWith("/signup")) return;
  window.location.assign(`/login?next=${encodeURIComponent(here)}`);
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (UNSAFE.has(method)) Object.entries(CSRF_HEADER).forEach(([k, v]) => headers.set(k, v));
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...init, headers, credentials: "include" });
  } catch {
    throw new ApiError("Cannot reach the HireMate backend. Is `uvicorn app.main:app` running on port 8000?", 0);
  }
  // session expired or logged out elsewhere: back to the login page (auth calls handle 401 themselves)
  if (res.status === 401 && !path.startsWith("/api/auth/")) goToLogin();
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body: unknown = await res.json();
      if (body && typeof body === "object" && "detail" in body) {
        const detail = (body as { detail: unknown }).detail;
        message = typeof detail === "string" ? detail
          : Array.isArray(detail) ? detail.map((d: { msg?: string }) => d.msg ?? "").join("; ")
          : message;
      }
    } catch { /* not JSON */ }
    throw new ApiError(message, res.status);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  signup: (c: Credentials) => request<UserOut>("/api/auth/signup", json("POST", c)),
  login: (c: Credentials) => request<UserOut>("/api/auth/login", json("POST", c)),
  logout: () => request<void>("/api/auth/logout", { method: "POST" }),
  me: () => request<UserOut>("/api/auth/me"),
  deleteAccount: (password: string) => request<void>("/api/account", json("DELETE", { password })),

  gmailStatus: () => request<GmailStatus>("/api/gmail/status"),
  gmailConnect: () => request<{ auth_url: string }>("/api/gmail/connect", { method: "POST" }),
  gmailDisconnect: () => request<DisconnectOut>("/api/gmail/disconnect", { method: "POST" }),
  gmailCheck: () => request<CheckReport>("/api/gmail/check", { method: "POST" }),

  listSuggestions: () => request<Suggestion[]>("/api/suggestions"),
  suggestionCount: () => request<{ pending: number }>("/api/suggestions/count"),
  acceptSuggestion: (id: string) => request<ApplicationOut>(`/api/suggestions/${id}/accept`, { method: "POST" }),
  dismissSuggestion: (id: string) => request<void>(`/api/suggestions/${id}/dismiss`, { method: "POST" }),

  stats: () => request<Stats>("/api/stats"),

  getProfile: () => request<ProfileOut>("/api/resume"),
  uploadResume: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<ProfileOut>("/api/resume", { method: "POST", body: form });
  },
  saveProfile: (p: Profile) => request<ProfileOut>("/api/resume", json("PUT", p)),

  listJobs: () => request<JobOut[]>("/api/jobs"),
  getJob: (id: string) => request<JobOut>(`/api/jobs/${id}`),
  addJob: (body: JobIn) => request<JobOut>("/api/jobs", json("POST", body)),
  rematch: (id: string) => request<JobOut>(`/api/jobs/${id}/match`, { method: "POST" }),
  startRun: (jobId: string) => request<RunStarted>(`/api/jobs/${jobId}/run`, { method: "POST" }),

  getRun: (threadId: string) => request<RunState>(`/api/runs/${threadId}`),
  decide: (threadId: string, d: DecisionIn) => request<RunStarted>(`/api/runs/${threadId}/decision`, json("POST", d)),
  retry: (threadId: string) => request<RunStarted>(`/api/runs/${threadId}/retry`, { method: "POST" }),
  streamUrl: (threadId: string) => `${API_URL}/api/runs/${threadId}/stream`,

  listApplications: () => request<ApplicationOut[]>("/api/applications"),
  setStatus: (id: string, status: AppStatus) =>
    request<ApplicationOut>(`/api/applications/${id}`, json("PATCH", { status })),
};

/** Tell the nav badge to refetch the pending-suggestions count. */
export const SUGGESTIONS_CHANGED = "hm:suggestions-changed";
export const notifySuggestionsChanged = () => window.dispatchEvent(new Event(SUGGESTIONS_CHANGED));
