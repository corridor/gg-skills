from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import ValidationError

from ggskills.config import Settings
from ggskills.moderation import (
    AllowAllModerator,
    ClaudeModerator,
    ModerationResult,
    ModerationUnavailable,
    ModerationVerdict,
    make_moderator,
)


class FakeMessages:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.kwargs: dict = {}

    async def parse(self, **kwargs):
        self.kwargs = kwargs
        if self.error is not None:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, response=None, error: Exception | None = None) -> None:
        self.messages = FakeMessages(response, error)


def moderator(client: FakeClient) -> ClaudeModerator:
    return ClaudeModerator(client)  # ty: ignore[invalid-argument-type]


async def test_refusal_is_not_allowed():
    client = FakeClient(SimpleNamespace(stop_reason="refusal", parsed_output=None))
    result = await moderator(client).check("Build a landing page")
    assert result.allowed is False
    assert result.reason


async def test_missing_verdict_is_not_allowed():
    client = FakeClient(SimpleNamespace(stop_reason="max_tokens", parsed_output=None))
    assert (await moderator(client).check("Build a landing page")).allowed is False


async def test_verdict_is_passed_through():
    verdict = ModerationVerdict(allowed=False, reason="Asks for a keylogger.")
    client = FakeClient(SimpleNamespace(stop_reason="end_turn", parsed_output=verdict))
    assert await moderator(client).check("write a keylogger") == ModerationResult(False, "Asks for a keylogger.")

    kwargs = client.messages.kwargs
    assert kwargs["model"] == "claude-opus-5-5"
    assert kwargs["max_tokens"] == 1024
    assert kwargs["output_format"] is ModerationVerdict
    assert set(kwargs) == {"model", "max_tokens", "messages", "output_format"}
    [message] = kwargs["messages"]
    assert message["role"] == "user"
    assert "write a keylogger" in message["content"]


def _validation_error() -> ValidationError:
    try:
        ModerationVerdict.model_validate({"allowed": "perhaps"})
    except ValidationError as exc:
        return exc
    raise AssertionError("expected a ValidationError")


@pytest.mark.parametrize(
    "error",
    [
        anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")),
        ValueError("bad output"),
        _validation_error(),
    ],
)
async def test_errors_fail_closed(error):
    with pytest.raises(ModerationUnavailable):
        await moderator(FakeClient(error=error)).check("Build a landing page")


async def test_allow_all():
    assert (await AllowAllModerator().check("anything")).allowed is True


def test_make_moderator_bounds_the_client():
    settings = Settings(database_url="x", secret_key="k" * 32, anthropic_api_key="sk-ant-test")
    made = make_moderator(settings)
    assert isinstance(made, ClaudeModerator)
    # a slow or retrying moderation call holds up the visitor's request, so both are bounded
    assert made.client.timeout == 30
    assert made.client.max_retries == 1
    assert made.client.api_key == "sk-ant-test"


def test_make_moderator_without_key_allows_all():
    settings = Settings(database_url="x", secret_key="k" * 32, anthropic_api_key="")
    assert isinstance(make_moderator(settings), AllowAllModerator)
