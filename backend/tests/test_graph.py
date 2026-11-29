"""End-to-end graph tests with fake models: no network, no Mongo (InMemorySaver)."""
from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.supervisor import MAX_REWRITES, allowed_steps
from app.graph import Deps, build_graph
from app.runner import AgentRunner
from app.schemas import Review, Route
from tests.fakes import FakeEmbedder

PROFILE = {"name": "Asha Roy", "skills": ["Python", "FastAPI"],
           "resume_text": "Asha Roy. Skills: Python, FastAPI. Built an API for 200 users."}
JOB = {"title": "Backend Dev", "company": "Acme", "required_skills": ["Python", "FastAPI"],
       "raw_text": "Backend Dev at Acme. Python, FastAPI."}
GOOD = ("Dear Hiring Manager,\nI am applying for the Backend Dev role at Acme. I use Python and FastAPI "
        "and built an API for 200 users. I would love to bring this to your team.\nAsha Roy")


class Scripted:
    """Structured fake: returns the next answer for each schema type, in order."""

    def __init__(self, answers):
        self.answers = answers  # {SchemaClass: [answer, answer, ...]}

    def with_structured_output(self, schema):
        def run(_):
            queue = self.answers.get(schema, [])
            return queue.pop(0) if len(queue) > 1 else (queue[0] if queue else schema())
        return RunnableLambda(run)


def writer(*letters):
    out = list(letters)
    calls = []

    def run(messages):
        calls.append(messages[-1].content)
        return AIMessage(out.pop(0) if len(out) > 1 else out[0])
    r = RunnableLambda(run)
    r.calls = calls
    return r


def make(answers, letters, saved):
    from app.schemas import MatchJudgement
    answers.setdefault(MatchJudgement, [MatchJudgement(tips=["a", "b", "c"])])
    answers.setdefault(Route, [Route(next="writer", reason="fix it")])
    w = writer(*letters)
    deps = Deps(save_application=lambda a: saved.append(a) or "app1",
                models=[Scripted(answers)], writer_llm=w, embedder=FakeEmbedder())
    return AgentRunner(build_graph(deps, InMemorySaver())), w


def nodes(events):
    return [e["node"] for e in events if e["type"] == "node" and e["node"] != "supervisor"]


def test_happy_path_pauses_for_human_then_saves():
    saved = []
    runner, _ = make({Review: [Review(approved=True)]}, [GOOD], saved)
    events = list(runner.start("t1", "job1", PROFILE, JOB))
    assert nodes(events) == ["matcher", "writer", "reviewer"]
    assert events[-1]["type"] == "waiting_for_human"
    assert saved == []                                  # nothing saved before approval
    events = list(runner.resume("t1", {"action": "approve"}))
    assert nodes(events) == ["human", "tracker"]
    assert events[-1]["type"] == "done" and events[-1]["application_id"] == "app1"
    assert saved[0]["status"] == "ready" and saved[0]["cover_letter"] == GOOD


def test_rewrite_limit_is_enforced_by_code():
    saved = []
    bad = Review(approved=False, problems=["invented claim"])
    # supervisor LLM always wants another rewrite; reviewer always rejects
    runner, w = make({Review: [bad], Route: [Route(next="writer")]}, [GOOD], saved)
    events = list(runner.start("t2", "job1", PROFILE, JOB))
    assert nodes(events).count("writer") == 1 + MAX_REWRITES   # first draft + 2 rewrites
    assert events[-1]["type"] == "waiting_for_human"
    assert "invented claim" in w.calls[-1]                     # problems sent to the writer


def test_supervisor_cannot_skip_to_finish():
    # LLM proposes "finish" while a rewrite/human choice is open -> blocked
    saved = []
    bad = Review(approved=False, problems=["x"])
    runner, _ = make({Review: [bad], Route: [Route(next="finish")]}, [GOOD], saved)
    events = list(runner.start("t3", "job1", PROFILE, JOB))
    assert events[-1]["type"] == "waiting_for_human" and saved == []


def test_feedback_goes_back_to_writer_then_edit_saves():
    saved = []
    runner, w = make({Review: [Review(approved=True)]}, [GOOD, GOOD.replace("I would love", "I would really love")], saved)
    list(runner.start("t4", "job1", PROFILE, JOB))
    events = list(runner.resume("t4", {"action": "feedback", "text": "Make it shorter"}))
    assert nodes(events) == ["human", "writer", "reviewer"]
    assert "Make it shorter" in w.calls[-1]
    assert events[-1]["feedback_left"] == 2
    list(runner.resume("t4", {"action": "edit", "text": "My own final letter text"}))
    assert saved[0]["cover_letter"] == "My own final letter text" and saved[0]["edited_by_human"]


def test_resume_when_not_waiting_is_rejected():
    runner, _ = make({Review: [Review(approved=True)]}, [GOOD], [])
    events = list(runner.resume("unknown", {"action": "approve"}))
    assert events[0]["type"] == "error"


def test_allowed_steps_locks():
    assert allowed_steps({}) == ["matcher"]                                  # no letter without match
    assert allowed_steps({"match": {"score": 1}}) == ["writer"]
    s = {"match": {}, "cover_letter": "x", "letter_version": 1, "review": None}
    assert allowed_steps(s) == ["reviewer"]                                  # no human before review
    s["review"] = {"approved": False, "version": 1}
    s["rewrite_count"] = MAX_REWRITES
    assert allowed_steps(s) == ["human"]
    assert allowed_steps({"steps": 999}) == ["finish"]


def test_invented_number_in_rewrite_is_caught():
    """Reviewer LLM approves, but the code lock finds a number that is not in the resume."""
    saved = []
    runner, _ = make({Review: [Review(approved=True)]}, [GOOD.replace("200 users", "5000 users")], saved)
    events = list(runner.start("t5", "job1", PROFILE, JOB))
    assert events[-1]["type"] == "waiting_for_human"
    assert any("5000" in p for p in events[-1]["review"]["problems"])


def test_writer_empty_answer_raises_friendly_error():
    import pytest
    from app.agents.writer import write_letter
    from app.llm import AllModelsFailed
    with pytest.raises(AllModelsFailed, match="empty"):
        write_letter(PROFILE, JOB, {"matched": []}, llm=writer(""))


def test_longest_legit_run_still_reaches_human_and_saves():
    """Issue: with MAX_STEPS=20, max rewrites + a 2nd feedback round ended the run without saving.
    Worst case (no saved match, reviewer always rejects, supervisor always wants a rewrite,
    every feedback round used) must still reach the human every time and save on approval."""
    from app.agents.supervisor import MAX_HUMAN_FEEDBACK
    saved = []
    bad = Review(approved=False, problems=["x"])
    runner, _ = make({Review: [bad], Route: [Route(next="writer")]}, [GOOD], saved)
    events = list(runner.start("t6", "job1", PROFILE, JOB))       # JOB has no match: matcher runs
    assert events[-1]["type"] == "waiting_for_human"
    for i in range(MAX_HUMAN_FEEDBACK):
        events = list(runner.resume("t6", {"action": "feedback", "text": f"change {i}"}))
        assert events[-1]["type"] == "waiting_for_human"
        assert nodes(events).count("writer") == 1 + MAX_REWRITES
    assert events[-1]["feedback_left"] == 0
    events = list(runner.resume("t6", {"action": "approve"}))
    assert events[-1]["type"] == "done" and len(saved) == 1


def test_refused_decision_goes_back_to_human_not_writer():
    """Issue: a refused decision (empty edit / feedback limit) went to the supervisor, which
    could pick 'writer' when the review was rejected and rewrites were left."""
    saved = []
    bad = Review(approved=False, problems=["x"])
    # supervisor LLM shows the human first, and afterwards would always choose "writer"
    runner, w = make({Review: [bad], Route: [Route(next="human"), Route(next="writer")]}, [GOOD], saved)
    events = list(runner.start("t7", "job1", PROFILE, JOB))
    assert events[-1]["type"] == "waiting_for_human" and events[-1]["rewrite_count"] == 0
    writer_calls = len(w.calls)
    events = list(runner.resume("t7", {"action": "edit", "text": "   "}))   # refused: empty edit
    assert nodes(events) == ["human"]
    assert events[-1]["type"] == "waiting_for_human"
    assert len(w.calls) == writer_calls                                      # writer never ran
    events = list(runner.resume("t7", {"action": "approve"}))               # a valid decision works
    assert events[-1]["type"] == "done" and saved


def test_step_limit_hands_letter_to_human():
    from app.agents.supervisor import MAX_STEPS, feedback_left
    s = {"steps": MAX_STEPS, "match": {}, "cover_letter": "x", "letter_version": 1,
         "review": {"approved": False, "version": 1}, "rewrite_count": 0}
    assert allowed_steps(s) == ["human"]                  # not "finish": never a silent stop
    assert feedback_left(s) == 0                          # only approve / edit at the limit
    assert allowed_steps({**s, "approved": True}) == ["tracker"]   # approval still saves
    assert allowed_steps({"match": {}, "cover_letter": "x", "needs_human": True,
                          "review": {"approved": False, "version": 0}}) == ["human"]
