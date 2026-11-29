import groq
import httpx
import pytest

from app.llm import AllModelsFailed, invoke_structured
from app.schemas import Job


def groq_error(cls, status):
    """Build a real groq exception like the API would raise (e.g. 429)."""
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return cls("simulated", response=httpx.Response(status, request=req), body=None)


def test_falls_back_to_next_model_on_429(fake_llm):
    busy = fake_llm(groq_error(groq.RateLimitError, 429))
    ok = fake_llm(Job(title="Backend Engineer"))
    result = invoke_structured(Job, ["hi"], models=[busy, ok])
    assert result.title == "Backend Engineer"
    assert len(busy.calls) == 1 and len(ok.calls) == 1  # first tried, then second


def test_falls_back_on_503(fake_llm):
    down = fake_llm(groq_error(groq.InternalServerError, 503))
    ok = fake_llm(Job(title="X"))
    assert invoke_structured(Job, ["hi"], models=[down, ok]).title == "X"


def test_all_models_fail_gives_friendly_error(fake_llm):
    models = [fake_llm(groq_error(groq.RateLimitError, 429)) for _ in range(3)]
    with pytest.raises(AllModelsFailed, match="busy or rate-limited"):
        invoke_structured(Job, ["hi"], models=models)


def test_bad_api_key_is_not_retried(fake_llm):
    bad = fake_llm(groq_error(groq.AuthenticationError, 401))
    second = fake_llm(Job(title="X"))
    with pytest.raises(AllModelsFailed, match="API key"):
        invoke_structured(Job, ["hi"], models=[bad, second])
    assert second.calls == []  # we did not waste a call on the second model


def test_malformed_output_falls_back(fake_llm):
    from langchain_core.exceptions import OutputParserException
    broken = fake_llm(OutputParserException("not json"))
    ok = fake_llm(Job(title="X"))
    assert invoke_structured(Job, ["hi"], models=[broken, ok]).title == "X"
