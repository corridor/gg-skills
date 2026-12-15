import uuid
from typing import Any

import pytest

from ggskills.db.models import SkillVersion
from ggskills.scoring import score
from tests.api.helpers import api_settings, make_chat, make_skill, make_user

pytestmark = pytest.mark.docker


class AnyHttpsGitHub:
    def __eq__(self, other: object) -> bool:
        return isinstance(other, str) and other.startswith("https://github.com/")


async def test_options_hide_codex_without_models(make_api):
    async with make_api(settings=api_settings(codex_models=[])).client() as c:
        body = (await c.get("/api/options")).json()
    assert body["siwc_enabled"] is False
    assert body["harnesses"] == [
        {"id": "claude-code", "label": "Claude Code", "models": ["Sonnet 5.5", "Opus 5.5", "Haiku 5.5"]}
    ]
    async with make_api(settings=api_settings(codex_models=["gpt-5.5-codex"])).client() as c:
        body = (await c.get("/api/options")).json()
    assert [h["id"] for h in body["harnesses"]] == ["claude-code", "codex"]
    assert body["harnesses"][1] == {"id": "codex", "label": "Codex", "models": ["gpt-5.5-codex"]}


async def test_skills_search(make_api, db_session):
    tag = uuid.uuid4().hex[:8]
    front, _ = await make_skill(db_session, name=f"frontend-{tag}", repo=f"acme-{tag}/skills", installs=10)
    pdf, _ = await make_skill(db_session, name=f"pdf_{tag}", repo=f"docs-{tag}/tools", installs=5)
    await make_skill(db_session, name=f"draft-{tag}", version_status="pending")
    await make_skill(db_session, name=f"cand-{tag}", status="candidate")
    retired, _ = await make_skill(db_session, name=f"old-{tag}", version_status="retired")
    async with make_api().client() as c:

        async def names(**params) -> list[str]:
            r = await c.get("/api/skills", params=params)
            assert r.status_code == 200
            return [s["name"] for s in r.json()]

        assert await names(q=f"frontend-{tag}") == [front.name]
        assert await names(q=f"DOCS-{tag}") == [pdf.name]  # repo match, case-insensitive
        assert await names(q=tag) == [front.name, pdf.name]  # most installs first; unlisted or not live excluded
        assert await names(q=tag, limit=1) == [front.name]
        assert await names(q=f"pdf%{tag}") == []  # % is literal
        assert await names(q=f"pdf_{tag}") == [pdf.name]
        assert retired.name not in await names(q=tag)
        front.stars, pdf.stars = 50, 2000
        await db_session.flush()
        assert await names(q=tag, sort="stars") == [pdf.name, front.name]
        assert await names(q=tag, min_stars=1000) == [pdf.name]
        assert await names(q=tag, sort="name") == sorted([front.name, pdf.name])
        assert (await c.get("/api/skills", params={"sort": "random"})).status_code == 400
        assert (await c.get("/api/skills", params={"limit": 0})).status_code == 400

        body = (await c.get("/api/skills", params={"q": f"frontend-{tag}"})).json()
    assert body == [
        {
            "id": str(front.id),
            "name": front.name,
            "repo": front.repo,
            "license": "MIT",
            "category": "Frontend",
            "description": "Does a thing",
            "example_tasks": ["Build a landing page for a coffee shop"],
            "stars": front.stars,
            "source_url": AnyHttpsGitHub(),
        }
    ]


async def test_leaderboard_ranks_and_provisional(make_api, db_session):
    voter = await make_user(db_session)
    x, x_v1 = await make_skill(db_session)
    x_v2 = SkillVersion(skill_id=x.id, commit_sha="b" * 40, status="retired")
    db_session.add(x_v2)
    y, y_v = await make_skill(db_session)
    z, z_v = await make_skill(db_session)
    await db_session.flush()

    async def results(version, outcomes: list[str], **fields) -> None:
        values: dict[str, Any] = {"status": "voted", "counted": True, "result_source": "vote", **fields}
        for result in outcomes:
            await make_chat(db_session, user=voter, version=version, result=result, **values)

    # X: 20 counted results over two versions, 15 wins and 2 ties ("bad" is a tie)
    await results(x_v1, ["skill"] * 10 + ["tie", "baseline"])
    await results(x_v2, ["skill"] * 5 + ["bad", "baseline", "baseline"])
    # none of these count
    await results(x_v1, ["baseline"] * 10, counted=False)
    await results(x_v1, ["baseline"] * 5, hidden=True)
    await results(x_v1, ["baseline"] * 3, status="ready")
    # Z: 20 results, a coin flip; Y: 5 results on Codex
    await results(z_v, ["skill", "baseline"] * 10, status="auto", result_source="auto")
    await results(y_v, ["skill"] * 3 + ["baseline"] * 2, harness="codex", model="gpt-5.5-codex")

    mine = {x.repo, y.repo, z.repo}
    async with make_api().client() as c:
        body = (await c.get("/api/leaderboard")).json()
        claude_only = (await c.get("/api/leaderboard", params={"harness": "claude-code"})).json()
        opus_only = (await c.get("/api/leaderboard", params={"model": "Opus 5.5"})).json()

    ranked = [e for e in body["ranked"] if e["repo"] in mine]
    x_score = score(15, 2, 20)
    z_score = score(10, 0, 20)
    assert ranked == [
        {
            "name": x.name,
            "repo": x.repo,
            "source_url": f"https://github.com/{x.repo}/tree/HEAD/{x.path}",
            "rate": 0.8,
            "low": pytest.approx(x_score.low),
            "high": pytest.approx(x_score.high),
            "results": 20,
            "verdict": "helps",
        },
        {
            "name": z.name,
            "repo": z.repo,
            "source_url": f"https://github.com/{z.repo}/tree/HEAD/{z.path}",
            "rate": 0.5,
            "low": pytest.approx(z_score.low),
            "high": pytest.approx(z_score.high),
            "results": 20,
            "verdict": "unclear",
        },
    ]
    provisional = [e for e in body["provisional"] if e["repo"] in mine]
    assert provisional == [
        {
            "name": y.name,
            "repo": y.repo,
            "source_url": f"https://github.com/{y.repo}/tree/HEAD/{y.path}",
            "results": 5,
            "needed": 15,
        }
    ]

    assert [e["repo"] for e in claude_only["ranked"] if e["repo"] in mine] == [x.repo, z.repo]
    assert [e for e in claude_only["provisional"] if e["repo"] in mine] == []
    assert [e for e in opus_only["ranked"] + opus_only["provisional"] if e["repo"] in mine] == []
