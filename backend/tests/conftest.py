"""Shared test helpers.

- FakeStructuredLLM: stands in for ChatGroq. No network, no API key, no cost.
- test_db: a SEPARATE database 'hiremate_test' that is dropped after each test,
  so tests never touch your real 'hiremate' data. Skipped if MongoDB is not running.
"""
import os

import pytest
from langchain_core.runnables import RunnableLambda
from pymongo import AsyncMongoClient
from pymongo.errors import PyMongoError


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
    uri = os.getenv("TEST_MONGODB_URI", "mongodb://localhost:27017")
    client = AsyncMongoClient(uri, serverSelectionTimeoutMS=1000)
    try:
        await client.admin.command("ping")
    except PyMongoError:
        await client.close()
        pytest.skip("MongoDB not running; start it with `docker start hiremate-mongo`")
    db = client["hiremate_test"]
    yield db
    await client.drop_database("hiremate_test")
    await client.close()
