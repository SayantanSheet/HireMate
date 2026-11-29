"""The HireMate agent graph (LangGraph, supervisor pattern).

        START -> supervisor --(state["next"])--> matcher | writer | reviewer | human | tracker | END
                     ^                              |        |         |         |        |
                     +------------------------------+--------+---------+---------+--------+

Every worker reports back to the supervisor. `human` calls interrupt(): the graph PAUSES,
the checkpointer (MongoDB) saves the state, and later Command(resume=decision) continues.
The Resume Parser and Job Analyzer run earlier (on upload), because their results are
reused by many runs; the graph receives the saved profile and job as input.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Sequence, TypedDict

from langchain_core.runnables import Runnable
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from app.agents import supervisor
from app.agents.matcher import match_profile_to_job
from app.agents.reviewer import review_letter
from app.agents.supervisor import MAX_HUMAN_FEEDBACK, feedback_left  # noqa: F401 (re-exported)
from app.agents.writer import write_letter
from app.rag import Embedder
from app.schemas import Decision


class HireState(TypedDict, total=False):
    job_id: str
    profile: dict
    job: dict
    match: Optional[dict]
    cover_letter: Optional[str]
    letter_version: int          # +1 on every new draft
    review: Optional[dict]       # {"approved", "problems", "version"}
    feedback: Optional[str]      # latest human feedback
    feedback_pending: bool
    rewrite_count: int           # automatic rewrites after reviewer rejection
    human_rounds: int
    steps: int                   # supervisor steps (loop guard)
    next: str
    reason: str
    approved: bool
    edited_by_human: bool
    needs_human: bool            # last human decision was refused -> supervisor must ask again
    application_id: Optional[str]


@dataclass
class Deps:
    """Everything the nodes need from outside. Tests pass fakes, the app passes real ones."""
    save_application: Callable[[dict], str]
    save_match: Callable[[str, dict], None] = lambda job_id, match: None
    models: Optional[Sequence[Any]] = None      # structured-output models (None = real Groq)
    writer_llm: Optional[Runnable] = None       # chat model for the writer (None = real Groq)
    embedder: Optional[Embedder] = None
    use_llm_supervisor: bool = True
    thread_id_of: Callable[[dict], str] = field(default=lambda config: config["configurable"]["thread_id"])


def build_graph(deps: Deps, checkpointer=None):
    def supervisor_node(state: HireState) -> dict:
        route = supervisor.decide(state, deps.models, deps.use_llm_supervisor)
        return {"next": route.next, "reason": route.reason, "steps": state.get("steps", 0) + 1}

    def matcher_node(state: HireState) -> dict:
        match = match_profile_to_job(state["profile"], state["job"], deps.models, deps.embedder).model_dump()
        deps.save_match(state["job_id"], match)
        return {"match": match}

    def writer_node(state: HireState) -> dict:
        review = state.get("review") or {}
        from_feedback = state.get("feedback_pending", False)
        is_rewrite = bool(state.get("cover_letter")) and not from_feedback
        letter = write_letter(
            state["profile"], state["job"], state["match"],
            problems=review.get("problems") if not review.get("approved") else None,
            feedback=state.get("feedback") if from_feedback else None,
            previous=state.get("cover_letter"),
            llm=deps.writer_llm,
        )
        return {
            "cover_letter": letter,
            "letter_version": state.get("letter_version", 0) + 1,
            "feedback_pending": False,
            # human feedback starts a fresh cycle; a reviewer-triggered rewrite counts toward the limit
            "rewrite_count": 0 if from_feedback else state.get("rewrite_count", 0) + int(is_rewrite),
        }

    def reviewer_node(state: HireState) -> dict:
        r = review_letter(state["cover_letter"], state["profile"], state["job"], state["match"], deps.models)
        return {"review": {**r.model_dump(), "version": state.get("letter_version", 0)}}

    def human_node(state: HireState) -> dict:
        # Everything before interrupt() re-runs when the graph resumes, so keep it side-effect free.
        raw = interrupt({
            "cover_letter": state.get("cover_letter"),
            "review": state.get("review"),
            "match_score": (state.get("match") or {}).get("score"),
            "feedback_left": feedback_left(state),
        })
        d = Decision.model_validate(raw if isinstance(raw, dict) else {"action": raw})
        # A refused decision sets needs_human, so the supervisor sends the run straight back
        # here (never to the writer). A valid decision clears it.
        if d.action == "approve":
            return {"approved": True, "needs_human": False}
        if d.action == "edit":
            if not (d.text or "").strip():
                return {"reason": "Edit needs the new letter text.", "needs_human": True}
            return {"cover_letter": d.text.strip(), "approved": True, "edited_by_human": True,
                    "needs_human": False}
        # feedback
        if feedback_left(state) <= 0 or not (d.text or "").strip():
            return {"reason": "Feedback limit reached (or empty feedback). Approve or edit the letter.",
                    "needs_human": True}
        return {"feedback": d.text.strip(), "feedback_pending": True, "needs_human": False,
                "human_rounds": state.get("human_rounds", 0) + 1}

    def tracker_node(state: HireState, config) -> dict:
        job, match = state["job"], state.get("match") or {}
        now = datetime.now(timezone.utc)
        app_id = deps.save_application({
            "thread_id": deps.thread_id_of(config),
            "job_id": state["job_id"],
            "title": job.get("title"), "company": job.get("company"), "location": job.get("location"),
            "score": match.get("score"),
            "cover_letter": state["cover_letter"],
            "edited_by_human": state.get("edited_by_human", False),
            "status": "ready",          # we NEVER submit; you apply yourself
            "created_at": now, "updated_at": now,
        })
        return {"application_id": app_id}

    g = StateGraph(HireState)
    g.add_node("supervisor", supervisor_node)
    g.add_node("matcher", matcher_node)
    g.add_node("writer", writer_node)
    g.add_node("reviewer", reviewer_node)
    g.add_node("human", human_node)
    g.add_node("tracker", tracker_node)
    g.add_edge(START, "supervisor")
    g.add_conditional_edges(
        "supervisor", lambda s: s["next"],
        {"matcher": "matcher", "writer": "writer", "reviewer": "reviewer",
         "human": "human", "tracker": "tracker", "finish": END},
    )
    for worker in ("matcher", "writer", "reviewer", "human", "tracker"):
        g.add_edge(worker, "supervisor")
    return g.compile(checkpointer=checkpointer)
