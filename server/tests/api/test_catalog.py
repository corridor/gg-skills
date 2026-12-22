import uuid

import pytest

from tests.api.helpers import api_settings, make_skill

pytestmark = pytest.mark.docker


class AnyHttpsGitHub:
    def __eq__(self, other: object) -> bool:
        return isinstance(other, str) and other.startswith("https://github.com/")


async def test_options_list_what_gg_login_runs(make_api):
    async with make_api(settings=api_settings(local_codex_models=["gpt-6.2-sol"])).client() as c:
        body = (await c.get("/api/options")).json()
    assert body == {
        "harnesses": [
            {"id": "claude-code", "label": "Claude Code", "models": ["Sonnet 5.5", "Opus 5.5", "Haiku 5.5"]},
            {"id": "codex", "label": "Codex", "models": ["gpt-6.2-sol"]},
        ]
    }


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
