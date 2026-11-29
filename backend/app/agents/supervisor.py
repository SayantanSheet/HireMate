"""Supervisor: decides the next step.

The LLM may *suggest* a step (structured output), but CODE decides which steps are allowed:
  - never write a letter without a match analysis
  - never finish without a reviewed letter (and the human's approval)
  - at most MAX_REWRITES automatic rewrites after the reviewer rejects a letter
  - at most MAX_HUMAN_FEEDBACK feedback rounds from the human
  - at most MAX_STEPS steps per run (safety net against loops)
  - once the letter is in front of the human, only the human's feedback can send it
    back to the writer (a refused decision goes back to the human)
If only one step is allowed, we do not even call the LLM (saves quota).
"""
from __future__ import annotations

from typing import Any, Sequence

from langchain_core.messages import HumanMessage, SystemMessage

from app.llm import AllModelsFailed, invoke_structured
from app.logging_setup import get_logger
from app.schemas import Route

log = get_logger(__name__)

MAX_REWRITES = 2
MAX_HUMAN_FEEDBACK = 3
# Longest legitimate run, counted in supervisor steps:
#   matcher 1 + (writer, reviewer) x (1 + MAX_REWRITES) + human 1          = 8
#   each feedback round: (writer, reviewer) x (1 + MAX_REWRITES) + human 1  = 7  (x3 = 21)
#   tracker 1 + finish 1                                                    = 2   -> 31
# MAX_STEPS sits above that, so it only ever catches real loops. If it is reached, the
# letter is handed to the human (never a silent stop without saving).
MAX_STEPS = 40


def feedback_left(state: dict[str, Any]) -> int:
    """Feedback rounds the human may still use (0 once the step budget is spent)."""
    if state.get("steps", 0) >= MAX_STEPS:
        return 0
    return max(0, MAX_HUMAN_FEEDBACK - state.get("human_rounds", 0))

SYSTEM_PROMPT = """You are the supervisor of a cover-letter team. Pick the next step from the
ALLOWED list only. 'writer' rewrites the letter to fix reviewer problems. 'human' shows the
letter to the candidate now (good when the remaining problems are minor). Answer briefly."""


def allowed_steps(state: dict[str, Any]) -> list[str]:
    """The code lock. First item = default choice."""
    if state.get("application_id"):
        return ["finish"]
    if state.get("approved"):
        return ["tracker"]
    if state.get("needs_human"):        # the human's last decision was refused: ask again
        return ["human"]
    if state.get("steps", 0) >= MAX_STEPS:
        # loop guard: stop automatic work. With a letter, the human decides (approve/edit);
        # without one there is nothing to show, so the run ends.
        return ["human"] if state.get("cover_letter") else ["finish"]
    if state.get("match") is None:
        return ["matcher"]
    if not state.get("cover_letter") or state.get("feedback_pending"):
        return ["writer"]
    review = state.get("review")
    if not review or review.get("version") != state.get("letter_version"):
        return ["reviewer"]
    if review.get("approved"):
        return ["human"]
    if state.get("rewrite_count", 0) < MAX_REWRITES:
        return ["writer", "human"]   # the only real choice the LLM gets
    return ["human"]                 # rewrite limit reached: let the human decide


def decide(state: dict[str, Any], models: Sequence[Any] | None = None, use_llm: bool = True) -> Route:
    allowed = allowed_steps(state)
    if len(allowed) == 1 or not use_llm:
        return Route(next=allowed[0], reason=_why(allowed[0], state))
    problems = (state.get("review") or {}).get("problems", [])
    msg = f"ALLOWED: {allowed}\nREWRITES SO FAR: {state.get('rewrite_count', 0)}\nREVIEWER PROBLEMS:\n- " + "\n- ".join(problems)
    try:
        route = invoke_structured(Route, [SystemMessage(SYSTEM_PROMPT), HumanMessage(msg)], models)
    except AllModelsFailed:
        return Route(next=allowed[0], reason="AI unavailable; using the default rule.")
    if route.next not in allowed:  # the model tried something forbidden -> code wins
        log.info("Supervisor suggestion %r blocked by lock; using %r", route.next, allowed[0])
        return Route(next=allowed[0], reason=f"Blocked '{route.next}' (not allowed now). {_why(allowed[0], state)}")
    return route


def _why(step: str, state: dict[str, Any]) -> str:
    return {
        "matcher": "No match analysis yet.",
        "writer": "Feedback from you to apply." if state.get("feedback_pending") else
                  ("Reviewer found problems; rewriting." if state.get("review") else "Match ready; writing the letter."),
        "reviewer": "New letter needs a fact-check.",
        "human": "Waiting for a valid decision from you." if state.get("needs_human")
                 else "Step limit reached; approve or edit the letter." if state.get("steps", 0) >= MAX_STEPS
                 else "Letter is ready for your approval." if (state.get("review") or {}).get("approved")
                 else "Rewrite limit reached; you decide.",
        "tracker": "You approved; saving the application.",
        "finish": "Done." if state.get("application_id") else "Step limit reached.",
    }[step]
