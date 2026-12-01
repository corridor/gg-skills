from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import ValidationError

from ggskills.catalog.categorize import CATEGORIES, SkillMeta, categorize

TASKS = [
    "Build a landing page for a coffee shop",
    "Create a responsive pricing table component",
    "Make a dark mode toggle for a small site",
]


class FakeMessages:
    def __init__(self, response=None, error: Exception | None = None):
        self.response = response
        self.error = error
        self.kwargs: dict = {}

    async def parse(self, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, response=None, error: Exception | None = None):
        self.messages = FakeMessages(response, error)


async def test_categorize_returns_meta():
    meta = SkillMeta(category="Frontend", example_tasks=TASKS)
    client = FakeClient(SimpleNamespace(stop_reason="end_turn", parsed_output=meta))
    assert await categorize(client, "demo", "Builds UIs") == meta  # ty: ignore[invalid-argument-type]
    kwargs = client.messages.kwargs
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["max_tokens"] == 2048
    assert kwargs["output_format"] is SkillMeta
    assert "demo" in kwargs["messages"][0]["content"]


async def test_categorize_refusal_returns_none():
    client = FakeClient(SimpleNamespace(stop_reason="refusal", parsed_output=None))
    assert await categorize(client, "demo", "x") is None  # ty: ignore[invalid-argument-type]


async def test_categorize_api_error_returns_none():
    err = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))
    assert await categorize(FakeClient(error=err), "demo", "x") is None  # ty: ignore[invalid-argument-type]


def test_skillmeta_requires_three_tasks():
    with pytest.raises(ValidationError):
        SkillMeta(category="Frontend", example_tasks=TASKS[:2])


def test_skillmeta_task_length_and_category():
    with pytest.raises(ValidationError):
        SkillMeta(category="Frontend", example_tasks=["short", *TASKS[:2]])
    with pytest.raises(ValidationError):
        SkillMeta(category="Nope", example_tasks=TASKS)
    assert "Other" in CATEGORIES


async def test_categorize_invalid_model_output_returns_none():
    try:
        SkillMeta(category="Frontend", example_tasks=TASKS[:2])
    except ValidationError as exc:
        err = exc
    assert await categorize(FakeClient(error=err), "demo", "x") is None  # ty: ignore[invalid-argument-type]
