import json
import uuid

import httpx
import pytest

from ggskills.finder.agent import GeminiFinder
from ggskills.finder.index import Candidate
from ggskills.finder.score import fit_score


def candidate(name: str, description: str = "") -> Candidate:
    return Candidate(
        id=uuid.uuid4(),
        name=name,
        repo="acme/skills",
        license="MIT",
        category="Design",
        description=description or f"The {name} skill",
        stars=3,
        source_url=f"https://github.com/acme/skills/tree/x/{name}",
        score=0.5,
    )


class FakeIndex:
    def __init__(self, results: list[Candidate], close: dict[str, float] | None = None) -> None:
        self.results = results
        self.queries: list[str] = []
        # how close each skill (by name) is to the task; 0.7 if not given
        self.close = close or {}
        self.closeness_asked: list[str] = []

    async def closeness(self, query: str, ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
        self.closeness_asked.append(query)
        return {c.id: self.close.get(c.name, 0.7) for c in self.results if c.id in ids}

    async def search(self, query: str, k: int = 8) -> list[Candidate]:
        self.queries.append(query)
        return self.results[:k]


def call(name: str, args: dict) -> dict:
    return {"functionCall": {"name": name, "args": args}, "thoughtSignature": "sig"}


def reply(*parts: dict, prompt: int = 100, cached: int = 0, out: int = 10, thoughts: int = 5) -> dict:
    return {
        "candidates": [{"content": {"role": "model", "parts": list(parts)}}],
        "usageMetadata": {
            "promptTokenCount": prompt,
            "cachedContentTokenCount": cached,
            "candidatesTokenCount": out,
            "thoughtsTokenCount": thoughts,
        },
    }


def gemini(*replies: dict | int) -> tuple[httpx.AsyncClient, list[dict]]:
    """A fake Gemini that gives `replies` in turn (an int is an HTTP error status), recording each request body."""
    seen: list[dict] = []
    queue = list(replies)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["x-goog-api-key"] == "k"
        assert request.url.path == "/v1beta/models/gemini-test:generateContent"
        seen.append(json.loads(request.content))
        r = queue.pop(0)
        return httpx.Response(r) if isinstance(r, int) else httpx.Response(200, json=r)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_agent_searches_then_recommends_with_reasons():
    deck, notes, other = candidate("slide-deck"), candidate("speaker-notes"), candidate("pdf-tools")
    index = FakeIndex([deck, notes, other])
    client, seen = gemini(
        reply(call("search_skills", {"query": "presentation slides"})),
        reply(
            call(
                "recommend",
                {
                    "picks": [
                        {"ref": "s1", "reason": "Builds decks from an outline."},
                        {"ref": "s9", "reason": "Not a skill it saw."},
                        {"ref": "s2", "reason": "Writes the talk track."},
                        {"ref": "s1", "reason": "A repeat."},
                    ]
                },
            ),
            cached=40,
        ),
    )
    finder = GeminiFinder(client, api_key="k", model="gemini-test", index=index)
    result = await finder.find("Make a pitch deck for my startup")

    assert [(p.skill.name, p.reason) for p in result.picks] == [
        ("slide-deck", "Builds decks from an outline."),
        ("speaker-notes", "Writes the talk track."),
    ]
    assert index.queries == ["presentation slides"]
    assert result.model == "gemini-test"
    assert (result.input_tokens, result.cache_read_tokens, result.output_tokens) == (160, 40, 30)
    # the task goes in as data, and the model's own turn (with its thought signature) is sent back as it was
    assert "<task>\nMake a pitch deck for my startup\n</task>" in seen[0]["contents"][0]["parts"][0]["text"]
    assert seen[1]["contents"][1]["parts"][0]["thoughtSignature"] == "sig"
    assert seen[1]["contents"][2]["parts"][0]["functionResponse"]["name"] == "search_skills"


async def test_agent_must_recommend_after_its_last_search():
    index = FakeIndex([candidate("a")])
    searches = [reply(call("search_skills", {"query": f"q{i}"})) for i in range(4)]
    client, seen = gemini(*searches, reply(call("recommend", {"picks": [{"ref": "s1", "reason": "Fits."}]})))
    result = await GeminiFinder(client, api_key="k", model="gemini-test", index=index).find("task")
    assert [p.skill.name for p in result.picks] == ["a"]
    assert len(index.queries) == 4
    assert seen[-1]["toolConfig"]["functionCallingConfig"]["allowedFunctionNames"] == ["recommend"]


async def test_agent_falls_back_to_plain_search_when_the_model_fails():
    a, b, c, d = (candidate(n) for n in "abcd")
    index = FakeIndex([a, b, c, d])
    client, _ = gemini(500)
    result = await GeminiFinder(client, api_key="k", model="gemini-test", index=index).find("my task")
    assert [(p.skill.name, p.reason) for p in result.picks] == [("a", ""), ("b", ""), ("c", "")]
    assert index.queries == ["my task"]
    assert result.model == "gemini-test"  # the failed call is still counted, at zero tokens


@pytest.mark.parametrize("bad", [reply({"text": "I think slide-deck"}), {"candidates": []}])
async def test_agent_falls_back_when_the_model_answers_without_the_tools(bad):
    index = FakeIndex([candidate("a")])
    client, _ = gemini(bad)
    result = await GeminiFinder(client, api_key="k", model="gemini-test", index=index).find("task")
    assert [(p.skill.name, p.reason) for p in result.picks] == [("a", "")]


async def test_picks_get_a_fit_score_against_the_task_and_are_sorted_by_it():
    deck, notes = candidate("slide-deck"), candidate("speaker-notes")
    index = FakeIndex([deck, notes], close={"slide-deck": 0.58, "speaker-notes": 0.79})
    client, _ = gemini(
        reply(call("search_skills", {"query": "slides"})),
        reply(call("recommend", {"picks": [{"ref": "s1", "reason": "A."}, {"ref": "s2", "reason": "B."}]})),
    )
    result = await GeminiFinder(client, api_key="k", model="gemini-test", index=index).find("Make a pitch deck")
    # closeness is measured against the visitor's own task, not the model's search words
    assert index.closeness_asked == ["Make a pitch deck"]
    assert [(p.skill.name, p.score) for p in result.picks] == [
        ("speaker-notes", fit_score(0.79, 1, 3)),
        ("slide-deck", fit_score(0.58, 0, 3)),
    ]


def test_fit_score_is_out_of_ten():
    assert fit_score(0.80, 0, 10_000) == 10.0
    assert fit_score(0.40, 2, 0) == 1.5  # unrelated, third pick, no stars: only the place counts
    assert fit_score(0.6, 0, 9) == 4.1  # weak match, first pick, 9 stars
    assert fit_score(0.7, 0, 50) > fit_score(0.7, 1, 50) > fit_score(0.7, 2, 50)
    assert fit_score(0.7, 5, 50) == fit_score(0.7, 2, 50)
