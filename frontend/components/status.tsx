// One label + colour per application status, shared by the dashboard chart and the board.
import type { AppStatus } from "@/lib/types";

export const STATUS: Record<AppStatus, { label: string; dot: string; bar: string; tone: "info" | "accent" | "warning" | "danger" | "success" }> = {
  ready: { label: "Ready to apply", dot: "bg-info", bar: "border-t-info", tone: "info" },
  applied: { label: "Applied", dot: "bg-accent", bar: "border-t-accent", tone: "accent" },
  interview: { label: "Interview", dot: "bg-warning", bar: "border-t-warning", tone: "warning" },
  rejected: { label: "Rejected", dot: "bg-danger", bar: "border-t-danger", tone: "danger" },
  offer: { label: "Offer", dot: "bg-success", bar: "border-t-success", tone: "success" },
};

/** "29 Nov", or "29 Nov 2025" for another year. */
export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short", ...(sameYear ? {} : { year: "numeric" }) });
}

/** "just now", "5 min ago", "3 h ago", "2 days ago", then a date. */
export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  if (s < 7 * 86400) return `${Math.floor(s / 86400)} day${s < 2 * 86400 ? "" : "s"} ago`;
  return shortDate(iso);
}
