// One shared file with a TypeScript type for every API response.
// These mirror backend/app/api_models.py and backend/app/schemas.py.

export type AppStatus = "ready" | "applied" | "interview" | "rejected" | "offer";
export const APP_STATUSES: readonly AppStatus[] = ["ready", "applied", "interview", "rejected", "offer"];

export interface Experience {
  role: string;
  company: string;
  years: string | null;
  achievements: string[];
}

export interface Education {
  degree: string;
  institution: string;
  year: string | null;
}

export interface Project {
  name: string;
  description: string;
  technologies: string[];
  link: string | null;
}

export interface Profile {
  name: string | null;
  skills: string[];
  experience: Experience[];
  education: Education[];
  projects: Project[];
}

export interface ProfileOut extends Profile {
  id: string;
  updated_at: string | null;
}

export interface SkillEvidence {
  skill: string;
  evidence: string;
  how: "exact" | "semantic" | string;
  required: boolean;
}

export interface MatchResult {
  score: number;
  matched: SkillEvidence[];
  missing_required: string[];
  missing_nice: string[];
  tips: string[];
  formula: string;
}

export interface JobOut {
  id: string;
  title: string;
  company: string | null;
  location: string | null;
  required_skills: string[];
  nice_to_have_skills: string[];
  experience_needed: string | null;
  source_url: string | null;
  sources: string[];
  created_at: string;
  match: MatchResult | null;
  match_score: number | null;
}

export interface JobIn {
  text?: string;
  url?: string;
}

export interface RunStarted {
  thread_id: string;
}

export interface Review {
  approved: boolean;
  problems: string[];
  version: number;
}

export type RunStatus = "running" | "waiting_for_human" | "done" | "error" | "unknown";

/** One line in the live timeline (from SSE or from saved run history). */
export interface RunEvent {
  type: "started" | "node" | "waiting_for_human" | "done" | "error" | "state" | "end";
  node?: string;
  summary?: string;
  message?: string;
  status?: RunStatus;
  at?: string;
}

export interface RunState {
  thread_id: string;
  job_id: string | null;
  status: RunStatus;
  waiting_for_human: boolean;
  match: MatchResult | null;
  cover_letter: string | null;
  letter_version: number;
  review: Review | null;
  rewrite_count: number;
  feedback_left: number;
  application_id: string | null;
  error: string | null;
  events: RunEvent[];
}

export interface DecisionIn {
  action: "approve" | "edit" | "feedback";
  text?: string;
}

export interface ApplicationOut {
  id: string;
  thread_id: string | null;
  job_id: string;
  title: string | null;
  company: string | null;
  location: string | null;
  score: number | null;
  cover_letter: string;
  edited_by_human: boolean;
  status: AppStatus;
  created_at: string;
  updated_at: string;
}

export interface Stats {
  has_profile: boolean;
  profile_name: string | null;
  skills_count: number;
  jobs_count: number;
  applications_by_status: Partial<Record<AppStatus, number>>;
  average_match_score: number | null;
}

// ---------- login (backend/app/auth.py) ----------
export interface UserOut {
  id: string;
  email: string;
  created_at: string;
}

export interface Credentials {
  email: string;
  password: string;
}

// ---------- Gmail connection (backend/app/gmail_oauth.py) ----------
export interface GmailStatus {
  configured: boolean;
  connected: boolean;
  email: string | null;
  connected_at: string | null;
  needs_reconnect: boolean;
}

export interface DisconnectOut {
  was_connected: boolean;
  revoked_at_google: boolean;
}

// ---------- Gmail suggestions (backend/app/api_models.py) ----------
export interface SuggestionEmail {
  date: string;
  sender_address: string;
  sender_domain: string;
  subject: string;
  snippet: string;
}

export interface Suggestion {
  id: string;
  application_id: string;
  company: string | null;
  title: string | null;
  from_status: AppStatus;
  to_status: AppStatus;
  category: "interview" | "assessment" | "rejection" | "offer";
  confidence: number;
  evidence: string;
  suspicious: boolean;
  email: SuggestionEmail;
  state: "pending" | "accepted" | "dismissed";
  created_at: string;
}

export interface CheckReport {
  searched: number;
  new: number;
  suggestions: number;
  no_match: number;
  not_suggested: number;
  failed: number;
  tracked_applications: number;
}
