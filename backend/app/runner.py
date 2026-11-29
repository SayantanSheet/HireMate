"""Runs the graph and turns LangGraph output into simple events (used by CLI and API).

event examples:
  {"type": "node", "node": "supervisor", "summary": "next: writer - Match ready; writing the letter."}
  {"type": "waiting_for_human", ...}   {"type": "done", ...}   {"type": "error", "message": ...}
"""
from __future__ import annotations

from typing import Any, Iterator

from langgraph.types import Command

from app.agents.supervisor import feedback_left
from app.llm import AllModelsFailed
from app.logging_setup import get_logger

log = get_logger(__name__)


def _summary(node: str, update: dict[str, Any]) -> str:
    if node == "supervisor":
        return f"next: {update.get('next')} - {update.get('reason', '')}"
    if node == "matcher":
        m = update.get("match") or {}
        return f"score {m.get('score')}/100, {len(m.get('matched', []))} matched, {len(m.get('missing_required', []))} required missing"
    if node == "writer":
        return f"draft v{update.get('letter_version')} ({len((update.get('cover_letter') or '').split())} words)"
    if node == "reviewer":
        r = update.get("review") or {}
        return "approved" if r.get("approved") else f"{len(r.get('problems', []))} problem(s) found"
    if node == "human":
        if update.get("approved"):
            return "you approved" + (" (edited)" if update.get("edited_by_human") else "")
        return "feedback received" if update.get("feedback_pending") else update.get("reason", "")
    if node == "tracker":
        return f"application saved ({update.get('application_id')})"
    return ""


class AgentRunner:
    def __init__(self, graph) -> None:
        self.graph = graph

    @staticmethod
    def config(thread_id: str) -> dict:
        return {"configurable": {"thread_id": thread_id}}

    def start(self, thread_id: str, job_id: str, profile: dict, job: dict) -> Iterator[dict]:
        initial = {"job_id": job_id, "profile": profile, "job": job,
                   "match": job.get("match"),   # reuse a saved match: no need to recompute
                   "letter_version": 0, "rewrite_count": 0, "human_rounds": 0, "steps": 0}
        yield from self._run(thread_id, initial)

    def resume(self, thread_id: str, decision: dict) -> Iterator[dict]:
        if not self.status(thread_id)["waiting_for_human"]:
            yield {"type": "error", "message": "This run is not waiting for a decision."}
            return
        yield from self._run(thread_id, Command(resume=decision))

    def retry(self, thread_id: str) -> Iterator[dict]:
        """After an error (e.g. rate limit), continue from the last checkpoint."""
        yield from self._run(thread_id, None)

    def _run(self, thread_id: str, inp) -> Iterator[dict]:
        cfg = self.config(thread_id)
        try:
            for chunk in self.graph.stream(inp, cfg, stream_mode="updates"):
                for node, update in chunk.items():
                    if node == "__interrupt__":
                        continue
                    yield {"type": "node", "node": node, "summary": _summary(node, update or {})}
        except AllModelsFailed as e:
            yield {"type": "error", "message": str(e)}
            return
        except Exception as e:  # unexpected: log type only (no private data), tell the user
            log.exception("Graph run failed")
            yield {"type": "error", "message": f"Unexpected error ({type(e).__name__}). You can retry."}
            return
        st = self.status(thread_id)
        yield {"type": "waiting_for_human" if st["waiting_for_human"] else "done", **st}

    def status(self, thread_id: str) -> dict:
        snap = self.graph.get_state(self.config(thread_id))
        v = snap.values or {}
        waiting = any(t.interrupts for t in snap.tasks)
        return {
            "thread_id": thread_id,
            "exists": bool(v),
            "waiting_for_human": waiting,
            "finished": bool(v) and not snap.next,
            "job_id": v.get("job_id"),
            "match": v.get("match"),
            "cover_letter": v.get("cover_letter"),
            "letter_version": v.get("letter_version", 0),
            "review": v.get("review"),
            "rewrite_count": v.get("rewrite_count", 0),
            "feedback_left": feedback_left(v),
            "application_id": v.get("application_id"),
            "next": list(snap.next),
        }
