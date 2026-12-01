"""Shared test helpers.

- FakeStructuredLLM: stands in for ChatGroq. No network, no API key, no cost.
- test_db: a SEPARATE database 'hiremate_test' that is dropped after each test,
  so tests never touch your real 'hiremate' data. Uses Atlas from backend/.env
  (or TEST_MONGODB_URI); skipped if no MongoDB is configured/reachable.
"""
import pytest
from langchain_core.runnables import RunnableLambda
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError

from tests.mongo_util import SKIP_MSG, TIMEOUT_MS, check_test_db_name, mongo_test_uri


class FakeStructuredLLM:
    """Mimics the one method our code uses: .with_structured_output(schema).

    `reply` is either an object to return, or an Exception to raise.
    Every prompt it receives is stored in .calls so tests can inspect it.
    """

    def __init__(self, reply):
        self.reply = reply
        self.calls = []

    def with_structured_output(self, schema):
        def run(messages):
            self.calls.append(messages)
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply

        return RunnableLambda(run)


@pytest.fixture
def fake_llm():
    return FakeStructuredLLM


@pytest.fixture
async def test_db():
    uri = mongo_test_uri()
    if not uri:
        pytest.skip(SKIP_MSG)
    name = check_test_db_name("hiremate_test")
    client = AsyncMongoClient(uri, serverSelectionTimeoutMS=TIMEOUT_MS)
    try:
        await client.admin.command("ping")
    except PyMongoError:
        await client.close()
        pytest.skip(SKIP_MSG + " (could not connect)")
    await client.drop_database(name)  # start clean even if a previous run was interrupted
    db = client[name]
    yield db
    await client.drop_database(name)
    await client.close()
