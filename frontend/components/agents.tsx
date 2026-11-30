// One colour + icon per agent, used everywhere (timeline, legends, badges).
// Class names are written out in full so Tailwind can find them.
import { Network, PenLine, ScanSearch, ShieldCheck, SquareKanban, UserCheck, Workflow, type LucideIcon } from "lucide-react";

export type AgentKey = "supervisor" | "matcher" | "writer" | "reviewer" | "human" | "tracker";

export const AGENTS: Record<AgentKey, {
  label: string; role: string; Icon: LucideIcon;
  text: string; bg: string; soft: string; ring: string;
}> = {
  supervisor: { label: "Supervisor", role: "Routes the work", Icon: Network,
    text: "text-agent-supervisor", bg: "bg-agent-supervisor", soft: "bg-agent-supervisor/12", ring: "ring-agent-supervisor/30" },
  matcher: { label: "Matcher", role: "RAG match + score", Icon: ScanSearch,
    text: "text-agent-matcher", bg: "bg-agent-matcher", soft: "bg-agent-matcher/12", ring: "ring-agent-matcher/30" },
  writer: { label: "Writer", role: "Drafts the letter", Icon: PenLine,
    text: "text-agent-writer", bg: "bg-agent-writer", soft: "bg-agent-writer/12", ring: "ring-agent-writer/30" },
  reviewer: { label: "Reviewer", role: "Fact-checks", Icon: ShieldCheck,
    text: "text-agent-reviewer", bg: "bg-agent-reviewer", soft: "bg-agent-reviewer/12", ring: "ring-agent-reviewer/30" },
  human: { label: "You", role: "Approve, edit or feedback", Icon: UserCheck,
    text: "text-agent-human", bg: "bg-agent-human", soft: "bg-agent-human/12", ring: "ring-agent-human/30" },
  tracker: { label: "Tracker", role: "Saves the application", Icon: SquareKanban,
    text: "text-agent-tracker", bg: "bg-agent-tracker", soft: "bg-agent-tracker/12", ring: "ring-agent-tracker/30" },
};

const FALLBACK = { label: "Step", role: "", Icon: Workflow as LucideIcon,
  text: "text-fg-subtle", bg: "bg-fg-subtle", soft: "bg-surface-3", ring: "ring-border" };

export function agentOf(node: string | undefined) {
  return (node && node in AGENTS ? AGENTS[node as AgentKey] : FALLBACK);
}

/** Round icon in the agent's colour. */
export function AgentIcon({ node, size = "md" }: { node: string | undefined; size?: "sm" | "md" }) {
  const a = agentOf(node);
  return (
    <span className={`inline-flex shrink-0 items-center justify-center rounded-full ring-1 ${a.soft} ${a.text} ${a.ring} ${size === "sm" ? "h-6 w-6" : "h-8 w-8"}`}>
      <a.Icon className={size === "sm" ? "h-3.5 w-3.5" : "h-4 w-4"} aria-hidden />
    </span>
  );
}

/** Icon in the agent colour + label in normal text colour (keeps text contrast AA). */
export function AgentBadge({ node }: { node: string | undefined }) {
  const a = agentOf(node);
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-surface px-2 py-0.5 text-caption font-medium text-fg">
      <span className={`h-2 w-2 rounded-full ${a.bg}`} aria-hidden />
      {a.label}
    </span>
  );
}
