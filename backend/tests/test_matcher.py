import numpy as np
import pytest

from app.agents.matcher import compute_score, match_profile_to_job
from app.rag import chunk_text, contains_term, cosine_matrix
from app.schemas import MatchJudgement, SkillVerdict
from tests.fakes import FakeEmbedder

PROFILE = {
    "skills": ["Python", "FastAPI", "MongoDB"],
    "resume_text": "Skills: Python, FastAPI, MongoDB.\n"
                   "Built a REST API with FastAPI and Postgres database for 200 users.\n"
                   "Deployed services in containers on AWS.",
}
JOB = {"title": "Backend Dev", "required_skills": ["Python", "PostgreSQL", "Kafka"],
       "nice_to_have_skills": ["MongoDB", "Docker"]}


def test_chunk_overlap():
    words = " ".join(f"w{i}" for i in range(100))
    chunks = chunk_text(words, size=40, overlap=10)
    assert chunks[0].split()[-10:] == chunks[1].split()[:10]   # overlap kept
    assert chunks[-1].split()[-1] == "w99"                      # nothing lost


def test_cosine():
    m = cosine_matrix(np.array([[1.0, 0]]), np.array([[1.0, 0], [0, 1.0], [1.0, 1.0]]))
    assert np.allclose(m, [[1, 0, 2 ** -0.5]])


def test_contains_term_whole_word():
    assert contains_term("i use go and c++", "Go")
    assert contains_term("i use go and c++", "C++")
    assert not contains_term("worked at google", "go")


def test_score_formula():
    assert compute_score(3, 3, 2, 2) == 100
    assert compute_score(1, 2, 0, 0) == 50
    assert compute_score(0, 0, 0, 0) == 0
    assert compute_score(1, 2, 1, 2) == 50    # (2*1+1*1)/(2*2+1*2) = 3/6


def test_match_with_semantic_verification(fake_llm):
    llm = fake_llm(MatchJudgement(
        verdicts=[
            SkillVerdict(skill="PostgreSQL", supported=True,
                         evidence="Built a REST API with FastAPI and Postgres database"),
            # model claims Kafka with a quote that is NOT in the resume -> must be rejected
            SkillVerdict(skill="Kafka", supported=True, evidence="Ran Kafka clusters at scale"),
        ],
        tips=["Learn Kafka", "Highlight the FastAPI project", "Add Docker to a project", "extra tip"],
    ))
    # low threshold so the fake embedder produces candidates
    import app.agents.matcher as m
    old = m.SEMANTIC_MIN
    m.SEMANTIC_MIN = 0.0
    try:
        r = match_profile_to_job(PROFILE, JOB, models=[llm], embedder=FakeEmbedder())
    finally:
        m.SEMANTIC_MIN = old
    got = {e.skill: e.how for e in r.matched}
    assert got == {"Python": "exact", "MongoDB": "exact", "PostgreSQL": "semantic"}
    assert "Kafka" in r.missing_required and "Docker" in r.missing_nice
    # score from code: required 2/3, nice 1/2 -> (2*2+1*1)/(2*3+1*2) = 5/8 = 62.5 -> 62
    assert r.score == 62
    assert len(r.tips) == 3                      # code lock: exactly 3
    assert "Python" in r.matched[0].evidence     # evidence is real resume text


def test_llm_cannot_set_score_and_failure_falls_back(fake_llm):
    import groq, httpx
    err = groq.RateLimitError("x", response=httpx.Response(429, request=httpx.Request("POST", "http://x")), body=None)
    r = match_profile_to_job(PROFILE, JOB, models=[fake_llm(err)], embedder=FakeEmbedder())
    assert r.score == compute_score(1, 3, 1, 2)   # only exact matches count
    assert len(r.tips) == 3


def test_no_skills_in_job(fake_llm):
    r = match_profile_to_job(PROFILE, {"title": "x"}, models=[fake_llm(MatchJudgement())],
                             embedder=FakeEmbedder())
    assert r.score == 0 and r.matched == []


def test_safe_tips_blocks_claiming_missing_skills():
    from app.agents.matcher import safe_tips
    tips = ["Learn PostgreSQL and build a small API with it.",
            'Write "Experience with MySQL and PostgreSQL" in your skills.',
            "Add a bullet about your vector search work.",
            "Highlight your FastAPI project."]
    assert safe_tips(tips, ["PostgreSQL", "RAG / vector search"]) == [tips[0], tips[3]]
