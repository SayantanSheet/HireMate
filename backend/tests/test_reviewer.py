from app.agents.reviewer import code_checks, review_letter
from app.schemas import Review

PROFILE = {"skills": ["Python"], "resume_text": "Python developer. Built tools for 30 users."}
JOB = {"title": "Dev", "company": "Acme", "raw_text": "Dev at Acme. Python, Kafka."}
MATCH = {"missing_required": ["Kafka"], "missing_nice": []}


def test_code_checks_catch_invented_number_link_and_missing_skill():
    letter = ("I built tools for 30 users and grew revenue 45%. See https://my.site. "
              "I have run Kafka in production. I am eager to learn Kafka too.")
    problems = code_checks(letter, PROFILE, JOB, MATCH)
    text = " ".join(problems)
    assert '"45"' in text and "https://my.site" in text
    assert sum("Kafka" in p for p in problems) == 1      # the "eager to learn" sentence is fine
    assert '"30"' not in text


def test_llm_approval_is_not_enough_if_code_finds_problems(fake_llm):
    r = review_letter("Revenue grew 99%.", PROFILE, JOB, MATCH, models=[fake_llm(Review(approved=True))])
    assert not r.approved and r.problems
