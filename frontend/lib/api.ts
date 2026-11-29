// Tiny typed API client. Only the PUBLIC backend URL is known to the browser;
// API keys and the database stay on the backend.
import type {
  ApplicationOut, AppStatus, DecisionIn, JobIn, JobOut, Profile, ProfileOut, RunStarted, RunState, Stats,
} from "./types";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(message: string, public status: number) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, init);
  } catch {
    throw new ApiError("Cannot reach the HireMate backend. Is `uvicorn app.main:app` running on port 8000?", 0);
  }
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
  return (await res.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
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
