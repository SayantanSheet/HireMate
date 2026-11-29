"""Model factory with fallbacks.

Free-tier Groq returns 429 (rate limit) or 503 (overloaded) often.
Instead of failing, we try the next model in the list:
    gpt-oss-120b  ->  gpt-oss-20b  ->  qwen3.8-27b
If ALL fail we raise AllModelsFailed with a friendly message.
"""
from __future__ import annotations

from typing import Any, Sequence, TypeVar

import groq
from langchain_core.exceptions import OutputParserException
from langchain_core.runnables import Runnable
from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.logging_setup import get_logger

log = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)

# Errors where "try another model" makes sense.
# 429 RateLimitError, 5xx InternalServerError (includes 503), network problems,
# 400 BadRequest (e.g. a model failed to produce valid tool/JSON output),
# 404 NotFound (model id removed).
# NOT AuthenticationError: a wrong key fails on every model, so retrying is pointless.
FALLBACK_ERRORS: tuple[type[Exception], ...] = (
    groq.RateLimitError,
    groq.InternalServerError,
    groq.APIConnectionError,  # also covers APITimeoutError
    groq.BadRequestError,
    groq.NotFoundError,
    OutputParserException,    # model answered, but not in the required shape
    ValidationError,          # shape was close, but a field is missing/wrong
)


class AllModelsFailed(RuntimeError):
    """Every model in the fallback chain failed. The message is safe to show to users."""


def make_chat_models(temperature: float = 0.0) -> list[Any]:
    """One ChatGroq per model id. max_retries=0 so we move to the next model fast."""
    from langchain_groq import ChatGroq  # imported here so tests never need it

    s = get_settings()
    return [
        ChatGroq(model=m, api_key=s.groq_api_key, temperature=temperature, max_retries=0, timeout=60)
        for m in s.groq_models
    ]


def make_chat_model(temperature: float = 0.0) -> Runnable:
    """Plain chat model (text in, text out) with fallbacks. Used by the Writer later."""
    first, *rest = make_chat_models(temperature)
    return first.with_fallbacks(rest, exceptions_to_handle=FALLBACK_ERRORS)


def structured(schema: type[T], models: Sequence[Any] | None = None) -> Runnable:
    """Runnable that returns an instance of `schema`.

    Important detail: we call with_structured_output on EACH model first and
    then chain the fallbacks. (Calling it on a RunnableWithFallbacks does not work.)
    `models` lets tests inject fake models (dependency injection).
    """
    models = list(models) if models is not None else make_chat_models()
    if not models:
        raise ValueError("No models configured")
    chains = [m.with_structured_output(schema) for m in models]
    first, *rest = chains
    return first.with_fallbacks(rest, exceptions_to_handle=FALLBACK_ERRORS) if rest else first


def invoke_structured(schema: type[T], messages: list, models: Sequence[Any] | None = None) -> T:
    """Call the chain and turn low-level errors into one friendly error."""
    try:
        result = structured(schema, models).invoke(messages)
    except groq.AuthenticationError as e:
        raise AllModelsFailed("Groq rejected the API key. Check GROQ_API_KEY in backend/.env.") from e
    except FALLBACK_ERRORS as e:
        log.warning("All models failed (%s)", type(e).__name__)
        if isinstance(e, (OutputParserException, ValidationError)):
            raise AllModelsFailed("The AI models gave an answer in the wrong format. Please try again.") from e
        raise AllModelsFailed(
            "All AI models are busy or rate-limited right now. Please wait a minute and try again."
        ) from e
    if result is None:  # some models return nothing when they cannot fill the schema
        raise AllModelsFailed("The AI model returned no structured answer. Please try again.")
    if not isinstance(result, schema):
        result = schema.model_validate(result)
    return result
